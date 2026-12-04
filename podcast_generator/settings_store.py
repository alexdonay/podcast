"""Persist non-secret preferences in SQLite and API credentials in the OS keyring."""

from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import sys

import keyring

from .config import PROJECT_ROOT, Settings, normalize_engine

KEYRING_SERVICE = "pdf-podcast-generator"
KEYRING_USERNAME = "nvidia-api-key"


def default_data_dir() -> Path:
    if sys.platform == "win32":
        root = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    return root / "pdf-podcast-generator"


class SettingsStore:
    """Store preferences locally and keep the NVIDIA API key in the OS credential vault."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or default_data_dir()
        self.database_path = self.data_dir / "settings.sqlite3"

    def _connect(self) -> sqlite3.Connection:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.database_path)
        if os.name == "posix":
            os.chmod(self.data_dir, 0o700)
            os.chmod(self.database_path, 0o600)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS preferences (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        return connection

    def load(self, defaults: Settings) -> Settings:
        connection = self._connect()
        try:
            preferences = dict(connection.execute("SELECT name, value FROM preferences"))
        finally:
            connection.close()

        keyring_backend = keyring.get_keyring()
        if getattr(keyring_backend, "priority", 0) <= 0:
            raise RuntimeError(
                "Não há um cofre seguro de credenciais disponível neste sistema. "
                "Configure o chaveiro do sistema (por exemplo, GNOME Keyring) e tente novamente."
            )

        try:
            api_key = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
            if not api_key and defaults.nvidia_api_key:
                # Migrate the legacy .env value to the OS vault without logging or displaying it.
                keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, defaults.nvidia_api_key)
                api_key = defaults.nvidia_api_key
        except Exception as exc:
            raise RuntimeError(
                "Não foi possível acessar o cofre de credenciais do sistema. "
                "Desbloqueie o chaveiro e reinicie o aplicativo."
            ) from exc

        output_dir = Path(preferences.get("output_dir", str(defaults.output_dir)))
        if not output_dir.is_absolute():
            output_dir = PROJECT_ROOT / output_dir

        return replace(
            defaults,
            nvidia_api_key=api_key or "",
            nvidia_model=preferences.get("nvidia_model", defaults.nvidia_model),
            nvidia_base_url=preferences.get("nvidia_base_url", defaults.nvidia_base_url).rstrip("/"),
            nvidia_read_timeout=_bounded_int(
                preferences.get("nvidia_read_timeout"), defaults.nvidia_read_timeout, 120, 1800
            ),
            tts_female_voice=preferences.get("tts_female_voice", defaults.tts_female_voice),
            tts_male_voice=preferences.get("tts_male_voice", defaults.tts_male_voice),
            tts_engine=normalize_engine(preferences.get("tts_engine", defaults.tts_engine)),
            kokoro_female_voice=preferences.get("kokoro_female_voice", defaults.kokoro_female_voice),
            kokoro_male_voice=preferences.get("kokoro_male_voice", defaults.kokoro_male_voice),
            kokoro_speed=_bounded_float(preferences.get("kokoro_speed"), defaults.kokoro_speed, 0.5, 2.0),
            output_dir=output_dir,
        )

    def save(self, settings: Settings, api_key: str = "") -> None:
        keyring_backend = keyring.get_keyring()
        if getattr(keyring_backend, "priority", 0) <= 0:
            raise RuntimeError(
                "O cofre seguro (chaveiro do sistema) não está disponível. "
                "Configure-o antes de salvar a chave."
            )
        key_to_store = api_key.strip() or settings.nvidia_api_key.strip()
        if not key_to_store:
            raise ValueError("Informe a chave da API NVIDIA antes de salvar.")

        try:
            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, key_to_store)
        except Exception as exc:
            raise RuntimeError(
                "Não foi possível salvar a chave no cofre de credenciais. "
                "Desbloqueie o chaveiro do sistema e tente novamente."
            ) from exc

        values = {
            "nvidia_model": settings.nvidia_model.strip(),
            "nvidia_base_url": settings.nvidia_base_url.strip().rstrip("/"),
            "nvidia_read_timeout": str(_bounded_int(settings.nvidia_read_timeout, 600, 120, 1800)),
            "tts_female_voice": settings.tts_female_voice.strip(),
            "tts_male_voice": settings.tts_male_voice.strip(),
            "tts_engine": normalize_engine(settings.tts_engine),
            "kokoro_female_voice": settings.kokoro_female_voice.strip(),
            "kokoro_male_voice": settings.kokoro_male_voice.strip(),
            "kokoro_speed": str(_bounded_float(settings.kokoro_speed, 1.0, 0.5, 2.0)),
            "output_dir": str(settings.output_dir),
        }
        connection = self._connect()
        try:
            with connection:
                connection.executemany(
                    "INSERT INTO preferences(name, value) VALUES(?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                    values.items(),
                )
        finally:
            connection.close()


def _bounded_float(value: str | float | None, fallback: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value) if value is not None else fallback
    except (TypeError, ValueError):
        parsed = fallback
    return max(minimum, min(parsed, maximum))


def _bounded_int(value: str | int | None, fallback: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value) if value is not None else fallback
    except (TypeError, ValueError):
        parsed = fallback
    return max(minimum, min(parsed, maximum))
