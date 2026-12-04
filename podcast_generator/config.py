from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    nvidia_api_key: str
    nvidia_model: str
    nvidia_base_url: str
    nvidia_read_timeout: int
    tts_female_voice: str
    tts_male_voice: str
    output_dir: Path
    batch_char_limit: int
    ocr_language: str
    autoplay_buffer_seconds: float
    nvidia_max_tokens: int = 5500
    tts_engine: str = "kokoro"
    kokoro_female_voice: str = "pf_dora"
    kokoro_male_voice: str = "pm_alex"
    kokoro_speed: float = 1.0

    @classmethod
    def from_env(cls) -> "Settings":
        output_dir = Path(os.getenv("PODCAST_OUTPUT_DIR", "podcasts"))
        if not output_dir.is_absolute():
            output_dir = PROJECT_ROOT / output_dir
        try:
            batch_char_limit = int(os.getenv("TTS_BATCH_CHAR_LIMIT", "1800"))
        except ValueError:
            batch_char_limit = 1800
        try:
            autoplay_buffer_seconds = float(os.getenv("AUTOPLAY_BUFFER_SECONDS", "18"))
        except ValueError:
            autoplay_buffer_seconds = 18.0
        try:
            nvidia_read_timeout = int(os.getenv("NVIDIA_READ_TIMEOUT", "600"))
        except ValueError:
            nvidia_read_timeout = 600
        try:
            nvidia_max_tokens = int(os.getenv("NVIDIA_MAX_TOKENS", "5500"))
        except ValueError:
            nvidia_max_tokens = 5500

        try:
            kokoro_speed = float(os.getenv("KOKORO_SPEED", "1.0"))
        except ValueError:
            kokoro_speed = 1.0

        return cls(
            nvidia_api_key=os.getenv("NVIDIA_API_KEY", "").strip(),
            nvidia_model=os.getenv("NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b"),
            nvidia_base_url=os.getenv(
                "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"
            ).rstrip("/"),
            nvidia_read_timeout=max(120, min(nvidia_read_timeout, 1800)),
            nvidia_max_tokens=max(1500, min(nvidia_max_tokens, 8000)),
            tts_female_voice=os.getenv(
                "TTS_FEMALE_VOICE", os.getenv("TTS_VOICE", "pt-BR-FranciscaNeural")
            ).strip(),
            tts_male_voice=os.getenv("TTS_MALE_VOICE", "pt-BR-AntonioNeural").strip(),
            output_dir=output_dir,
            batch_char_limit=max(300, min(batch_char_limit, 5000)),
            ocr_language=os.getenv("OCR_LANGUAGE", "por+eng").strip() or "por+eng",
            autoplay_buffer_seconds=max(5.0, min(autoplay_buffer_seconds, 60.0)),
            tts_engine=normalize_engine(os.getenv("TTS_ENGINE", "kokoro")),
            kokoro_female_voice=os.getenv("KOKORO_FEMALE_VOICE", "pf_dora").strip() or "pf_dora",
            kokoro_male_voice=os.getenv("KOKORO_MALE_VOICE", "pm_alex").strip() or "pm_alex",
            kokoro_speed=max(0.5, min(kokoro_speed, 2.0)),
        )

    def voice_for(self, speaker: str) -> str:
        female = speaker == "MULHER"
        if self.tts_engine == "kokoro":
            return self.kokoro_female_voice if female else self.kokoro_male_voice
        return self.tts_female_voice if female else self.tts_male_voice


TTS_ENGINES = ("kokoro", "edge")


def normalize_engine(value: str | None) -> str:
    engine = (value or "").strip().lower()
    return engine if engine in TTS_ENGINES else "kokoro"
