import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import requests

from podcast_generator.config import Settings
from podcast_generator.nvidia_client import NvidiaClient, _iter_sse_events


def make_settings() -> Settings:
    return Settings(
        nvidia_api_key="test-key",
        nvidia_model="test/model",
        nvidia_base_url="https://example.invalid/v1",
        nvidia_read_timeout=600,
        nvidia_max_tokens=5500,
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
        self.assertEqual(
            list(_iter_sse_events(lines)),
            [("Olá ", None), ("mundo", None)],
        )

    @patch("podcast_generator.nvidia_client.requests.post")
    def test_client_uses_streaming_and_reports_progress(self, post):
        first_turn = "[MULHER]: " + "palavra " * 400 + ".\n"
        second_turn = "[HOMEM]: " + "palavra " * 400 + "fim."
        complete_script = first_turn + second_turn
        response = Mock(ok=True)
        streamed_batches = []

        def event_stream():
            yield f'data: {json.dumps({"choices": [{"delta": {"content": first_turn}}]})}'
            yield f'data: {json.dumps({"choices": [{"delta": {"content": "[HOMEM]:"}}]})}'
            self.assertTrue(streamed_batches, "a fala da mulher precisa sair antes do fim do stream")
            yield f'data: {json.dumps({"choices": [{"delta": {"content": second_turn[len("[HOMEM]:"): ]}, "finish_reason": "stop"}]})}'
            yield "data: [DONE]"

        response.iter_lines.return_value = event_stream()
        post.return_value = response
        progress = Mock()

        script = NvidiaClient(make_settings()).create_podcast_script(
            "texto fonte",
            progress,
            on_speech_batch=streamed_batches.append,
        )

        self.assertEqual(script, complete_script)
        self.assertTrue(post.call_args.kwargs["stream"])
        self.assertEqual(post.call_args.kwargs["timeout"], (20, 600))
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 5500)
        progress.assert_called()
        self.assertEqual({batch.speaker for batch in streamed_batches}, {"MULHER", "HOMEM"})
        response.close.assert_called_once()

    @patch("podcast_generator.nvidia_client.requests.post")
    def test_client_requests_continuation_for_truncated_script(self, post):
        def make_response(content: str):
            event_lines = [
                f'data: {json.dumps({"choices": [{"delta": {"content": content}}]})}',
                f'data: {json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]})}',
                "data: [DONE]",
            ]
            response = Mock(ok=True)
            response.iter_lines.return_value = iter(event_lines)
            return response

        first = make_response("[MULHER]: O assunto começa com uma frase interrompida em Vyg")
        continuation = make_response(
            " continuou até o fim.\n[HOMEM]: " + "palavra " * 800 + "Obrigado por ouvir!"
        )
        post.side_effect = [first, continuation]

        script = NvidiaClient(make_settings()).create_podcast_script("material de referência")

        self.assertEqual(post.call_count, 2)
        self.assertIn("palavra", script)
        self.assertTrue(script.rstrip().endswith("!"))
        continuation_messages = post.call_args_list[1].kwargs["json"]["messages"]
        self.assertIn("O trecho final foi cortado", continuation_messages[-1]["content"])
        first.close.assert_called_once()
        continuation.close.assert_called_once()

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
