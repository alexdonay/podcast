import logging
import json
from collections.abc import Callable, Iterable

import requests

from .config import Settings

logger = logging.getLogger(__name__)


def _iter_sse_content(lines: Iterable[bytes | str]):
    """Yield generated text from OpenAI-compatible server-sent events."""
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
            if isinstance(content, str):
                yield content


class NvidiaClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def create_podcast_script(
        self,
        source_text: str,
        progress: Callable[[str], None] | None = None,
    ) -> str:
        if not self.settings.nvidia_api_key:
            raise ValueError("Configure NVIDIA_API_KEY no arquivo .env.")

        prompt = (
            "Crie um roteiro original de podcast em português brasileiro como uma conversa "
            "natural entre duas pessoas: uma mulher e um homem. Eles devem se alternar nas "
            "falas, comentar o tema, fazer perguntas e responder um ao outro, com abertura, "
            "transições e encerramento. Preserve os fatos do material sem inventar dados. "
            "Cada fala deve começar em uma nova linha e usar exatamente um destes rótulos: "
            "[MULHER]: texto da fala ou [HOMEM]: texto da fala. Não inclua outros cabeçalhos, "
            "instruções de palco, listas ou texto fora do diálogo. Responda somente com o roteiro.\n\n"
            f"MATERIAL DE REFERÊNCIA:\n{source_text}"
        )
        logger.info("Enviando roteiro para NVIDIA, modelo %s", self.settings.nvidia_model)
        try:
            response = requests.post(
                f"{self.settings.nvidia_base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.nvidia_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.settings.nvidia_model,
                    "messages": [
                        {"role": "system", "content": "Você escreve roteiros claros e factuais para podcasts."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.6,
                    "max_tokens": 3500,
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
        next_progress_at = 500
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
            for content in _iter_sse_content(response.iter_lines()):
                script_parts.append(content)
                char_count += len(content)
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

        script = "".join(script_parts).strip()
        if not script:
            raise RuntimeError(
                "A API NVIDIA encerrou a resposta sem enviar texto. Confira os logs e tente novamente."
            )
        logger.info("Roteiro recebido da NVIDIA (%d caracteres)", len(script))
        return script
