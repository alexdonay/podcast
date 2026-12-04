from dataclasses import replace
from pathlib import Path
from queue import Queue
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from podcast_generator import kokoro_engine
from podcast_generator.audio_service import AudioService
from podcast_generator.config import Settings, normalize_engine
from podcast_generator.text_utils import SpeechBatch


def make_settings(**overrides) -> Settings:
    settings = Settings(
        nvidia_api_key="",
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
    return replace(settings, **overrides)


class FakePlayer:
    def __init__(self, *args, **kwargs):
        self.pcm = bytearray()

    def add_pcm(self, data: bytes, sample_rate: int = 24000) -> None:
        self.pcm.extend(data)

    def add(self, segment) -> None:
        self.pcm.extend(segment.raw_data)

    def finish(self) -> None:
        pass


class VoiceSelectionTests(unittest.TestCase):
    def test_kokoro_is_default_engine_with_pt_br_voices(self):
        settings = make_settings()
        self.assertEqual(settings.tts_engine, "kokoro")
        self.assertEqual(settings.voice_for("MULHER"), "pf_dora")
        self.assertEqual(settings.voice_for("HOMEM"), "pm_alex")

    def test_edge_engine_uses_edge_voices(self):
        settings = make_settings(tts_engine="edge")
        self.assertEqual(settings.voice_for("MULHER"), "pt-BR-FranciscaNeural")
        self.assertEqual(settings.voice_for("HOMEM"), "pt-BR-AntonioNeural")

    def test_unknown_engine_falls_back_to_kokoro(self):
        self.assertEqual(normalize_engine(" EDGE "), "edge")
        self.assertEqual(normalize_engine("outro"), "kokoro")
        self.assertEqual(normalize_engine(None), "kokoro")


class PcmConversionTests(unittest.TestCase):
    def test_float_audio_is_clipped_to_int16(self):
        pcm = kokoro_engine.float_to_pcm16(np.array([0.0, 1.5, -1.5, 0.5]))
        samples = np.frombuffer(pcm, dtype="<i2")
        self.assertEqual(samples.tolist(), [0, 32767, -32767, 16383])

    def test_silence_length(self):
        self.assertEqual(len(kokoro_engine.silence_pcm(250)), 24000 // 4 * 2)


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg não instalado")
class KokoroStreamingTests(unittest.TestCase):
    def test_streams_kokoro_pcm_to_player_and_mp3(self):
        one_second = b"\x10\x00" * 24000
        calls = []

        def fake_synthesize(text, voice, speed):
            calls.append((text, voice, speed))
            return one_second

        queue: Queue = Queue()
        queue.put(SpeechBatch("MULHER", "Olá."))
        queue.put(SpeechBatch("HOMEM", "Oi, tudo bem?"))
        queue.put(None)

        player = FakePlayer()
        with tempfile.TemporaryDirectory() as temp_dir, patch(
            "podcast_generator.audio_service.kokoro_engine.synthesize_pcm",
            side_effect=fake_synthesize,
        ), patch("podcast_generator.audio_service.LiveAudioPlayer", return_value=player):
            output = Path(temp_dir) / "saida.mp3"
            AudioService(make_settings(kokoro_speed=1.2)).render_streaming(queue, output)
            self.assertGreater(output.stat().st_size, 0)

        self.assertEqual(
            calls, [("Olá.", "pf_dora", 1.2), ("Oi, tudo bem?", "pm_alex", 1.2)]
        )
        # 2 s de fala + 250 ms de pausa na troca de locutor, em PCM 16-bit a 24 kHz.
        expected_bytes = 2 * len(one_second) + len(kokoro_engine.silence_pcm(250))
        self.assertAlmostEqual(len(player.pcm), expected_bytes, delta=2400)


if __name__ == "__main__":
    unittest.main()
