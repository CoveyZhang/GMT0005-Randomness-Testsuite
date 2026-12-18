"""C11 高性能内核 (gmt0005.dll) 的线程安全 ctypes 封装。"""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Tuple

from .spec import (
    TEST_APPROX_ENTROPY,
    TEST_AUTOCORRELATION,
    TEST_BINARY_DERIV,
    TEST_BLOCK_FREQ,
    TEST_CUSUM,
    TEST_DFT,
    TEST_DFT_2012,
    TEST_LINEAR_COMPLEXITY,
    TEST_LONGEST_RUN,
    TEST_LONGEST_RUN_2012,
    TEST_MATRIX_RANK,
    TEST_MAURER,
    TEST_MONOBIT,
    TEST_POKER,
    TEST_RUNS,
    TEST_RUNS_DIST,
    TEST_RUNS_DIST_2012,
    TEST_SERIAL,
    TaskSpec,
)

GMT_OK = 0
GMT_ERR_INVALID = -1
GMT_ERR_NOMEM = -2


class _CGmtResult(ctypes.Structure):
    _fields_ = [
        ("status", ctypes.c_int),
        ("stat", ctypes.c_double),
        ("p_value", ctypes.c_double),
        ("q_value", ctypes.c_double),
        ("stat2", ctypes.c_double),
        ("p_value2", ctypes.c_double),
        ("q_value2", ctypes.c_double),
    ]


class _CGmtTask(ctypes.Structure):
    _fields_ = [
        ("test_id", ctypes.c_int),
        ("param1", ctypes.c_int),
        ("param2", ctypes.c_int),
    ]


@dataclass(frozen=True)
class ItemResult:
    status: int
    stat: float
    p_value: float
    q_value: float
    p_value1: float | None = None
    p_value2: float | None = None


def _load_library() -> ctypes.CDLL:
    pkg_dir = Path(__file__).resolve().parent
    lib_name = "gmt0005.dll" if os.name == "nt" else "libgmt0005.so"
    lib_path = pkg_dir / lib_name
    if not lib_path.exists():
        raise FileNotFoundError(
            f"未找到 C 检测内核 {lib_path}，请先运行 build.ps1 进行编译。"
        )
    lib = ctypes.CDLL(str(lib_path))

    lib.gmt_igamc.argtypes = [ctypes.c_double, ctypes.c_double]
    lib.gmt_igamc.restype = ctypes.c_double
    lib.gmt_igam.argtypes = [ctypes.c_double, ctypes.c_double]
    lib.gmt_igam.restype = ctypes.c_double
    lib.gmt_normal_cdf.argtypes = [ctypes.c_double]
    lib.gmt_normal_cdf.restype = ctypes.c_double

    lib.gmt_reverse_byte_bits.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    lib.gmt_reverse_byte_bits.restype = None

    lib.gmt_pack_ascii.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_uint64),
    ]
    lib.gmt_pack_ascii.restype = ctypes.c_int

    lib.gmt_run_tasks.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint64,
        ctypes.POINTER(_CGmtTask),
        ctypes.c_int,
        ctypes.POINTER(_CGmtResult),
    ]
    lib.gmt_run_tasks.restype = ctypes.c_int

    lib.gmt_uniformity_pt.argtypes = [
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_double),
    ]
    lib.gmt_uniformity_pt.restype = ctypes.c_double

    return lib


