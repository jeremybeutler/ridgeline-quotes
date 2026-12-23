"""Offline tests: no Gemini key or network needed.  Run: python -m unittest

fixtures/extractions.json holds the extraction step's result for the six RFQs. It was rebuilt from the
committed outputs/ (the original Gemini cache is not in git), so it tests matching and review, not reading.
"""
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from ridgeline import pipeline
from ridgeline.config import OUTPUT_DIR, RFQ_DIR
from ridgeline.extract import ExtractionResult, _route, quantity_in_source
from ridgeline.schema import ExtractedLine, ExtractedRFQ

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "extractions.json").read_text(encoding="utf-8"))


def line(text, quantity=2, unit=None, source=None, **fields):
    ex = ExtractedLine(as_written=text, quantity=quantity, unit_raw=unit, **{"description": text, **fields})
    return pipeline.build_line(1, ex, [ex], source or f"{text} qty {quantity} {unit or ''}")


class CommittedOutputs(unittest.TestCase):
    def test_replay_reproduces_every_output_file(self):
        self.assertEqual(len(FIXTURES), 6)
        for rfq_id, data in FIXTURES.items():
            with self.subTest(rfq_id):
                source = _route(next(RFQ_DIR.glob(f"{rfq_id}.*")))[2]
                got = pipeline.to_output(ExtractionResult(rfq_id, ExtractedRFQ(**data), source))
                want = json.loads((OUTPUT_DIR / f"{rfq_id}.json").read_text(encoding="utf-8"))
                self.assertEqual(got.model_dump(), want)


class DescriptionMatching(unittest.TestCase):
    def test_request_that_fits_two_parts_goes_to_review(self):
        for text in ("#40 roller chain", "JIC -08 fitting", "motor 3 phase 1800 rpm", "1/4 wire rope",
                     "1/4 push-to-connect", "1 in bore bearing"):
            with self.subTest(text):
                out = line(text)
                self.assertIn("ambiguous_match", out.flags)
                self.assertTrue(out.needs_review)

    def test_word_missing_from_the_catalog_part_goes_to_review(self):
        for text in ("1/2 brass check valve", "1/2 air hose"):
            with self.subTest(text):
                self.assertTrue(line(text).needs_review)

    def test_fully_specified_request_is_still_auto_accepted(self):
        for text, pn in (("6204-2RS bearing", "RL171482"), ("A42 belt", "RL112676"),
                         ("#40 roller chain connecting link", "RL147819")):
            with self.subTest(text):
                out = line(text)
                self.assertEqual((out.ridgeline_part_number, out.needs_review), (pn, False))


class PartNumbers(unittest.TestCase):
    def test_ridgeline_number_that_contradicts_the_description(self):
        out = line("RL171482 6205-2RS bearing", ridgeline_pn_written="RL171482", description="6205-2RS bearing")
        self.assertIn("rl_pn_disagrees", out.flags)
        self.assertTrue(out.needs_review)

    def test_unknown_ridgeline_number(self):
        out = line("RL999999 6204-2RS bearing", ridgeline_pn_written="RL999999")
        self.assertEqual(out.ridgeline_part_number, "RL171482")
        self.assertIn("rl_pn_unknown", out.flags)
        self.assertTrue(out.needs_review)

    def test_ridgeline_number_alone_or_agreeing_is_auto_accepted(self):
        for description in (None, "RL171482", "RL171482 x 2", "6204-2RS bearing"):
            with self.subTest(description):
                out = line("RL171482 6204-2RS bearing", ridgeline_pn_written="RL171482", description=description)
                self.assertFalse(out.needs_review)

    def test_cross_reference_to_the_wrong_material(self):
        out = line("NF-220420 1 in stainless ball valve", competitor_pn="NF-220420",
                   description="1 in stainless ball valve")
        self.assertIn("xref_disagrees", out.flags)
        self.assertTrue(out.needs_review)


class Units(unittest.TestCase):
    BOLTS = "hex bolts 3/8-16 x 1 gr5"      # sold in boxes of 100

    def test_pieces_of_a_boxed_item(self):
        for quantity, unit, flag in ((50, None, "unit_unclear"), (300, None, "unit_conversion"),
                                     (300, "ea", "unit_conversion"), (3, "cases", "unit_conversion")):
            with self.subTest(quantity=quantity, unit=unit):
                out = line(self.BOLTS, quantity, unit)
                self.assertIn(flag, out.flags)
                self.assertTrue(out.needs_review)

    def test_boxes_of_a_boxed_item(self):
        self.assertFalse(line(self.BOLTS, 3, "boxes").needs_review)


class Grounding(unittest.TestCase):
    def test_quantity_must_be_written(self):
        out = line("6204-2RS bearing", 200, source="20 ea 6204-2RS bearing")
        self.assertIn("quantity_not_in_source", out.flags)
        self.assertTrue(out.needs_review)

    def test_quantity_formats(self):
        for q, text in ((4, "tires x4"), (10, "10ea"), (1000, "1,000 pcs"), (2, "two boxes"), (40, "to 40, we"),
                        (3, "3 cases"), (12, "a dozen"), (6, "| 6.0 |"), (24, "qty: 24.")):
            with self.subTest(text):
                self.assertTrue(quantity_in_source(q, text))
        for q, text in ((42, "A42 belts"), (3, "3/8 bolt"), (6204, "6204-2RS"), (2, "20 ea")):
            with self.subTest(text):
                self.assertFalse(quantity_in_source(q, text))

    def test_misread_number_or_part_number(self):
        out = line("6205-2RS bearing", description="6204-2RS bearing")
        self.assertIn("not_in_source", out.flags)
        out = line("NF-220418 ball valve", competitor_pn="NF-220420")
        self.assertIn("not_in_source", out.flags)


class FailedGeminiCall(unittest.TestCase):
    def run_main(self, out_dir):
        res = ExtractionResult("rfq_x", None, "text", status="parse_failed", note="n", errors=["429"], call_failed=True)
        with mock.patch.object(pipeline, "extract", return_value=res), \
                mock.patch.object(pipeline, "OUTPUT_DIR", out_dir), \
                mock.patch.object(pipeline.write, "__defaults__", (out_dir,)), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return pipeline.main(["rfq_x.txt"])

    def test_keeps_an_earlier_good_output(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rfq_x.json"
            path.write_text('{"lines": [{"flags": []}]}')
            self.assertEqual(self.run_main(Path(d)), 1)
            self.assertEqual(path.read_text(), '{"lines": [{"flags": []}]}')

    def test_writes_a_review_placeholder_when_there_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_main(Path(d)), 1)
            out = json.loads((Path(d) / "rfq_x.json").read_text())
            self.assertEqual(out["lines"][0]["flags"], ["parse_failed"])


if __name__ == "__main__":
    unittest.main()
