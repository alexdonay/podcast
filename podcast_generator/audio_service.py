import asyncio
import logging
from io import BytesIO
from pathlib import Path
from typing import Callable

import edge_tts
from pydub import AudioSegment

from .config import Settings
from .live_player import LiveAudioPlayer
from .text_utils import SpeechBatch

logger = logging.getLogger(__name__)


class AudioService:
    def __init__(
        self,
        settings: Settings,
        on_playback_error: Callable[[str], None] | None = None,
        on_playback_started: Callable[[], None] | None = None,
    ) -> None:
        self.settings = settings
        self.on_playback_error = on_playback_error
        self.on_playback_started = on_playback_started

    def render(self, batches: list[SpeechBatch], output_path: Path, progress=None) -> None:
        if not batches:
            raise ValueError("O roteiro está vazio; não há áudio para gerar.")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        combined = AudioSegment.empty()
        player = LiveAudioPlayer(
            self.settings.autoplay_buffer_seconds,
            self.on_playback_error,
            self.on_playback_started,
        )
        try:
            combined = asyncio.run(self._render_batches(batches, player, progress))
        finally:
            player.finish()

        combined.export(output_path, format="mp3", bitrate="128k")
        logger.info("Áudio completo salvo em %s (%d segundos)", output_path, len(combined) // 1000)

    async def _render_batches(
        self, batches: list[SpeechBatch], player: LiveAudioPlayer, progress
    ) -> AudioSegment:
        combined = AudioSegment.empty()
        previous_speaker: str | None = None
        for index, batch in enumerate(batches, start=1):
            audio_data = BytesIO()
            voice = (
                self.settings.tts_female_voice
                if batch.speaker == "MULHER"
                else self.settings.tts_male_voice
            )
            logger.info(
                "Lote %d/%d: sintetizando fala %s com %s (%d caracteres)",
                index,
                len(batches),
                batch.speaker,
                voice,
                len(batch.text),
            )
            try:
                communicate = edge_tts.Communicate(batch.text, voice)
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio_data.write(chunk["data"])
            except Exception as exc:
                logger.exception("Falha Edge TTS no lote %d/%d", index, len(batches))
                raise RuntimeError(
                    f"Falha na síntese com Edge TTS para o lote {index}: {exc}"
                ) from exc

            if not audio_data.getbuffer().nbytes:
                logger.error("Edge TTS retornou buffer vazio no lote %d/%d", index, len(batches))
                raise RuntimeError(f"O Edge TTS retornou áudio vazio no lote {index}.")
            try:
                # O cursor fica no fim depois de escrever os chunks; FFmpeg precisa ler desde o início.
                audio_data.seek(0)
                segment = AudioSegment.from_file(audio_data, format="mp3")
            except Exception as exc:
                logger.exception(
                    "Falha ao decodificar MP3 do lote %d/%d (bytes=%d)",
                    index,
                    len(batches),
                    audio_data.getbuffer().nbytes,
                )
                raise RuntimeError(
                    "Não foi possível decodificar o áudio MP3 do Edge TTS. "
                    f"Detalhe técnico: {exc}"
                ) from exc
            if len(segment) == 0:
                logger.error("MP3 decodificado sem duração no lote %d/%d", index, len(batches))
                raise RuntimeError(f"O lote {index} retornou áudio vazio.")
            if previous_speaker is not None and batch.speaker != previous_speaker:
                pause = AudioSegment.silent(duration=250, frame_rate=segment.frame_rate)
                combined += pause
                player.add(pause)
            combined += segment
            player.add(segment)
            previous_speaker = batch.speaker
            logger.info(
                "Lote %d/%d concluído: %d bytes, %d segundos",
                index,
                len(batches),
                audio_data.getbuffer().nbytes,
                len(segment) // 1000,
            )
            if progress:
                progress(index, len(batches))
        return combined
