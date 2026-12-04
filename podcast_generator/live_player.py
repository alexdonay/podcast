from queue import Queue
import threading
from typing import Callable

import numpy as np
from pydub import AudioSegment


class LiveAudioPlayer:
    """Toca blocos PCM em sequência quando o pré-buffer já é suficiente."""

    def __init__(
        self,
        buffer_seconds: float,
        on_error: Callable[[str], None] | None = None,
        on_started: Callable[[], None] | None = None,
    ) -> None:
        self.buffer_seconds = buffer_seconds
        self.on_error = on_error
        self.on_started = on_started
        self._queue: Queue[bytes | None] = Queue()
        self._buffered_seconds = 0.0
        self._started = False
        self._closed = False
        self._lock = threading.Lock()

    def add(self, segment: AudioSegment) -> None:
        normalized = segment.set_frame_rate(24000).set_channels(1).set_sample_width(2)
        self.add_pcm(normalized.raw_data)

    def add_pcm(self, pcm_data: bytes, sample_rate: int = 24000) -> None:
        if not pcm_data:
            return
        with self._lock:
            if self._closed:
                return
            self._queue.put(pcm_data)
            self._buffered_seconds += len(pcm_data) / (sample_rate * 2)
            if not self._started and self._buffered_seconds >= self.buffer_seconds:
                self._start_locked()

    def finish(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if not self._started and self._buffered_seconds:
                self._start_locked()
            if self._started:
                self._queue.put(None)

    def _start_locked(self) -> None:
        self._started = True
        if self.on_started:
            self.on_started()
        threading.Thread(target=self._play, name="podcast-live-player", daemon=True).start()

    def _play(self) -> None:
        try:
            import sounddevice as sd

            with sd.OutputStream(samplerate=24000, channels=1, dtype="int16", blocksize=0) as stream:
                while True:
                    data = self._queue.get()
                    if data is None:
                        break
                    samples = np.frombuffer(data, dtype=np.int16)
                    stream.write(samples)
        except Exception as exc:
            if self.on_error:
                self.on_error(f"Reprodução automática indisponível: {exc}")
