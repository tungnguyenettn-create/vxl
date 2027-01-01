import os
import re
import sys
import tempfile
import unittest

BENCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.path.abspath(os.path.join(BENCH_DIR, "..", "..", ".."))
sys.path.insert(0, os.path.join(BENCH_DIR, "tools"))

import gen_golden_v2 as gen


class TestGenGoldenV2(unittest.TestCase):
    def test_pack_4bit_low_nibble_even(self):
        self.assertEqual(gen.pack_4bit([0x3, 0xC, 0xF, 0x0]), bytes([0xC3, 0x0F]))

    def test_default_20_images_match_v2_infer_and_spec(self):
        gdir = os.path.join(REPO_DIR, "v2", "person_cnn_accelarator_v2", "golden_output_mem")
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "golden_v2.h")
            meta = gen.generate_header(gdir, out, verify_infer=True)
            self.assertEqual(meta["count"], 20)
            self.assertEqual(meta["pos"], 7)
            self.assertEqual(meta["neg"], 13)
            self.assertEqual(meta["mismatch"], 0)
            with open(out, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("#define GOLDEN_V2_THRESH 12912", text)
            self.assertIn('"edge14_sparse_1pct_15"', text)
            self.assertIn("13504", text)
            self.assertIn("101376", text)
            self.assertIn("-48384", text)
            self.assertEqual(len(re.findall(r"0x[0-9a-fA-F]{2}", text)), 20 * 2048)

    def test_detects_mismatch_when_expected_d_corrupted(self):
        gdir = os.path.join(REPO_DIR, "v2", "person_cnn_accelarator_v2", "golden_output_mem")
        with self.assertRaises(ValueError):
            gen.check_one_vector(gdir, "rnd00", expected_d_override=-999)


if __name__ == "__main__":
    unittest.main()
