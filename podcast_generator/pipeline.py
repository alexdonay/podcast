from datetime import datetime
import json
import logging
from pathlib import Path
from queue import Queue
import re
import threading

from .audio_service import AudioService
from .config import Settings
from .nvidia_client import NvidiaClient
from .pdf_service import extract_pdf_text
from .text_utils import SpeechBatch

logger = logging.getLogger(__name__)


def _safe_name(value: str) -> str:
    return re.sub(r"[^\w-]+", "_", value, flags=re.UNICODE).strip("_")[:60] or "podcast"


def generate_podcast(
    pdf_path: Path,
    settings: Settings,
    progress=None,
    playback_error=None,
    playback_started=None,
) -> Path:
    def report(message: str) -> None:
        logger.info(message)
        if progress:
            progress(message)

    logger.info("Iniciando geração para PDF %s", pdf_path.name)
    report("Extraindo texto do PDF e aplicando OCR onde necessário...")
    source_text = extract_pdf_text(pdf_path, settings.ocr_language)
    logger.info("Extração concluída: %d caracteres", len(source_text))
    report("Gerando roteiro com a API NVIDIA...")

    speech_queue: Queue[SpeechBatch | BaseException | None] = Queue()
    generation_result: dict[str, str | BaseException] = {}
    cancel_generation = threading.Event()

    def generate_script() -> None:
        try:
            generation_result["script"] = NvidiaClient(settings).create_podcast_script(
                source_text,
                progress=report,
                on_speech_batch=lambda batch: speech_queue.put(batch),
                cancel_event=cancel_generation,
            )
        except BaseException as exc:
            generation_result["error"] = exc
            speech_queue.put(exc)
        finally:
            speech_queue.put(None)

    script_thread = threading.Thread(
        target=generate_script,
        name="podcast-script-stream",
        daemon=True,
    )

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_name(pdf_path.stem)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    audio_path = settings.output_dir / f"{stem}.mp3"
    script_path = settings.output_dir / f"{stem}.txt"
    metadata_path = settings.output_dir / f"{stem}.json"

    synthesized_turns = 0

    def report_turn(done: int, _total) -> None:
        nonlocal synthesized_turns
        synthesized_turns = done
        report(f"Streaming de voz: {done} fala(s) sintetizada(s)...")

    if settings.tts_engine == "kokoro":
        report("Usando voz local Kokoro (o primeiro uso baixa o modelo, ~330 MB)...")
    report("Streaming iniciado: roteiro, voz e reprodução em fluxo contínuo...")
    script_thread.start()
    try:
        AudioService(settings, playback_error, playback_started).render_streaming(
            speech_queue,
            audio_path,
            progress=report_turn,
        )
    except Exception:
        cancel_generation.set()
        script_thread.join(timeout=settings.nvidia_read_timeout + 30)
        raise
    script_thread.join(timeout=settings.nvidia_read_timeout + 30)
    if script_thread.is_alive():
        cancel_generation.set()
        raise RuntimeError("A geração do roteiro não encerrou após finalizar o áudio.")
    if "error" in generation_result:
        audio_path.unlink(missing_ok=True)
        error = generation_result["error"]
        if isinstance(error, BaseException):
            raise error
        raise RuntimeError(str(error))
    script = generation_result.get("script")
    if not isinstance(script, str) or not script:
        audio_path.unlink(missing_ok=True)
        raise RuntimeError("A NVIDIA encerrou o streaming sem retornar o roteiro completo.")
    logger.info("Roteiro completo recebido: %d caracteres", len(script))
    script_path.write_text(script, encoding="utf-8")
    logger.info("Roteiro salvo em %s", script_path)
    metadata = {
        "title": pdf_path.stem,
        "source_pdf": str(pdf_path),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "audio_file": audio_path.name,
        "script_file": script_path.name,
        "batches": synthesized_turns,
        "tts_engine": settings.tts_engine,
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Metadados salvos em %s", metadata_path)
    return audio_path
