import asyncio
import logging
from io import BytesIO
from pathlib import Path
from queue import Queue
from typing import Callable

import edge_tts
from pydub import AudioSegment

from . import kokoro_engine
from .config import Settings
from .live_player import LiveAudioPlayer
from .text_utils import SpeechBatch

logger = logging.getLogger(__name__)

SPEAKER_PAUSE_MS = 250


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

    def render_streaming(
        self,
        speech_queue: Queue[SpeechBatch | BaseException | None],
        output_path: Path,
        progress=None,
    ) -> None:
        """Synthesize turns and decode/play/save audio continuously as it arrives."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        partial_path = output_path.with_name(f"{output_path.stem}.partial.mp3")
        player = LiveAudioPlayer(
            self.settings.autoplay_buffer_seconds,
            self.on_playback_error,
            self.on_playback_started,
        )
        try:
            asyncio.run(self._render_streaming_queue(speech_queue, partial_path, player, progress))
            if not partial_path.exists() or partial_path.stat().st_size == 0:
                raise RuntimeError("O fluxo terminou sem produzir um arquivo MP3 válido.")
            partial_path.replace(output_path)
            logger.info("MP3 final salvo em %s", output_path)
        except Exception:
            partial_path.unlink(missing_ok=True)
            raise
        finally:
            player.finish()

    async def _render_streaming_queue(
        self,
        speech_queue: Queue[SpeechBatch | BaseException | None],
        partial_path: Path,
        player: LiveAudioPlayer,
        progress,
    ) -> None:
        use_kokoro = self.settings.tts_engine == "kokoro"
        input_format = (
            ["-f", "s16le", "-ar", str(kokoro_engine.KOKORO_SAMPLE_RATE), "-ac", "1"]
            if use_kokoro
            else ["-f", "mp3"]
        )
        engine_name = "Kokoro" if use_kokoro else "Edge TTS"
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            *input_format, "-i", "pipe:0",
            "-map", "0:a:0", "-ac", "1", "-ar", "24000",
            "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
            "-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "128k",
            "-f", "mp3", str(partial_path),
        ]
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("FFmpeg não está instalado ou não foi encontrado no PATH.") from exc

        async def play_decoded_audio() -> None:
            assert process.stdout is not None
            while pcm_chunk := await process.stdout.read(8192):
                player.add_pcm(pcm_chunk)

        playback_task = asyncio.create_task(play_decoded_audio())
        turn_count = 0
        previous_speaker: str | None = None
        try:
            while True:
                item = await asyncio.to_thread(speech_queue.get)
                if item is None:
                    break
                if isinstance(item, BaseException):
                    raise item

                turn_count += 1
                voice = self.settings.voice_for(item.speaker)
                logger.info(
                    "Streaming: síntese da fala %d (%s, %s, %s, %d caracteres)",
                    turn_count,
                    engine_name,
                    item.speaker,
                    voice,
                    len(item.text),
                )
                assert process.stdin is not None
                try:
                    if use_kokoro:
                        pcm = await asyncio.to_thread(
                            kokoro_engine.synthesize_pcm,
                            item.text,
                            voice,
                            self.settings.kokoro_speed,
                        )
                        if previous_speaker is not None and item.speaker != previous_speaker:
                            pcm = kokoro_engine.silence_pcm(SPEAKER_PAUSE_MS) + pcm
                        process.stdin.write(pcm)
                        await process.stdin.drain()
                    else:
                        communicate = edge_tts.Communicate(item.text, voice)
                        async for chunk in communicate.stream():
                            if chunk["type"] != "audio":
                                continue
                            process.stdin.write(chunk["data"])
                            await process.stdin.drain()
                except Exception as exc:
                    logger.exception("Falha %s no streaming da fala %d", engine_name, turn_count)
                    raise RuntimeError(
                        f"Falha na síntese {engine_name} da fala {turn_count}: {exc}"
                    ) from exc
                previous_speaker = item.speaker

                logger.info("Streaming: fala %d enviada ao decodificador", turn_count)
                if progress:
                    progress(turn_count, None)

            assert process.stdin is not None
            process.stdin.close()
            await process.stdin.wait_closed()
            return_code = await process.wait()
            await playback_task
            if return_code != 0:
                raise RuntimeError(
                    "FFmpeg encerrou com erro ao decodificar/salvar o fluxo de voz "
                    f"(código {return_code}). Verifique o FFmpeg e os logs."
                )
            logger.info("Streaming finalizado: %d falas sintetizadas", turn_count)
        except Exception:
            if process.returncode is None:
                process.kill()
                await process.wait()
            if not playback_task.done():
                playback_task.cancel()
            raise

    async def _render_batches(
        self, batches: list[SpeechBatch], player: LiveAudioPlayer, progress
    ) -> AudioSegment:
        combined = AudioSegment.empty()
        previous_speaker: str | None = None
        for index, batch in enumerate(batches, start=1):
            audio_data = BytesIO()
            voice = self.settings.voice_for(batch.speaker)
            if self.settings.tts_engine == "kokoro":
                logger.info(
                    "Lote %d/%d: sintetizando fala %s com Kokoro %s (%d caracteres)",
                    index, len(batches), batch.speaker, voice, len(batch.text),
                )
                try:
                    pcm = await asyncio.to_thread(
                        kokoro_engine.synthesize_pcm, batch.text, voice, self.settings.kokoro_speed
                    )
                except Exception as exc:
                    logger.exception("Falha Kokoro no lote %d/%d", index, len(batches))
                    raise RuntimeError(f"Falha na síntese com Kokoro para o lote {index}: {exc}") from exc
                segment = AudioSegment(
                    data=pcm,
                    sample_width=2,
                    frame_rate=kokoro_engine.KOKORO_SAMPLE_RATE,
                    channels=1,
                )
                if previous_speaker is not None and batch.speaker != previous_speaker:
                    pause = AudioSegment.silent(duration=SPEAKER_PAUSE_MS, frame_rate=segment.frame_rate)
                    combined += pause
                    player.add(pause)
                combined += segment
                player.add(segment)
                previous_speaker = batch.speaker
                if progress:
                    progress(index, len(batches))
                continue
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
                pause = AudioSegment.silent(duration=SPEAKER_PAUSE_MS, frame_rate=segment.frame_rate)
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
