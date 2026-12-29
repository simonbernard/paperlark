import unittest

from paperlark.core.embeddings import DIMENSION, shortened
from paperlark.pipeline.steps.embeddings import Chunk, chunk_pages, split_text
from paperlark.pipeline.types import Page


class SplitTextTests(unittest.TestCase):
    def test_short_text_is_one_chunk_and_blank_text_none(self):
        self.assertEqual(split_text("  Rechnung 4711  "), ["Rechnung 4711"])
        self.assertEqual(split_text(" \n "), [])

    def test_long_text_is_cut_at_paragraphs_with_overlap(self):
        paragraphs = [f"Absatz {number} " + "wort " * 30 for number in range(12)]
        text = "\n\n".join(paragraphs)
        chunks = split_text(text, size=500, overlap=100)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 500 for chunk in chunks))
        self.assertTrue(chunks[0].endswith(paragraphs[2].strip()))
        # Each chunk starts inside its predecessor.
        for previous, chunk in zip(chunks, chunks[1:]):
            self.assertIn(chunk[:30], previous)
        self.assertIn("Absatz 11", chunks[-1])

    def test_text_without_spaces_still_advances(self):
        chunks = split_text("x" * 1200, size=500, overlap=100)
        self.assertEqual([len(chunk) for chunk in chunks], [500, 500, 400])


class ChunkPagesTests(unittest.TestCase):
    def test_chunks_stay_on_their_page_and_include_descriptions(self):
        pages = (
            Page(1, "Seite eins", "text_layer"),
            Page(2, "", "vision"),
            Page(3, "", "vision", "Green meadow"),
        )
        self.assertEqual(chunk_pages(pages), [
            Chunk(0, 1, 1, "Seite eins"),
            Chunk(1, 3, 3, "Green meadow"),
        ])
        # The facts follow the pages as one chunk on no page.
        self.assertEqual(chunk_pages(pages, ("Betreff: Wiese", "Schlagwörter: Natur"))[-1],
                         Chunk(2, None, None, "Betreff: Wiese\nSchlagwörter: Natur"))


class ShortenedTests(unittest.TestCase):
    def test_longer_vectors_are_cut_and_normalized(self):
        vector = [3.0, 4.0] + [0.0] * (DIMENSION - 2) + [9.0] * 1536
        cut = shortened(vector)
        self.assertEqual(len(cut), DIMENSION)
        self.assertEqual(cut[:2], [0.6, 0.8])
        self.assertEqual(shortened(cut), cut)
        with self.assertRaisesRegex(ValueError, "at least 1024"):
            shortened([1.0] * 768)


if __name__ == "__main__":
    unittest.main()
