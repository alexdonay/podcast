from dataclasses import dataclass
import re


@dataclass(frozen=True)
class SpeechBatch:
    speaker: str
    text: str


def split_into_batches(text: str, max_chars: int = 1800) -> list[str]:
    """Divide o roteiro em lotes curtos sem descartar palavras."""
    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []

    batches: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", normalized):
        while len(sentence) > max_chars:
            if current:
                batches.append(current)
                current = ""
            split_at = sentence.rfind(" ", 0, max_chars + 1)
            if split_at <= 0:
                split_at = max_chars
            batches.append(sentence[:split_at].strip())
            sentence = sentence[split_at:].strip()

        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > max_chars:
            batches.append(current)
            current = sentence
        else:
            current = candidate

    if current:
        batches.append(current)
    return batches


def split_dialogue_into_batches(script: str, max_chars: int = 1800) -> list[SpeechBatch]:
    """Split speaker-tagged dialogue while preserving each speaker assignment."""
    tag_pattern = re.compile(r"^\s*(?:\*\*)?\[(MULHER|HOMEM)\](?:\*\*)?\s*:\s*(.*)$", re.IGNORECASE)
    turns: list[SpeechBatch] = []
    current_speaker: str | None = None
    current_lines: list[str] = []

    def save_turn() -> None:
        if current_speaker and current_lines:
            turns.append(SpeechBatch(current_speaker, " ".join(current_lines).strip()))

    for line_number, line in enumerate(script.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        match = tag_pattern.match(line)
        if match:
            save_turn()
            current_speaker = match.group(1).upper()
            current_lines = [match.group(2).strip()] if match.group(2).strip() else []
        elif current_speaker:
            current_lines.append(line)
        else:
            raise ValueError(
                f"Roteiro sem rótulo de locutor na linha {line_number}; "
                "esperado [MULHER]: ou [HOMEM]:."
            )
    save_turn()

    speakers = {turn.speaker for turn in turns if turn.text}
    if speakers != {"MULHER", "HOMEM"}:
        raise ValueError("O roteiro precisa conter falas identificadas de [MULHER] e [HOMEM].")

    batches: list[SpeechBatch] = []
    for turn in turns:
        batches.extend(
            SpeechBatch(turn.speaker, text)
            for text in split_into_batches(turn.text, max_chars)
        )
    return batches


class DialogueStreamParser:
    """Extract complete speaker turns as soon as the next speaker tag arrives."""

    _tag_pattern = re.compile(
        r"(?m)^\s*(?:\*\*)?\[(MULHER|HOMEM)\](?:\*\*)?\s*:\s*"
    )

    def __init__(self, max_chars: int = 1800) -> None:
        self.max_chars = max_chars
        self._text = ""
        self._emitted_turns = 0

    def feed(self, text: str) -> list[SpeechBatch]:
        self._text += text
        markers = list(self._tag_pattern.finditer(self._text))
        batches: list[SpeechBatch] = []

        while self._emitted_turns + 1 < len(markers):
            marker = markers[self._emitted_turns]
            next_marker = markers[self._emitted_turns + 1]
            turn_text = self._text[marker.end():next_marker.start()].strip()
            speaker = marker.group(1).upper()
            if turn_text and re.search(r"[.!?…][\"'”’)]*\s*$", turn_text):
                batches.extend(
                    SpeechBatch(speaker, part)
                    for part in split_into_batches(turn_text, self.max_chars)
                )
            self._emitted_turns += 1

        return batches

    def finish(self) -> list[SpeechBatch]:
        markers = list(self._tag_pattern.finditer(self._text))
        speakers = {marker.group(1).upper() for marker in markers}
        if speakers != {"MULHER", "HOMEM"}:
            raise ValueError("O roteiro precisa conter falas identificadas de [MULHER] e [HOMEM].")
        if not markers:
            raise ValueError("A NVIDIA não gerou falas com os rótulos [MULHER] e [HOMEM].")

        for marker, next_marker in zip(markers, markers[1:]):
            turn_text = self._text[marker.end():next_marker.start()].strip()
            if turn_text and not re.search(r"[.!?…][\"'”’)]*\s*$", turn_text):
                raise ValueError(
                    f"A fala de [{marker.group(1).upper()}] terminou sem pontuação final; "
                    "o roteiro pode estar truncado."
                )

        final_marker = markers[-1]
        final_text = self._text[final_marker.end():].strip()
        if not final_text:
            return []
        if not re.search(r"[.!?…][\"'”’)]*\s*$", final_text):
            raise ValueError("A fala final do roteiro está incompleta; não será sintetizada.")
        return [
            SpeechBatch(markers[-1].group(1).upper(), part)
            for part in split_into_batches(final_text, self.max_chars)
        ]
