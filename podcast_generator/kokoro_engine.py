"""Síntese de voz local com Kokoro-82M (roda na CPU, sem chave de API)."""

import logging
import threading
import warnings

import numpy as np

logger = logging.getLogger(__name__)

KOKORO_REPO_ID = "hexgrad/Kokoro-82M"
KOKORO_SAMPLE_RATE = 24000
KOKORO_LANG_CODE = "p"  # português do Brasil
KOKORO_VOICES = {
    "pf_dora": "Dora (feminina)",
    "pm_alex": "Alex (masculina)",
    "pm_santa": "Santa (masculina)",
}

_pipeline = None
_pipeline_lock = threading.Lock()


def _get_pipeline():
    """Carrega o modelo uma única vez; o primeiro uso baixa ~330 MB do Hugging Face."""
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None:
            warnings.filterwarnings("ignore", message="dropout option adds dropout")
            warnings.filterwarnings("ignore", message=".*weight_norm.*is deprecated")
            try:
                from kokoro import KPipeline
            except ImportError as exc:
                raise RuntimeError(
                    "O pacote 'kokoro' não está instalado. Rode: pip install -r requirements.txt"
                ) from exc
            logger.info("Carregando modelo Kokoro (%s)...", KOKORO_REPO_ID)
            _pipeline = KPipeline(lang_code=KOKORO_LANG_CODE, repo_id=KOKORO_REPO_ID)
            logger.info("Modelo Kokoro carregado")
        return _pipeline


def float_to_pcm16(audio: np.ndarray) -> bytes:
    clipped = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    return (clipped * 32767).astype("<i2").tobytes()


def synthesize_pcm(text: str, voice: str, speed: float = 1.0) -> bytes:
    """Retorna PCM 16-bit mono a 24 kHz para o texto informado."""
    pipeline = _get_pipeline()
    chunks: list[bytes] = []
    with _pipeline_lock:
        for result in pipeline(text, voice=voice, speed=speed):
            audio = result.audio
            if audio is None:
                continue
            if hasattr(audio, "detach"):
                audio = audio.detach().cpu().numpy()
            chunks.append(float_to_pcm16(audio))
    pcm = b"".join(chunks)
    if not pcm:
        raise RuntimeError("O Kokoro não gerou áudio para este trecho.")
    return pcm


def silence_pcm(milliseconds: int) -> bytes:
    return b"\x00\x00" * (KOKORO_SAMPLE_RATE * milliseconds // 1000)
