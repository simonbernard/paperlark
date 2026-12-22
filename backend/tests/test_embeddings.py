import unittest

from paperlark.pipeline.embeddings import chunk_pages, split_text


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
            {"page": 1, "text": "Seite eins", "description": None},
            {"page": 2, "text": "", "description": None},
            {"page": 3, "text": "", "description": "Green meadow"},
        )
        self.assertEqual(chunk_pages(pages), [
            {"chunk": 0, "page_from": 1, "page_to": 1, "text": "Seite eins"},
            {"chunk": 1, "page_from": 3, "page_to": 3, "text": "Green meadow"},
        ])


if __name__ == "__main__":
    unittest.main()