class Engine:
    """线程安全的 GM/T 0005-2021 检测引擎。"""

    def __init__(self) -> None:
        self._lib = _load_library()

    def igamc(self, a: float, x: float) -> float:
        return float(self._lib.gmt_igamc(a, x))

    def uniformity_pt(self, bins: Sequence[int]) -> Tuple[float, float]:
        k = len(bins)
        arr = (ctypes.c_uint64 * k)(*bins)
        out_v = ctypes.c_double()
        pt = float(self._lib.gmt_uniformity_pt(arr, k, ctypes.byref(out_v)))
        return pt, float(out_v.value)

    def reverse_bits(self, data: bytes) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        self._lib.gmt_reverse_byte_bits(buf, len(data))
        return buf.raw

    def pack_ascii_bits(self, raw_ascii: bytes) -> Tuple[bytes, int]:
        """将含 '0'/'1' 及空白字符的 ASCII 字节串打包为 MSB-first 紧凑字节。"""
        cap = (len(raw_ascii) + 7) // 8 + 1
        out = ctypes.create_string_buffer(cap)
        n_bits = ctypes.c_uint64(0)
        rc = self._lib.gmt_pack_ascii(
            raw_ascii, len(raw_ascii), out, cap, ctypes.byref(n_bits)
        )
        if rc != GMT_OK:
            raise ValueError("ASCII 序列包含除 '0'、'1' 及空白以外的非法字符。")
        nb = int(n_bits.value)
        n_bytes = (nb + 7) // 8
        return out.raw[:n_bytes], nb

    def run_tasks(
        self,
        data: bytes,
        n_bits: int,
        tasks: Sequence[TaskSpec],
        *,
        lsb_first: bool = False,
    ) -> List[ItemResult]:
        """对单个样本执行一组 TaskSpec，返回按独立检测项展开后的 ItemResult 列表。"""
        if lsb_first:
            data = self.reverse_bits(data)
        n_tasks = len(tasks)
        c_tasks = (_CGmtTask * n_tasks)(
            *(_CGmtTask(t.test_id, t.param1, t.param2) for t in tasks)
        )
        c_results = (_CGmtResult * n_tasks)()
        rc = self._lib.gmt_run_tasks(data, n_bits, c_tasks, n_tasks, c_results)
        if rc != GMT_OK:
            raise RuntimeError(f"gmt_run_tasks failed with code {rc}")

        expanded: List[ItemResult] = []
        for task, res in zip(tasks, c_results):
            if task.test_id == TEST_SERIAL:
                if task.combine_serial:
                    # GM/T 0005-2012 Section 4.4.5(f): pass iff P_value1 >= alpha AND P_value2 >= alpha
                    expanded.append(ItemResult(
                        res.status, res.stat,
                        min(res.p_value, res.p_value2),
                        min(res.q_value, res.q_value2),
                        p_value1=res.p_value,
                        p_value2=res.p_value2,
                    ))
                else:
                    expanded.append(ItemResult(res.status, res.stat, res.p_value, res.q_value))
                    expanded.append(ItemResult(res.status, res.stat2, res.p_value2, res.q_value2))
            else:
                expanded.append(ItemResult(res.status, res.stat, res.p_value, res.q_value))
        return expanded

    def run_single(
        self,
        data: bytes,
        n_bits: int,
        test_id: int,
        param1: int = 0,
        param2: int = 0,
    ) -> _CGmtResult:
        """运行单个 C 检测函数，返回原始结果结构（供单元测试与快速调用）。"""
        c_task = (_CGmtTask * 1)(_CGmtTask(test_id, param1, param2))
        c_res = (_CGmtResult * 1)()
        rc = self._lib.gmt_run_tasks(data, n_bits, c_task, 1, c_res)
        if rc != GMT_OK:
            raise RuntimeError(f"gmt_run_tasks failed with code {rc}")
        return c_res[0]

    # Convenience wrappers matching Section 5
    def monobit(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_MONOBIT)

    def block_freq(self, data: bytes, n_bits: int, m: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_BLOCK_FREQ, m)

    def poker(self, data: bytes, n_bits: int, m: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_POKER, m)

    def serial(self, data: bytes, n_bits: int, m: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_SERIAL, m)

    def runs(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_RUNS)

    def runs_dist(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_RUNS_DIST)

    def longest_run(self, data: bytes, n_bits: int, m: int, target_bit: int = 1) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_LONGEST_RUN, m, target_bit)

    def binary_deriv(self, data: bytes, n_bits: int, k: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_BINARY_DERIV, k)

    def autocorrelation(self, data: bytes, n_bits: int, d: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_AUTOCORRELATION, d)

    def matrix_rank(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_MATRIX_RANK)

    def cusum(self, data: bytes, n_bits: int, backward: int = 0) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_CUSUM, backward)

    def approx_entropy(self, data: bytes, n_bits: int, m: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_APPROX_ENTROPY, m)

    def linear_complexity(self, data: bytes, n_bits: int, m: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_LINEAR_COMPLEXITY, m)

    def maurer(self, data: bytes, n_bits: int, L: int = 7, Q: int = 1280) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_MAURER, L, Q)

    def dft(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_DFT)

    # GM/T 0005-2012 variants
    def runs_dist_2012(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_RUNS_DIST_2012)

    def longest_run_2012(self, data: bytes, n_bits: int, m: int, target_bit: int = 1) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_LONGEST_RUN_2012, m, target_bit)

    def dft_2012(self, data: bytes, n_bits: int) -> _CGmtResult:
        return self.run_single(data, n_bits, TEST_DFT_2012)


_default_engine: Engine | None = None


def get_engine() -> Engine:
    global _default_engine
    if _default_engine is None:
        _default_engine = Engine()
    return _default_engine
