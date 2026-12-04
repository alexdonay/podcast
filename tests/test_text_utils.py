import unittest

from podcast_generator.text_utils import (
    DialogueStreamParser,
    split_dialogue_into_batches,
    split_into_batches,
)


class SplitIntoBatchesTests(unittest.TestCase):
    def test_splits_at_sentence_boundary_and_respects_limit(self):
        batches = split_into_batches("Primeira frase. Segunda frase. Terceira frase.", 24)
        self.assertEqual(batches, ["Primeira frase.", "Segunda frase.", "Terceira frase."])
        self.assertTrue(all(len(batch) <= 24 for batch in batches))

    def test_splits_long_sentence_without_losing_words(self):
        text = "palavra " * 100
        batches = split_into_batches(text, 40)
        self.assertTrue(all(len(batch) <= 40 for batch in batches))
        self.assertEqual(" ".join(batches), text.strip())

    def test_empty_text_returns_no_batches(self):
        self.assertEqual(split_into_batches("  \n "), [])

    def test_dialogue_batches_keep_the_right_speaker(self):
        batches = split_dialogue_into_batches(
            "[MULHER]: Olá!\n[HOMEM]: Oi, vamos começar.\n[MULHER]: Vamos sim.",
            300,
        )
        self.assertEqual(
            [(batch.speaker, batch.text) for batch in batches],
            [
                ("MULHER", "Olá!"),
                ("HOMEM", "Oi, vamos começar."),
                ("MULHER", "Vamos sim."),
            ],
        )

    def test_dialogue_requires_both_speakers(self):
        with self.assertRaisesRegex(ValueError, "MULHER.*HOMEM"):
            split_dialogue_into_batches("[MULHER]: Só uma voz falando.")

    def test_stream_parser_rejects_an_incomplete_last_turn(self):
        parser = DialogueStreamParser()
        parser.feed("[MULHER]: Oi!\n[HOMEM]: Olá, eu estava dizendo Vyg")
        with self.assertRaisesRegex(ValueError, "incompleta"):
            parser.finish()

    def test_stream_parser_emits_completed_turn_before_script_ends(self):
        parser = DialogueStreamParser(max_chars=300)
        first_turn = parser.feed("[MULHER]: Primeira fala completa.\n")
        self.assertEqual(first_turn, [])

        first_turn = parser.feed("[HOMEM]:")
        self.assertEqual(
            [(batch.speaker, batch.text) for batch in first_turn],
            [("MULHER", "Primeira fala completa.")],
        )

        final_turn = parser.feed(" Segunda fala completa.")
        self.assertEqual(final_turn, [])
        self.assertEqual(
            [(batch.speaker, batch.text) for batch in parser.finish()],
            [("HOMEM", "Segunda fala completa.")],
        )


if __name__ == "__main__":
    unittest.main()
