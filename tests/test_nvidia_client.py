import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import requests

from podcast_generator.config import Settings
from podcast_generator.nvidia_client import NvidiaClient, _iter_sse_content


def make_settings() -> Settings:
    return Settings(
        nvidia_api_key="test-key",
        nvidia_model="test/model",
        nvidia_base_url="https://example.invalid/v1",
        nvidia_read_timeout=600,
        tts_female_voice="pt-BR-FranciscaNeural",
        tts_male_voice="pt-BR-AntonioNeural",
        output_dir=Path("podcasts"),
        batch_char_limit=1800,
        ocr_language="por+eng",
        autoplay_buffer_seconds=18.0,
    )


class NvidiaStreamingTests(unittest.TestCase):
    def test_sse_parser_collects_content_and_ignores_done(self):
        lines = [
            b'data: {"choices":[{"delta":{"content":"Ol\u00e1 "}}]}',
            b'data: {"choices":[{"delta":{"content":"mundo"}}]}',
            b"data: [DONE]",
            b'data: {"choices":[{"delta":{"content":"ignorado"}}]}',
        ]
        self.assertEqual(list(_iter_sse_content(lines)), ["Olá ", "mundo"])

    @patch("podcast_generator.nvidia_client.requests.post")
    def test_client_uses_streaming_and_reports_progress(self, post):
        event_lines = [
            f'data: {json.dumps({"choices": [{"delta": {"content": "x" * 520}}]})}',
            "data: [DONE]",
        ]
        response = Mock(ok=True)
        response.iter_lines.return_value = iter(event_lines)
        post.return_value = response
        progress = Mock()

        script = NvidiaClient(make_settings()).create_podcast_script("texto fonte", progress)

        self.assertEqual(script, "x" * 520)
        self.assertTrue(post.call_args.kwargs["stream"])
        self.assertEqual(post.call_args.kwargs["timeout"], (20, 600))
        progress.assert_called_once()
        response.close.assert_called_once()

    @patch("podcast_generator.nvidia_client.requests.post")
    def test_client_reports_timeout_while_reading_stream(self, post):
        response = Mock(ok=True)
        response.iter_lines.side_effect = requests.exceptions.ReadTimeout("timed out")
        post.return_value = response

        with self.assertRaisesRegex(RuntimeError, "após receber 0 caracteres"):
            NvidiaClient(make_settings()).create_podcast_script("texto fonte")
        response.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
