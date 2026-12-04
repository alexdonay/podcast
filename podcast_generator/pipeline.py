from datetime import datetime
import json
import logging
from pathlib import Path
import re

from .audio_service import AudioService
from .config import Settings
from .nvidia_client import NvidiaClient
from .pdf_service import extract_pdf_text
from .text_utils import split_dialogue_into_batches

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
    script = NvidiaClient(settings).create_podcast_script(source_text, progress=report)
    logger.info("Roteiro recebido: %d caracteres", len(script))
    batches = split_dialogue_into_batches(script, settings.batch_char_limit)
    if not batches:
        raise ValueError("A API NVIDIA retornou um roteiro sem conteúdo narrável.")
    logger.info("Roteiro dividido em %d lotes de fala", len(batches))

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_name(pdf_path.stem)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    audio_path = settings.output_dir / f"{stem}.mp3"
    script_path = settings.output_dir / f"{stem}.txt"
    metadata_path = settings.output_dir / f"{stem}.json"

    report(f"Preparando reprodução e renderizando {len(batches)} lote(s) de voz...")
    AudioService(settings, playback_error, playback_started).render(
        batches,
        audio_path,
        progress=lambda done, total: report(f"Lote {done}/{total} renderizado; preparando o restante..."),
    )
    script_path.write_text(script, encoding="utf-8")
    logger.info("Roteiro salvo em %s", script_path)
    metadata = {
        "title": pdf_path.stem,
        "source_pdf": str(pdf_path),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "audio_file": audio_path.name,
        "script_file": script_path.name,
        "batches": len(batches),
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Metadados salvos em %s", metadata_path)
    return audio_path
