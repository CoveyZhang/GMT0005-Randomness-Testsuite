"""GM/T 0005-2021 规范常量、检测项定义、附录 A 预设及第 6 章判定逻辑。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Default significance levels (Section 6.2 & 6.3)
DEFAULT_ALPHA = 0.01
DEFAULT_ALPHA_T = 0.0001
DEFAULT_BINS = 10
STANDARD_SAMPLE_COUNT = 1000

# C enum gmt_test_id_t
TEST_MONOBIT = 1
TEST_BLOCK_FREQ = 2
TEST_POKER = 3
TEST_SERIAL = 4
TEST_RUNS = 5
TEST_RUNS_DIST = 6
TEST_LONGEST_RUN = 7
TEST_BINARY_DERIV = 8
TEST_AUTOCORRELATION = 9
TEST_MATRIX_RANK = 10
TEST_CUSUM = 11
TEST_APPROX_ENTROPY = 12
TEST_LINEAR_COMPLEXITY = 13
TEST_MAURER = 14
TEST_DFT = 15

# GM/T 0005-2012 legacy variants
TEST_RUNS_DIST_2012 = 106
TEST_LONGEST_RUN_2012 = 107
TEST_DFT_2012 = 115

METHOD_NAMES: Dict[int, str] = {
    TEST_MONOBIT: "单比特频数检测",
    TEST_BLOCK_FREQ: "块内频数检测",
    TEST_POKER: "扑克检测",
    TEST_SERIAL: "重叠子序列检测",
    TEST_RUNS: "游程总数检测",
    TEST_RUNS_DIST: "游程分布检测",
    TEST_RUNS_DIST_2012: "游程分布检测",
    TEST_LONGEST_RUN: "块内最大游程检测",
    TEST_LONGEST_RUN_2012: "块内最大“1”游程检测",
    TEST_BINARY_DERIV: "二元推导检测",
    TEST_AUTOCORRELATION: "自相关检测",
    TEST_MATRIX_RANK: "矩阵秩检测",
    TEST_CUSUM: "累加和检测",
    TEST_APPROX_ENTROPY: "近似熵检测",
    TEST_LINEAR_COMPLEXITY: "线性复杂度检测",
    TEST_MAURER: "Maurer 通用统计检测",
    TEST_DFT: "离散傅立叶检测",
    TEST_DFT_2012: "离散傅立叶检测",
}

METHOD_SECTIONS: Dict[int, str] = {
    TEST_MONOBIT: "5.1",
    TEST_BLOCK_FREQ: "5.2",
    TEST_POKER: "5.3",
    TEST_SERIAL: "5.4",
    TEST_RUNS: "5.5",
    TEST_RUNS_DIST: "5.6",
    TEST_RUNS_DIST_2012: "4.4.7",
    TEST_LONGEST_RUN: "5.7",
    TEST_LONGEST_RUN_2012: "4.4.8",
    TEST_BINARY_DERIV: "5.8",
    TEST_AUTOCORRELATION: "5.9",
    TEST_MATRIX_RANK: "5.10",
    TEST_CUSUM: "5.11",
    TEST_APPROX_ENTROPY: "5.12",
    TEST_LINEAR_COMPLEXITY: "5.13",
    TEST_MAURER: "5.14",
    TEST_DFT: "5.15",
    TEST_DFT_2012: "4.4.16",
}


@dataclass(frozen=True)
class TaskSpec:
    """一次 C 内核调用对应的检测任务（2021 重叠子序列产生 2 个独立项，2012 合并为 1 项）。"""
    key: str
    test_id: int
    param1: int = 0
    param2: int = 0
    item_keys: Tuple[str, ...] = field(default_factory=tuple)
    item_labels: Tuple[str, ...] = field(default_factory=tuple)
    param_desc: str = "—"
    combine_serial: bool = False
    section_override: Optional[str] = None

    @property
    def method_name(self) -> str:
        return METHOD_NAMES[self.test_id]

    @property
    def section(self) -> str:
        return self.section_override or METHOD_SECTIONS[self.test_id]


def _t(
    key: str,
    test_id: int,
    p1: int = 0,
    p2: int = 0,
    param_desc: str = "—",
    label: Optional[str] = None,
    combine_serial: bool = False,
    section: Optional[str] = None,
) -> TaskSpec:
    if test_id == TEST_SERIAL and not combine_serial:
        return TaskSpec(
            key=key,
            test_id=test_id,
            param1=p1,
            param2=p2,
            item_keys=(f"{key}_p1", f"{key}_p2"),
            item_labels=(
                f"重叠子序列检测 (m={p1}, P_value1)",
                f"重叠子序列检测 (m={p1}, P_value2)",
            ),
            param_desc=f"m={p1}",
            section_override=section,
        )
    lbl = label or (
        f"{METHOD_NAMES[test_id]} ({param_desc})"
        if param_desc != "—"
        else METHOD_NAMES[test_id]
    )
    if test_id == TEST_SERIAL and combine_serial and not label:
        lbl = f"重叠子序列检测 (m={p1}, P1且P2)"
        param_desc = f"m={p1}"
    return TaskSpec(
        key=key,
        test_id=test_id,
        param1=p1,
        param2=p2,
        item_keys=(key,),
        item_labels=(lbl,),
        param_desc=param_desc,
        combine_serial=combine_serial,
        section_override=section,
    )


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    table_ref: str
    sample_bits: int
    tasks: Tuple[TaskSpec, ...]
    standard: str = "2021"
    standard_label: str = "GM/T 0005—2021"
    has_uniformity: bool = True

    @property
    def item_count(self) -> int:
        return sum(len(t.item_keys) for t in self.tasks)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "standard": self.standard,
            "standard_label": self.standard_label,
            "has_uniformity": self.has_uniformity,
            "table_ref": self.table_ref,
            "sample_bits": self.sample_bits,
            "sample_bytes": self.sample_bits // 8,
            "method_count": len({t.test_id for t in self.tasks}),
            "item_count": self.item_count,
            "tasks": [
                {
                    "key": t.key,
                    "section": t.section,
                    "method": t.method_name,
                    "param": t.param_desc,
                    "items": list(t.item_labels),
                }
                for t in self.tasks
            ],
        }


# Appendix A.1 — Table A.1 (20,000 bits, 12 methods, 22 independent items)
PRESET_20K = Preset(
    id="20k",
    name="20,000 比特样本（表 A.1）",
    table_ref="表 A.1",
    sample_bits=20_000,
    tasks=(
        _t("monobit", TEST_MONOBIT),
        _t("block_freq_1000", TEST_BLOCK_FREQ, 1000, param_desc="m=1000"),
        _t("poker_4", TEST_POKER, 4, param_desc="m=4"),
        _t("poker_8", TEST_POKER, 8, param_desc="m=8"),
        _t("serial_3", TEST_SERIAL, 3),
        _t("serial_5", TEST_SERIAL, 5),
        _t("runs", TEST_RUNS),
        _t("runs_dist", TEST_RUNS_DIST),
        _t("longest_run_128_1", TEST_LONGEST_RUN, 128, 1, param_desc="m=128, \"1\"游程",
           label="块内最大“1”游程检测 (m=128)"),
        _t("longest_run_128_0", TEST_LONGEST_RUN, 128, 0, param_desc="m=128, \"0\"游程",
           label="块内最大“0”游程检测 (m=128)"),
        _t("bin_deriv_3", TEST_BINARY_DERIV, 3, param_desc="k=3"),
        _t("bin_deriv_7", TEST_BINARY_DERIV, 7, param_desc="k=7"),
        _t("autocorr_2", TEST_AUTOCORRELATION, 2, param_desc="d=2"),
        _t("autocorr_8", TEST_AUTOCORRELATION, 8, param_desc="d=8"),
        _t("autocorr_16", TEST_AUTOCORRELATION, 16, param_desc="d=16"),
        _t("cusum_fwd", TEST_CUSUM, 0, param_desc="前向", label="累加和检测（前向）"),
        _t("cusum_bwd", TEST_CUSUM, 1, param_desc="后向", label="累加和检测（后向）"),
        _t("apen_2", TEST_APPROX_ENTROPY, 2, param_desc="m=2"),
        _t("apen_5", TEST_APPROX_ENTROPY, 5, param_desc="m=5"),
        _t("dft", TEST_DFT),
    ),
)

# Appendix A.2 — Table A.2 (1,000,000 bits, 15 methods, 27 independent items)
PRESET_1M = Preset(
    id="1m",
    name="1,000,000 比特样本（表 A.2）",
    table_ref="表 A.2",
    sample_bits=1_000_000,
    tasks=(
        _t("monobit", TEST_MONOBIT),
        _t("block_freq_10000", TEST_BLOCK_FREQ, 10000, param_desc="m=10000"),
        _t("poker_4", TEST_POKER, 4, param_desc="m=4"),
        _t("poker_8", TEST_POKER, 8, param_desc="m=8"),
        _t("serial_3", TEST_SERIAL, 3),
        _t("serial_5", TEST_SERIAL, 5),
        _t("runs", TEST_RUNS),
        _t("runs_dist", TEST_RUNS_DIST),
        _t("longest_run_10000_1", TEST_LONGEST_RUN, 10000, 1, param_desc="m=10000, \"1\"游程",
           label="块内最大“1”游程检测 (m=10000)"),
        _t("longest_run_10000_0", TEST_LONGEST_RUN, 10000, 0, param_desc="m=10000, \"0\"游程",
           label="块内最大“0”游程检测 (m=10000)"),
        _t("bin_deriv_3", TEST_BINARY_DERIV, 3, param_desc="k=3"),
        _t("bin_deriv_7", TEST_BINARY_DERIV, 7, param_desc="k=7"),
        _t("autocorr_1", TEST_AUTOCORRELATION, 1, param_desc="d=1"),
        _t("autocorr_2", TEST_AUTOCORRELATION, 2, param_desc="d=2"),
        _t("autocorr_8", TEST_AUTOCORRELATION, 8, param_desc="d=8"),
        _t("autocorr_16", TEST_AUTOCORRELATION, 16, param_desc="d=16"),
        _t("matrix_rank", TEST_MATRIX_RANK, param_desc="32×32"),
        _t("cusum_fwd", TEST_CUSUM, 0, param_desc="前向", label="累加和检测（前向）"),
        _t("cusum_bwd", TEST_CUSUM, 1, param_desc="后向", label="累加和检测（后向）"),
        _t("apen_2", TEST_APPROX_ENTROPY, 2, param_desc="m=2"),
        _t("apen_5", TEST_APPROX_ENTROPY, 5, param_desc="m=5"),
        _t("lin_comp_500", TEST_LINEAR_COMPLEXITY, 500, param_desc="m=500"),
        _t("lin_comp_1000", TEST_LINEAR_COMPLEXITY, 1000, param_desc="m=1000"),
        _t("maurer_7_1280", TEST_MAURER, 7, 1280, param_desc="L=7, Q=1280"),
        _t("dft", TEST_DFT),
    ),
)

# Appendix A.3 — Table A.3 (100,000,000 bits, 15 methods, 30 independent items)
PRESET_100M = Preset(
    id="100m",
    name="100,000,000 比特样本（表 A.3）",
    table_ref="表 A.3",
    sample_bits=100_000_000,
    tasks=(
        _t("monobit", TEST_MONOBIT),
        _t("block_freq_100000", TEST_BLOCK_FREQ, 100000, param_desc="m=100000"),
        _t("poker_4", TEST_POKER, 4, param_desc="m=4"),
        _t("poker_8", TEST_POKER, 8, param_desc="m=8"),
        _t("serial_3", TEST_SERIAL, 3),
        _t("serial_5", TEST_SERIAL, 5),
        _t("serial_7", TEST_SERIAL, 7),
        _t("runs", TEST_RUNS),
        _t("runs_dist", TEST_RUNS_DIST),
        _t("longest_run_10000_1", TEST_LONGEST_RUN, 10000, 1, param_desc="m=10000, \"1\"游程",
           label="块内最大“1”游程检测 (m=10000)"),
        _t("longest_run_10000_0", TEST_LONGEST_RUN, 10000, 0, param_desc="m=10000, \"0\"游程",
           label="块内最大“0”游程检测 (m=10000)"),
        _t("bin_deriv_3", TEST_BINARY_DERIV, 3, param_desc="k=3"),
        _t("bin_deriv_7", TEST_BINARY_DERIV, 7, param_desc="k=7"),
        _t("bin_deriv_15", TEST_BINARY_DERIV, 15, param_desc="k=15"),
        _t("autocorr_1", TEST_AUTOCORRELATION, 1, param_desc="d=1"),
        _t("autocorr_2", TEST_AUTOCORRELATION, 2, param_desc="d=2"),
        _t("autocorr_8", TEST_AUTOCORRELATION, 8, param_desc="d=8"),
        _t("autocorr_16", TEST_AUTOCORRELATION, 16, param_desc="d=16"),
        _t("autocorr_32", TEST_AUTOCORRELATION, 32, param_desc="d=32"),
        _t("matrix_rank", TEST_MATRIX_RANK, param_desc="32×32"),
        _t("cusum_fwd", TEST_CUSUM, 0, param_desc="前向", label="累加和检测（前向）"),
        _t("cusum_bwd", TEST_CUSUM, 1, param_desc="后向", label="累加和检测（后向）"),
        _t("apen_5", TEST_APPROX_ENTROPY, 5, param_desc="m=5"),
        _t("apen_7", TEST_APPROX_ENTROPY, 7, param_desc="m=7"),
        _t("lin_comp_5000", TEST_LINEAR_COMPLEXITY, 5000, param_desc="m=5000"),
        _t("maurer_7_1280", TEST_MAURER, 7, 1280, param_desc="L=7, Q=1280"),
        _t("dft", TEST_DFT),
    ),
)

# GM/T 0005-2012 — Section 4.3 & 4.4 (1,000,000 bits, 15 methods, 22 items, P_value only)
# Note: Normative Section 4.4.13 specifies m=2,5 for Approximate Entropy (informative Table B.1 only lists m=5).
PRESET_2012_1M = Preset(
    id="2012-1m",
    name="1,000,000 比特样本（2012 版第 4.4 节）",
    table_ref="2012 第 4.4 节 / 表 B.1",
    sample_bits=1_000_000,
    standard="2012",
    standard_label="GM/T 0005—2012",
    has_uniformity=False,
    tasks=(
        _t("monobit", TEST_MONOBIT, section="4.4.2"),
        _t("block_freq_100", TEST_BLOCK_FREQ, 100, param_desc="m=100", section="4.4.3"),
        _t("poker_4", TEST_POKER, 4, param_desc="m=4", section="4.4.4"),
        _t("poker_8", TEST_POKER, 8, param_desc="m=8", section="4.4.4"),
        _t("serial_2", TEST_SERIAL, 2, combine_serial=True, section="4.4.5"),
        _t("serial_5", TEST_SERIAL, 5, combine_serial=True, section="4.4.5"),
        _t("runs", TEST_RUNS, section="4.4.6"),
        _t("runs_dist_2012", TEST_RUNS_DIST_2012, section="4.4.7"),
        _t("longest_run_2012_10000_1", TEST_LONGEST_RUN_2012, 10000, 1,
           param_desc="m=10000, \"1\"游程",
           label="块内最大“1”游程检测 (m=10000)", section="4.4.8"),
        _t("bin_deriv_3", TEST_BINARY_DERIV, 3, param_desc="k=3", section="4.4.9"),
        _t("bin_deriv_7", TEST_BINARY_DERIV, 7, param_desc="k=7", section="4.4.9"),
        _t("autocorr_1", TEST_AUTOCORRELATION, 1, param_desc="d=1", section="4.4.10"),
        _t("autocorr_2", TEST_AUTOCORRELATION, 2, param_desc="d=2", section="4.4.10"),
        _t("autocorr_8", TEST_AUTOCORRELATION, 8, param_desc="d=8", section="4.4.10"),
        _t("autocorr_16", TEST_AUTOCORRELATION, 16, param_desc="d=16", section="4.4.10"),
        _t("matrix_rank", TEST_MATRIX_RANK, param_desc="32×32", section="4.4.11"),
        _t("cusum_fwd", TEST_CUSUM, 0, param_desc="前向", label="累加和检测（前向）", section="4.4.12"),
        _t("apen_2", TEST_APPROX_ENTROPY, 2, param_desc="m=2", section="4.4.13"),
        _t("apen_5", TEST_APPROX_ENTROPY, 5, param_desc="m=5", section="4.4.13"),
        _t("lin_comp_500", TEST_LINEAR_COMPLEXITY, 500, param_desc="m=500", section="4.4.14"),
        _t("maurer_7_1280", TEST_MAURER, 7, 1280, param_desc="L=7, Q=1280", section="4.4.15"),
        _t("dft_2012", TEST_DFT_2012, section="4.4.16"),
    ),
)

PRESETS: Dict[str, Preset] = {
    "20k": PRESET_20K,
    "1m": PRESET_1M,
    "100m": PRESET_100M,
    "2012-1m": PRESET_2012_1M,
}


def get_preset(preset_id: Optional[str], standard: Optional[str] = None) -> Preset:
    if standard == "2012" and (not preset_id or preset_id.lower() in ("1m", "1000000", "2012", "2012-1m")):
        return PRESET_2012_1M
    key = (preset_id or ("2012-1m" if standard == "2012" else "20k")).lower()
    if key in ("20000", "20k"):
        return PRESET_20K
    if key in ("1000000", "1m"):
        return PRESET_1M
    if key in ("100000000", "100m"):
        return PRESET_100M
    if key in ("2012", "2012-1m", "2012_1m"):
        return PRESET_2012_1M
    raise ValueError(f"未知的预设规格: {preset_id!r}，可选: 20k, 1m, 100m, 2012-1m")


def filter_tasks(tasks: Tuple[TaskSpec, ...], only_keys: Optional[List[str]]) -> List[TaskSpec]:
    if not only_keys:
        return list(tasks)
    want = set(only_keys)
    return [t for t in tasks if t.key in want or any(ik in want for ik in t.item_keys)]


def min_pass_count(sample_count: int, alpha: float = DEFAULT_ALPHA) -> Tuple[int, float]:
    """第 6.2 节样本通过率最低通过个数及精确阈值。"""
    if sample_count <= 0:
        return 0, 0.0
    exact = sample_count * (1.0 - alpha - 3.0 * math.sqrt(alpha * (1.0 - alpha) / sample_count))
    return max(0, math.ceil(exact - 1e-12)), max(0.0, exact)
