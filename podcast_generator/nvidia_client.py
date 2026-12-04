import logging
import json
from collections.abc import Callable, Iterable
import re
from threading import Event

import requests

from .config import Settings
from .text_utils import DialogueStreamParser, SpeechBatch

logger = logging.getLogger(__name__)


def _iter_sse_events(lines: Iterable[bytes | str]):
    """Yield generated text and finish reason from server-sent events."""
    for raw_line in lines:
        line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else raw_line
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            logger.warning("Evento SSE inválido recebido da API NVIDIA; ignorando linha.")
            continue
        for choice in event.get("choices", []):
            delta = choice.get("delta", {})
            content = delta.get("content")
            finish_reason = choice.get("finish_reason")
            if isinstance(content, str) or finish_reason is not None:
                yield content if isinstance(content, str) else "", finish_reason


def _is_complete_ending(script: str) -> bool:
    return bool(re.search(r"[.!?…][\"'”’)]*\s*$", script))


def _word_count(script: str) -> int:
    return len(re.findall(r"\b[\wÀ-ÿ]+\b", script))


class NvidiaClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def create_podcast_script(
        self,
        source_text: str,
        progress: Callable[[str], None] | None = None,
        on_speech_batch: Callable[[SpeechBatch], None] | None = None,
        cancel_event: Event | None = None,
    ) -> str:
        if not self.settings.nvidia_api_key:
            raise ValueError("Configure NVIDIA_API_KEY no arquivo .env.")

        prompt = (
            "Crie um roteiro original de podcast em português brasileiro como uma conversa "
            "natural entre duas pessoas: uma mulher e um homem. Eles devem se alternar nas "
            "falas, comentar o tema, fazer perguntas e responder um ao outro. Faça um episódio "
            "com aproximadamente 8 a 10 minutos de narração (cerca de 1.000 a 1.300 palavras), "
            "cobrindo os pontos principais do material com explicações e exemplos, sem repetir "
            "ideias apenas para alongar. Inclua abertura, transições e um encerramento completo. "
            "Preserve os fatos do material sem inventar dados. "
            "Cada fala deve começar em uma nova linha e usar exatamente um destes rótulos: "
            "[MULHER]: texto da fala ou [HOMEM]: texto da fala. Não inclua outros cabeçalhos, "
            "instruções de palco, listas ou texto fora do diálogo. Termine com uma despedida "
            "natural em uma frase completa. Responda somente com o roteiro.\n\n"
            f"MATERIAL DE REFERÊNCIA:\n{source_text}"
        )
        logger.info("Enviando roteiro para NVIDIA, modelo %s", self.settings.nvidia_model)
        messages = [
            {"role": "system", "content": "Você escreve roteiros claros e factuais para podcasts."},
            {"role": "user", "content": prompt},
        ]
        script_parts: list[str] = []
        finish_reason: str | None = None
        next_progress_at = 500
        dialogue_parser = DialogueStreamParser(self.settings.batch_char_limit)

        def forward_text_chunk(chunk: str) -> None:
            if on_speech_batch:
                for batch in dialogue_parser.feed(chunk):
                    on_speech_batch(batch)

        for attempt in range(4):
            if attempt:
                current_script = "".join(script_parts).rstrip()
                incomplete = not _is_complete_ending(current_script)
                if not incomplete and current_script and not current_script.endswith("\n"):
                    script_parts.append("\n")
                    current_script += "\n"
                    if on_speech_batch:
                        forward_text_chunk("\n")
                if incomplete:
                    continuation_instruction = (
                        "O trecho final foi cortado. Continue exatamente do último caractere, "
                        "completando a palavra/frase interrompida antes de iniciar outra fala. "
                    )
                else:
                    continuation_instruction = (
                        "Continue sem repetir falas; comece a próxima fala em uma nova linha "
                        "com o rótulo [MULHER] ou [HOMEM]. "
                    )
                continuation = (
                    f"{continuation_instruction}Mantenha o diálogo alternado, desenvolva os "
                    "pontos do material ainda não abordados e conclua com uma despedida completa. "
                    "Retorne somente a continuação.\n\n"
                    f"ROTEIRO ATÉ AQUI:\n{current_script}"
                )
                messages = [
                    messages[0],
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": current_script},
                    {"role": "user", "content": continuation},
                ]
                logger.warning(
                    "Roteiro incompleto ou curto (%d palavras, finish_reason=%s); solicitando continuação %d/3",
                    _word_count(current_script),
                    finish_reason,
                    attempt,
                )
                if progress:
                    progress(f"Roteiro ainda incompleto; solicitando continuação {attempt}/3...")

            new_text, finish_reason = self._stream_completion(
                messages,
                progress,
                next_progress_at,
                on_content=forward_text_chunk if on_speech_batch else None,
                cancel_event=cancel_event,
            )
            if new_text:
                script_parts.append(new_text)
                next_progress_at = sum(len(part) for part in script_parts) + 500

            script = "".join(script_parts).strip()
            word_count = _word_count(script)
            if finish_reason != "length" and word_count >= 750 and _is_complete_ending(script):
                break

        script = "".join(script_parts).strip()
        if not script:
            raise RuntimeError(
                "A API NVIDIA encerrou a resposta sem enviar texto. Confira os logs e tente novamente."
            )
        if finish_reason == "length" or not _is_complete_ending(script):
            logger.error(
                "Roteiro continua truncado após tentativas: %d palavras; finish_reason=%s",
                _word_count(script),
                finish_reason,
            )
            raise RuntimeError(
                "A NVIDIA interrompeu o roteiro antes de concluir uma frase, mesmo após "
                "tentar continuar. Nenhum podcast incompleto foi salvo; tente gerar novamente."
            )
        if on_speech_batch:
            for batch in dialogue_parser.finish():
                on_speech_batch(batch)
        logger.info(
            "Roteiro completo: %d caracteres, %d palavras, finish_reason=%s",
            len(script),
            _word_count(script),
            finish_reason,
        )
        return script

    def _stream_completion(
        self,
        messages: list[dict[str, str]],
        progress: Callable[[str], None] | None,
        next_progress_at: int,
        on_content: Callable[[str], None] | None = None,
        cancel_event: Event | None = None,
    ) -> tuple[str, str | None]:
        try:
            response = requests.post(
                f"{self.settings.nvidia_base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.nvidia_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.settings.nvidia_model,
                    "messages": messages,
                    "temperature": 0.6,
                    "max_tokens": self.settings.nvidia_max_tokens,
                    "stream": True,
                },
                timeout=(20, self.settings.nvidia_read_timeout),
                stream=True,
            )
        except requests.exceptions.Timeout as exc:
            logger.error(
                "Timeout ao conectar/aguardar a API NVIDIA (limite de leitura: %ds)",
                self.settings.nvidia_read_timeout,
            )
            raise RuntimeError(
                "A NVIDIA demorou mais que o limite configurado para responder. "
                f"Limite atual: {self.settings.nvidia_read_timeout}s. "
                "Aumente NVIDIA_READ_TIMEOUT no .env ou tente novamente."
            ) from exc
        except requests.RequestException as exc:
            logger.error("Falha de comunicação com a API NVIDIA: %s", exc)
            raise RuntimeError(f"Falha de comunicação com a API NVIDIA: {exc}") from exc
        script_parts: list[str] = []
        char_count = 0
        finish_reason: str | None = None
        try:
            if not response.ok:
                detail = response.text[:500]
                logger.error(
                    "NVIDIA respondeu HTTP %d usando %s: %s",
                    response.status_code,
                    self.settings.nvidia_model,
                    detail,
                )
                if response.status_code == 410:
                    raise RuntimeError(
                        f"O modelo NVIDIA '{self.settings.nvidia_model}' foi descontinuado (HTTP 410). "
                        "Altere NVIDIA_MODEL no arquivo .env para um modelo ativo da sua conta."
                    )
                raise RuntimeError(f"Erro da API NVIDIA ({response.status_code}): {detail}")

            logger.info("Conectado à NVIDIA; recebendo roteiro em streaming...")
            for content, event_finish_reason in _iter_sse_events(response.iter_lines()):
                if cancel_event and cancel_event.is_set():
                    raise RuntimeError("Geração do roteiro cancelada porque o fluxo de áudio falhou.")
                script_parts.append(content)
                char_count += len(content)
                if content and on_content:
                    on_content(content)
                if event_finish_reason is not None:
                    finish_reason = event_finish_reason
                    logger.info("NVIDIA encerrou segmento com finish_reason=%s", finish_reason)
                if char_count >= next_progress_at:
                    logger.info("Geração do roteiro em andamento: %d caracteres recebidos", char_count)
                    if progress:
                        progress(f"NVIDIA gerando roteiro... {char_count} caracteres recebidos")
                    next_progress_at = char_count + 500
        except requests.exceptions.Timeout as exc:
            logger.error(
                "Timeout durante o streaming NVIDIA após receber %d caracteres (limite: %ds)",
                char_count,
                self.settings.nvidia_read_timeout,
            )
            raise RuntimeError(
                "A geração do roteiro excedeu o tempo de espera da NVIDIA "
                f"após receber {char_count} caracteres. Tente novamente ou aumente "
                "NVIDIA_READ_TIMEOUT no arquivo .env."
            ) from exc
        finally:
            response.close()

        return "".join(script_parts), finish_reason
