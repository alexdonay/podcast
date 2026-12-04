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
