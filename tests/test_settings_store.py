from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from podcast_generator.config import Settings
from podcast_generator.settings_store import SettingsStore


API_KEY = "nvapi-test-secret-value"


def make_settings(api_key: str = "") -> Settings:
    return Settings(
        nvidia_api_key=api_key,
        nvidia_model="test/model",
        nvidia_base_url="https://integrate.api.nvidia.com/v1",
        nvidia_read_timeout=600,
        tts_female_voice="pt-BR-FranciscaNeural",
        tts_male_voice="pt-BR-AntonioNeural",
        output_dir=Path("podcasts"),
        batch_char_limit=1800,
        ocr_language="por+eng",
        autoplay_buffer_seconds=18.0,
    )


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = SettingsStore(Path(self.temp_dir.name))
        self.backend = Mock(priority=1)

    def tearDown(self):
        self.temp_dir.cleanup()

    @patch("podcast_generator.settings_store.keyring.set_password")
    @patch("podcast_generator.settings_store.keyring.get_password", return_value=None)
    @patch("podcast_generator.settings_store.keyring.get_keyring")
    def test_saves_api_key_to_keyring_and_preferences_to_sqlite(
        self, get_keyring, get_password, set_password
    ):
        get_keyring.return_value = self.backend
        settings = replace(make_settings(API_KEY), nvidia_model="another/model")

        self.store.save(settings, API_KEY)
        database_bytes = self.store.database_path.read_bytes()

        self.assertIn("nvapi-test-secret-value", str(set_password.call_args))
        self.assertNotIn(API_KEY.encode(), database_bytes)
        self.assertIn(b"another/model", database_bytes)

    @patch("podcast_generator.settings_store.keyring.set_password")
    @patch("podcast_generator.settings_store.keyring.get_password", return_value=API_KEY)
    @patch("podcast_generator.settings_store.keyring.get_keyring")
    def test_loads_key_from_keyring_and_overrides_preferences(
        self, get_keyring, get_password, set_password
    ):
        get_keyring.return_value = self.backend
        settings = make_settings()
        self.store.save(replace(settings, nvidia_model="persisted/model"), API_KEY)

        loaded = self.store.load(settings)

        self.assertEqual(loaded.nvidia_api_key, API_KEY)
        self.assertEqual(loaded.nvidia_model, "persisted/model")

    @patch("podcast_generator.settings_store.keyring.set_password")
    @patch("podcast_generator.settings_store.keyring.get_password", return_value=API_KEY)
    @patch("podcast_generator.settings_store.keyring.get_keyring")
    def test_persists_voice_engine_preferences(self, get_keyring, get_password, set_password):
        get_keyring.return_value = self.backend
        settings = make_settings()
        self.store.save(
            replace(
                settings,
                tts_engine="edge",
                kokoro_female_voice="pf_dora",
                kokoro_male_voice="pm_santa",
                kokoro_speed=9.0,
            ),
            API_KEY,
        )

        loaded = self.store.load(settings)

        self.assertEqual(loaded.tts_engine, "edge")
        self.assertEqual(loaded.kokoro_male_voice, "pm_santa")
        self.assertEqual(loaded.kokoro_speed, 2.0)

    @patch("podcast_generator.settings_store.keyring.set_password")
    @patch("podcast_generator.settings_store.keyring.get_password", return_value=None)
    @patch("podcast_generator.settings_store.keyring.get_keyring")
    def test_migrates_legacy_environment_key_to_keyring(
        self, get_keyring, get_password, set_password
    ):
        get_keyring.return_value = self.backend

        loaded = self.store.load(make_settings(API_KEY))

        self.assertEqual(loaded.nvidia_api_key, API_KEY)
        set_password.assert_called_once()
        self.assertEqual(set_password.call_args.args[-1], API_KEY)

    @patch("podcast_generator.settings_store.keyring.get_keyring")
    def test_requires_available_os_keyring(self, get_keyring):
        get_keyring.return_value = Mock(priority=0)
        with self.assertRaisesRegex(RuntimeError, "cofre seguro"):
            self.store.save(make_settings(API_KEY), API_KEY)


if __name__ == "__main__":
    unittest.main()
