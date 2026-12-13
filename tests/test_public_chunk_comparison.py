import importlib.util
from pathlib import Path
import re
from types import SimpleNamespace
import unittest

PATH = Path(__file__).resolve().parents[1] / "eval/public-study/run_chunk_comparison.py"
SPEC = importlib.util.spec_from_file_location("run_chunk_comparison", PATH)
ab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ab)


class TestTokenizer:
    @staticmethod
    def num_special_tokens_to_add(pair=False):
        return 2

    def __call__(self, text, *, add_special_tokens, truncation, return_offsets_mapping=False):
        matches = list(re.finditer(r"\S+", text))
        result = {"input_ids": [1] * (len(matches) + (2 if add_special_tokens else 0))}
        if return_offsets_mapping:
            result["offset_mapping"] = [match.span() for match in matches]
        return result


class ChunkComparisonTests(unittest.TestCase):
    def test_short_stays_whole_and_long_keeps_tail(self):
        tokenizer = TestTokenizer()
        self.assertEqual(ab.chunks_for("short text", tokenizer, 4), ["short text"])
        self.assertEqual(ab.chunks_for("first two 中文 后面 tail", tokenizer, 4),
                         ["first two", "中文 后面", "tail"])

    def test_duplicate_chunks_do_not_fill_top_k(self):
        self.assertEqual(ab.rank_parents(["a", "a", "a", "b", "c", "d"],
                                         [.99, .98, .97, .90, .80, -.10], 3),
                         ["a", "b", "c"])
        self.assertEqual(ab.rank_parents(["b", "a"], [.5, .5]), ["a", "b"])

    def test_paired_accounting_keeps_ties(self):
        rows = [{"whole": {"r": a}, "chunks": {"r": b}}
                for a, b in [(0, 1), (1, 0), (1, 1)]]
        self.assertEqual(ab.paired(rows, "r"), {
            "whole": 2 / 3, "chunks": 2 / 3, "wins": 1, "losses": 1, "ties": 1,
        })

    def test_end_to_end_recovers_signal_past_encoder_window(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("NumPy is an optional local-eval dependency")

        class Embed:
            model = SimpleNamespace(tokenizer=TestTokenizer(), max_seq_length=4)

            def embed(self, texts):
                return [[1.0, 0.0] if set(s.split()[:2]) & {"needle", "query"}
                        else [0.0, 1.0] for s in texts]

        docs = [{"doc_id": "relevant", "text": "one two needle"},
                {"doc_id": "other", "text": "other corpus"}]
        queries = [{"id": "q1", "query": "query", "expected": ["relevant"]}]
        result = ab.compare(docs, queries, Embed())
        self.assertEqual(result["paired"]["recall_at_3"]["wins"], 1)
        self.assertEqual(result["rows"][0]["whole"]["ids"], [])
        self.assertEqual(result["rows"][0]["chunks"]["ids"], ["relevant"])
        self.assertEqual(result["profiles"]["chunks"]["vector_rows"], 3)


if __name__ == "__main__":
    unittest.main()
