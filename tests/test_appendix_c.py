"""GM/T 0005-2021 附录 C 全部 16 例标准向量及引擎/判定回归测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from gmt0005.engine import GMT_OK, Engine
from gmt0005.report import export_csv, export_html, export_json
from gmt0005.runner import run_file_test, run_quick_sample
from gmt0005.spec import PRESETS, min_pass_count

S128 = (
    "1100110000010101011011000100110011100000000000100100110101010001"
    "0001001111010110100000001101011111001100111001101101100010110010"
)
S100 = (
    "11001001000011111101101010100010001000010110100011"
    "00001000110100110001001100011001100010100010111000"
)


def _compute_e_bits(n_bits: int) -> bytes:
    """使用二分裂法计算自然常数 e = 10.10110111...₂ 的前 n_bits 位（含整数部分 10）。"""
    def bs(a: int, b: int) -> tuple[int, int]:
        if b - a == 1:
            return 1, b
        m = (a + b) // 2
        p1, q1 = bs(a, m)
        p2, q2 = bs(m, b)
        return p1 * q2 + p2, q1 * q2

    # 75000! > 2^1100000 > 2^1000000
    p, q = bs(0, 75000)
    # e = 1 + p/q = (p + q) / q; integer part is 2 (2 bits: 10)
    val = ((p + q) << (n_bits - 2)) // q
    return val.to_bytes((n_bits + 7) // 8, "big")


class TestAppendixC(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.eng = Engine()
        cls.b128, cls.n128 = cls.eng.pack_ascii_bits(S128.encode())
        cls.b100, cls.n100 = cls.eng.pack_ascii_bits(S100.encode())
        cls.e_1m = _compute_e_bits(1_000_000)

    def _assert_res(self, r, exp_v, exp_p, exp_q, places=6) -> None:
        self.assertEqual(r.status, GMT_OK)
        if exp_v is not None:
            self.assertAlmostEqual(r.stat, exp_v, places=places)
        self.assertAlmostEqual(r.p_value, exp_p, places=places)
        self.assertAlmostEqual(r.q_value, exp_q, places=places)

    def test_c01_monobit(self) -> None:
        self._assert_res(self.eng.monobit(self.b128, self.n128), -1.237437, 0.215925, 0.892038)

    def test_c02_block_freq(self) -> None:
        self._assert_res(self.eng.block_freq(self.b100, self.n100, 10), 7.200, 0.706438, 0.706438)

    def test_c03_poker(self) -> None:
        self._assert_res(self.eng.poker(self.b128, self.n128, 4), 19.000, 0.213734, 0.213734)

    def test_c04_serial(self) -> None:
        r = self.eng.serial(self.b128, self.n128, 2)
        self.assertEqual(r.status, GMT_OK)
        self.assertAlmostEqual(r.stat, 1.656250, places=6)
        self.assertAlmostEqual(r.p_value, 0.436868, places=6)
        self.assertAlmostEqual(r.q_value, 0.436868, places=6)
        self.assertAlmostEqual(r.stat2, 0.125, places=6)
        self.assertAlmostEqual(r.p_value2, 0.723674, places=6)
        self.assertAlmostEqual(r.q_value2, 0.723674, places=6)

    def test_c05_runs(self) -> None:
        self._assert_res(self.eng.runs(self.b128, self.n128), 0.494817, 0.620729, 0.310364)

    def test_c06_runs_dist(self) -> None:
        self._assert_res(self.eng.runs_dist(self.b128, self.n128), 0.060606, 0.970152, 0.970152)

    def test_c07_longest_run(self) -> None:
        self._assert_res(self.eng.longest_run(self.b128, self.n128, 8, 1), 4.882605, 0.180598, 0.180598)
        self._assert_res(self.eng.longest_run(self.b128, self.n128, 8, 0), 0.842410, 0.839299, 0.839299)

    def test_c08_binary_deriv(self) -> None:
        self._assert_res(self.eng.binary_deriv(self.b128, self.n128, 3), -2.057183, 0.039669, 0.980166)

    def test_c09_autocorrelation(self) -> None:
        self._assert_res(self.eng.autocorrelation(self.b128, self.n128, 1), 0.266207, 0.790080, 0.395040)

    def test_c10_matrix_rank_e(self) -> None:
        self._assert_res(self.eng.matrix_rank(self.e_1m, 1_000_000), 2.358278, 0.307543, 0.307543)

    def test_c11_cusum(self) -> None:
        self._assert_res(self.eng.cusum(self.b100, self.n100, 0), None, 0.219194, 0.219194)
        self._assert_res(self.eng.cusum(self.b100, self.n100, 1), None, 0.114866, 0.114866)

    def test_c12_approx_entropy(self) -> None:
        self._assert_res(self.eng.approx_entropy(self.b100, self.n100, 2), 5.550792, 0.235301, 0.235301)

    def test_c13_linear_complexity_e(self) -> None:
        self._assert_res(
            self.eng.linear_complexity(self.e_1m, 1_000_000, 1000), 2.706147, 0.844721, 0.844721
        )

    def test_c14_maurer_e(self) -> None:
        self._assert_res(
            self.eng.maurer(self.e_1m, 1_000_000, 7, 1280), 1.074569, 0.282568, 0.141284
        )

    def test_c15_dft(self) -> None:
        self._assert_res(self.eng.dft(self.b100, self.n100), 0.447214, 0.654721, 0.327360)

    def test_c16_uniformity(self) -> None:
        pt, _ = self.eng.uniformity_pt([2, 5, 8, 7, 2, 5, 2, 8, 9, 2])
        self.assertAlmostEqual(pt, 0.096578, places=6)


class TestSpecAndRunner(unittest.TestCase):
    def test_presets_item_counts(self) -> None:
        self.assertEqual(PRESETS["20k"].item_count, 22)
        self.assertEqual(PRESETS["1m"].item_count, 27)
        self.assertEqual(PRESETS["100m"].item_count, 30)

    def test_min_pass_count(self) -> None:
        req, _ = min_pass_count(1000, 0.01)
        self.assertEqual(req, 981)
        req1, _ = min_pass_count(1, 0.01)
        self.assertEqual(req1, 1)

    def test_all_zeros_rejected(self) -> None:
        eng = Engine()
        zeros = b"\x00" * 2500
        self.assertEqual(eng.monobit(zeros, 20000).p_value, 0.0)
        self.assertEqual(eng.runs(zeros, 20000).p_value, 0.0)

    def test_dft_prime_length_bluestein(self) -> None:
        # 127 is prime -> exercises Bluestein fallback
        eng = Engine()
        data = os.urandom(16)
        r = eng.dft(data, 127)
        self.assertEqual(r.status, GMT_OK)
        self.assertGreaterEqual(r.p_value, 0.0)
        self.assertLessEqual(r.p_value, 1.0)

    def test_lsb_bit_order_roundtrip(self) -> None:
        eng = Engine()
        b, n = eng.pack_ascii_bits(S128.encode())
        rev = eng.reverse_bits(b)
        r1 = eng.run_tasks(b, n, PRESETS["20k"].tasks[:1], lsb_first=False)
        r2 = eng.run_tasks(rev, n, PRESETS["20k"].tasks[:1], lsb_first=True)
        self.assertAlmostEqual(r1[0].p_value, r2[0].p_value, places=12)

    def test_file_runner_ascii_and_binary_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_bin = Path(td) / "ok.bin"
            p_bin.write_bytes(os.urandom(2500 * 10))
            rep = run_file_test(p_bin, preset_id="20k", workers=4)
            self.assertEqual(rep.sample_count, 10)
            self.assertEqual(rep.total_items, 22)
            # Exports
            parsed = json.loads(export_json(rep))
            self.assertEqual(len(parsed["items"]), 22)
            self.assertIn("单比特频数检测", export_csv(rep))
            self.assertIn("GM/T 0005—2021", export_html(rep))

            # Biased sample must fail
            p_bad = Path(td) / "bad.bin"
            raw = bytearray(os.urandom(2500 * 10))
            for i in range(0, len(raw), 2):
                raw[i] = 0xFF
            p_bad.write_bytes(raw)
            rep_bad = run_file_test(p_bad, preset_id="20k", workers=2)
            self.assertFalse(rep_bad.passed)

            # ASCII auto-detect
            p_txt = Path(td) / "one.txt"
            sample = os.urandom(2500)
            p_txt.write_text("".join(f"{byte:08b}" for byte in sample), encoding="ascii")
            rep_txt = run_file_test(p_txt, preset_id="20k", fmt="auto")
            self.assertEqual(rep_txt.source_format, "ascii")
            self.assertEqual(rep_txt.sample_count, 1)

            # Directory mode
            d_sub = Path(td) / "batch"
            d_sub.mkdir()
            for i in range(3):
                (d_sub / f"s{i}.bin").write_bytes(os.urandom(2500))
            rep_dir = run_file_test(d_sub, preset_id="20k")
            self.assertEqual(rep_dir.sample_count, 3)

    def test_quick_sample(self) -> None:
        res = run_quick_sample(S128, input_mode="bits")
        self.assertEqual(res["n_bits"], 128)
        self.assertGreater(res["total_items"], 10)
        hex_str = os.urandom(16).hex()
        res_h = run_quick_sample(hex_str, input_mode="hex")
        self.assertEqual(res_h["n_bits"], 128)


class TestGMT2012(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.eng = Engine()
        cls.b128, cls.n128 = cls.eng.pack_ascii_bits(S128.encode())
        cls.b100, cls.n100 = cls.eng.pack_ascii_bits(S100.encode())

    def test_preset_2012_metadata(self) -> None:
        p = PRESETS["2012-1m"]
        self.assertEqual(p.standard, "2012")
        self.assertEqual(p.sample_bits, 1_000_000)
        self.assertEqual(p.item_count, 22)
        self.assertFalse(p.has_uniformity)

    def test_runs_dist_2012_matches_formula(self) -> None:
        # Independent reference for GM/T 0005-2012 Section 4.4.7
        bits = S128
        n = len(bits)
        k = 0
        for i in range(1, 60):
            if (n - i + 3) / (2 ** (i + 2)) >= 5.0:
                k = i
            else:
                break
        b = [0] * (k + 1)
        g = [0] * (k + 1)
        cur, rlen = bits[0], 0
        for ch in bits:
            if ch == cur:
                rlen += 1
            else:
                if rlen <= k:
                    (b if cur == "1" else g)[rlen] += 1
                cur, rlen = ch, 1
        if rlen <= k:
            (b if cur == "1" else g)[rlen] += 1
        exp_v = sum(
            ((b[i] - (n - i + 3) / (2 ** (i + 2))) ** 2 + (g[i] - (n - i + 3) / (2 ** (i + 2))) ** 2)
            / ((n - i + 3) / (2 ** (i + 2)))
            for i in range(1, k + 1)
        )
        exp_p = self.eng.igamc(k - 1, exp_v / 2.0)

        r12 = self.eng.runs_dist_2012(self.b128, self.n128)
        r21 = self.eng.runs_dist(self.b128, self.n128)
        self.assertEqual(r12.status, GMT_OK)
        self.assertAlmostEqual(r12.stat, exp_v, places=10)
        self.assertAlmostEqual(r12.p_value, exp_p, places=10)
        self.assertNotAlmostEqual(r12.stat, r21.stat, places=3)

    def test_longest_run_2012_pi_table(self) -> None:
        # m=128: pi_2 differs (0.2493 vs 0.2494); m=10000: all 7 entries differ
        data = bytes([(i * 37 + 13) & 0xFF for i in range(125_000)])
        r12 = self.eng.longest_run_2012(data, 1_000_000, 10000, 1)
        r21 = self.eng.longest_run(data, 1_000_000, 10000, 1)
        self.assertEqual(r12.status, GMT_OK)
        self.assertNotAlmostEqual(r12.stat, r21.stat, places=4)

        r12_128 = self.eng.longest_run_2012(data, 10_000, 128, 1)
        r21_128 = self.eng.longest_run(data, 10_000, 128, 1)
        self.assertEqual(r12_128.status, GMT_OK)
        self.assertNotAlmostEqual(r12_128.stat, r21_128.stat, places=5)

    def test_dft_2012_variance_factor(self) -> None:
        import math

        r12 = self.eng.dft_2012(self.b100, self.n100)
        r21 = self.eng.dft(self.b100, self.n100)
        self.assertEqual(r12.status, GMT_OK)
        self.assertAlmostEqual(r12.stat / r21.stat, math.sqrt(4.0 / 3.8), places=10)

    def test_serial_2012_combined(self) -> None:
        raw = self.eng.serial(self.b128, self.n128, 2)
        task = [t for t in PRESETS["2012-1m"].tasks if t.key == "serial_2"][0]
        items = self.eng.run_tasks(self.b128, self.n128, [task])
        self.assertEqual(len(items), 1)
        self.assertAlmostEqual(items[0].p_value, min(raw.p_value, raw.p_value2), places=12)
        self.assertAlmostEqual(items[0].p_value1, raw.p_value, places=12)
        self.assertAlmostEqual(items[0].p_value2, raw.p_value2, places=12)

    def test_runner_and_quick_2012(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_bin = Path(td) / "s2.bin"
            p_bin.write_bytes(os.urandom(125_000 * 2))
            rep = run_file_test(p_bin, preset_id=None, standard="2012", workers=2)
            self.assertEqual(rep.standard, "GM/T 0005—2012")
            self.assertFalse(rep.has_uniformity)
            self.assertEqual(rep.sample_count, 2)
            self.assertEqual(rep.total_items, 22)
            self.assertTrue(all(it.uniformity_ok for it in rep.items))
            self.assertIn("GM/T 0005—2012", export_html(rep))
            self.assertIn("2012版无", export_html(rep))
            self.assertIn("不适用", export_csv(rep))
            self.assertFalse(json.loads(export_json(rep))["has_uniformity"])

        q = run_quick_sample(S128, standard="2012")
        self.assertEqual(q["standard"], "2012")
        self.assertFalse(q["has_uniformity"])
        self.assertTrue(all(it["q_value"] is None for it in q["items"]))
        self.assertEqual(q["items"][0]["section"], "4.4.2")
        # 2012 monobit V is |S_n|/sqrt(n) >= 0
        self.assertGreaterEqual(q["items"][0]["stat"], 0.0)


if __name__ == "__main__":
    unittest.main()
