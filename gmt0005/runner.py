"""多线程样本集检测调度器与第 6 章统计判定。"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from .engine import GMT_OK, Engine, ItemResult, get_engine
from .spec import (
    DEFAULT_ALPHA,
    DEFAULT_ALPHA_T,
    DEFAULT_BINS,
    STANDARD_SAMPLE_COUNT,
    Preset,
    TaskSpec,
    filter_tasks,
    get_preset,
    min_pass_count,
)

ProgressCallback = Callable[[int, int, float], None]


@dataclass
class ItemSummary:
    key: str
    section: str
    method: str
    label: str
    param: str
    sample_count: int
    valid_count: int
    error_count: int
    pass_count: int
    min_pass: int
    min_pass_exact: float
    pass_rate: float
    pass_rate_ok: bool
    q_bins: List[int]
    uniformity_v: float
    uniformity_pt: float
    uniformity_ok: bool
    passed: bool
    # Single-sample or summary stats
    first_stat: Optional[float] = None
    first_p: Optional[float] = None
    first_q: Optional[float] = None
    min_p: Optional[float] = None
    max_p: Optional[float] = None
    mean_p: Optional[float] = None
    mean_q: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "section": self.section,
            "method": self.method,
            "label": self.label,
            "param": self.param,
            "sample_count": self.sample_count,
            "valid_count": self.valid_count,
            "error_count": self.error_count,
            "pass_count": self.pass_count,
            "min_pass": self.min_pass,
            "min_pass_exact": round(self.min_pass_exact, 4),
            "pass_rate": self.pass_rate,
            "pass_rate_ok": self.pass_rate_ok,
            "q_bins": self.q_bins,
            "uniformity_v": self.uniformity_v,
            "uniformity_pt": self.uniformity_pt,
            "uniformity_ok": self.uniformity_ok,
            "passed": self.passed,
            "first_stat": self.first_stat,
            "first_p": self.first_p,
            "first_q": self.first_q,
            "min_p": self.min_p,
            "max_p": self.max_p,
            "mean_p": self.mean_p,
            "mean_q": self.mean_q,
        }


@dataclass
class TestReport:
    standard: str
    created_at: str
    source: str
    source_format: str
    bit_order: str
    preset_id: str
    preset_name: str
    sample_bits: int
    sample_count: int
    alpha: float
    alpha_t: float
    uniformity_bins: int
    min_pass: int
    min_pass_exact: float
    elapsed_sec: float
    workers: int
    passed: bool
    passed_items: int
    total_items: int
    standard_version: str = "2021"
    has_uniformity: bool = True
    warnings: List[str] = field(default_factory=list)
    items: List[ItemSummary] = field(default_factory=list)
    # Optional per-sample rows for small runs or detailed export
    sample_details: Optional[List[Dict[str, object]]] = None

    def to_dict(self, include_details: bool = False) -> dict:
        d = {
            "standard": self.standard,
            "standard_version": self.standard_version,
            "has_uniformity": self.has_uniformity,
            "created_at": self.created_at,
            "source": self.source,
            "source_format": self.source_format,
            "bit_order": self.bit_order,
            "preset_id": self.preset_id,
            "preset_name": self.preset_name,
            "sample_bits": self.sample_bits,
            "sample_count": self.sample_count,
            "alpha": self.alpha,
            "alpha_t": self.alpha_t,
            "uniformity_bins": self.uniformity_bins,
            "min_pass": self.min_pass,
            "min_pass_exact": round(self.min_pass_exact, 4),
            "elapsed_sec": round(self.elapsed_sec, 4),
            "workers": self.workers,
            "passed": self.passed,
            "passed_items": self.passed_items,
            "total_items": self.total_items,
            "warnings": self.warnings,
            "items": [it.to_dict() for it in self.items],
        }
        if include_details and self.sample_details is not None:
            d["sample_details"] = self.sample_details
        return d


def detect_file_format(path: Path) -> str:
    """启发式判断文件是 ASCII '0'/'1' 文本还是原始二进制。"""
    with path.open("rb") as f:
        head = f.read(4096)
    if not head:
        return "binary"
    allowed = set(b"01 \t\r\n")
    return "ascii" if all(b in allowed for b in head) else "binary"


def _iter_ascii_samples_from_file(
    path: Path, sample_bits: int, engine: Engine
) -> Iterator[bytes]:
    """流式读取 ASCII '0'/'1' 文件并按 sample_bits 切分打包。"""
    buf = bytearray()
    chunk_size = 1024 * 1024
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            # Strip whitespace quickly
            cleaned = chunk.translate(None, b" \t\r\n")
            if cleaned:
                buf.extend(cleaned)
                while len(buf) >= sample_bits:
                    piece = bytes(buf[:sample_bits])
                    del buf[:sample_bits]
                    packed, nb = engine.pack_ascii_bits(piece)
                    assert nb == sample_bits
                    yield packed


def _iter_binary_samples_from_file(path: Path, sample_bits: int) -> Iterator[bytes]:
    """流式读取二进制文件并按 sample_bits 切分（要求 sample_bits 为 8 的倍数，否则按位偏移）。"""
    if sample_bits % 8 == 0:
        sample_bytes = sample_bits // 8
        with path.open("rb") as f:
            while True:
                data = f.read(sample_bytes)
                if len(data) < sample_bytes:
                    break
                yield data
    else:
        # Rare non-byte-aligned sample length: convert via big int sliding window
        raw = path.read_bytes()
        total_bits = len(raw) * 8
        val = int.from_bytes(raw, "big")
        need_bytes = (sample_bits + 7) // 8
        pad = need_bytes * 8 - sample_bits
        mask = (1 << sample_bits) - 1
        offset = 0
        while offset + sample_bits <= total_bits:
            shift = total_bits - offset - sample_bits
            bits_val = ((val >> shift) & mask) << pad
            yield bits_val.to_bytes(need_bytes, "big")
            offset += sample_bits


def _collect_input_files(source: Path) -> List[Path]:
    if source.is_file():
        return [source]
    if source.is_dir():
        files = sorted(p for p in source.iterdir() if p.is_file() and not p.name.startswith("."))
        if not files:
            raise ValueError(f"目录中没有可检测的文件: {source}")
        return files
    raise FileNotFoundError(f"路径不存在: {source}")


def count_available_samples(source: Path, sample_bits: int, fmt: str) -> Tuple[int, str]:
    """估算可用完整样本数（二进制精确；ASCII 按估算/扫描）。返回 (count, resolved_fmt)。"""
    files = _collect_input_files(source)
    resolved_fmt = detect_file_format(files[0]) if fmt == "auto" else fmt
    if resolved_fmt == "binary":
        total = 0
        for p in files:
            total += (p.stat().st_size * 8) // sample_bits
        return total, "binary"
    # ASCII: count exact '0'/'1' bytes
    total = 0
    for p in files:
        cnt = 0
        with p.open("rb") as f:
            while True:
                ch = f.read(1024 * 1024)
                if not ch:
                    break
                cnt += ch.count(b"0") + ch.count(b"1")
        total += cnt // sample_bits
    return total, "ascii"


def _iter_samples(
    files: Sequence[Path],
    sample_bits: int,
    fmt: str,
    max_samples: Optional[int],
    engine: Engine,
) -> Iterator[Tuple[int, str, bytes]]:
    idx = 0
    for path in files:
        it = (
            _iter_binary_samples_from_file(path, sample_bits)
            if fmt == "binary"
            else _iter_ascii_samples_from_file(path, sample_bits, engine)
        )
        for sample_bytes in it:
            yield idx, path.name, sample_bytes
            idx += 1
            if max_samples is not None and idx >= max_samples:
                return


class _ItemAccumulator:
    __slots__ = (
        "key", "section", "method", "label", "param",
        "valid", "errors", "passed", "bins",
        "first_stat", "first_p", "first_q",
        "min_p", "max_p", "sum_p", "sum_q",
    )

    def __init__(self, key: str, section: str, method: str, label: str, param: str, k_bins: int):
        self.key = key
        self.section = section
        self.method = method
        self.label = label
        self.param = param
        self.valid = 0
        self.errors = 0
        self.passed = 0
        self.bins = [0] * k_bins
        self.first_stat: Optional[float] = None
        self.first_p: Optional[float] = None
        self.first_q: Optional[float] = None
        self.min_p: Optional[float] = None
        self.max_p: Optional[float] = None
        self.sum_p = 0.0
        self.sum_q = 0.0

    def add(self, sample_idx: int, res: ItemResult, alpha: float) -> None:
        if res.status != GMT_OK:
            self.errors += 1
            return
        self.valid += 1
        p = res.p_value
        q = res.q_value
        if p >= alpha:
            self.passed += 1
        k = len(self.bins)
        bi = int(q * k)
        if bi < 0:
            bi = 0
        elif bi >= k:
            bi = k - 1
        self.bins[bi] += 1
        if sample_idx == 0:
            self.first_stat = res.stat
            self.first_p = p
            self.first_q = q
        if self.min_p is None or p < self.min_p:
            self.min_p = p
        if self.max_p is None or p > self.max_p:
            self.max_p = p
        self.sum_p += p
        self.sum_q += q


def _build_accumulators(tasks: Sequence[TaskSpec], k_bins: int) -> List[_ItemAccumulator]:
    accs: List[_ItemAccumulator] = []
    for t in tasks:
        for ik, lbl in zip(t.item_keys, t.item_labels):
            accs.append(_ItemAccumulator(ik, t.section, t.method_name, lbl, t.param_desc, k_bins))
    return accs


def _finalize_report(
    *,
    accs: Sequence[_ItemAccumulator],
    engine: Engine,
    source_desc: str,
    source_format: str,
    bit_order: str,
    preset_id: str,
    preset_name: str,
    sample_bits: int,
    sample_count: int,
    alpha: float,
    alpha_t: float,
    k_bins: int,
    elapsed_sec: float,
    workers: int,
    warnings: List[str],
    sample_details: Optional[List[Dict[str, object]]],
    standard_version: str = "2021",
    standard_label: str = "GM/T 0005—2021",
    has_uniformity: bool = True,
) -> TestReport:
    req_pass, req_exact = min_pass_count(sample_count, alpha)
    items: List[ItemSummary] = []
    all_passed = True
    passed_items = 0

    for acc in accs:
        s = acc.valid
        pr_min, pr_exact = min_pass_count(s, alpha) if s != sample_count else (req_pass, req_exact)
        pass_rate = (acc.passed / s) if s > 0 else 0.0
        pass_rate_ok = (s > 0) and (acc.errors == 0) and (acc.passed >= pr_exact - 1e-12)
        if has_uniformity and s >= 1:
            pt, uv = engine.uniformity_pt(acc.bins)
        else:
            pt, uv = 0.0, 0.0
        # GM/T 0005-2012 has no Q_value uniformity test; single-sample (s==1) also skips uniformity.
        uniformity_ok = (not has_uniformity) or sample_count == 1 or (s > 0 and pt >= alpha_t)
        item_ok = pass_rate_ok and uniformity_ok
        if item_ok:
            passed_items += 1
        else:
            all_passed = False

        items.append(
            ItemSummary(
                key=acc.key,
                section=acc.section,
                method=acc.method,
                label=acc.label,
                param=acc.param,
                sample_count=sample_count,
                valid_count=s,
                error_count=acc.errors,
                pass_count=acc.passed,
                min_pass=pr_min,
                min_pass_exact=pr_exact,
                pass_rate=pass_rate,
                pass_rate_ok=pass_rate_ok,
                q_bins=list(acc.bins),
                uniformity_v=uv,
                uniformity_pt=pt,
                uniformity_ok=uniformity_ok,
                passed=item_ok,
                first_stat=acc.first_stat,
                first_p=acc.first_p,
                first_q=acc.first_q,
                min_p=acc.min_p,
                max_p=acc.max_p,
                mean_p=(acc.sum_p / s) if s > 0 else None,
                mean_q=(acc.sum_q / s) if s > 0 else None,
            )
        )

    return TestReport(
        standard=standard_label,
        standard_version=standard_version,
        has_uniformity=has_uniformity,
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        source=source_desc,
        source_format=source_format,
        bit_order=bit_order,
        preset_id=preset_id,
        preset_name=preset_name,
        sample_bits=sample_bits,
        sample_count=sample_count,
        alpha=alpha,
        alpha_t=alpha_t,
        uniformity_bins=k_bins,
        min_pass=req_pass,
        min_pass_exact=req_exact,
        elapsed_sec=elapsed_sec,
        workers=workers,
        passed=all_passed and sample_count > 0,
        passed_items=passed_items,
        total_items=len(items),
        warnings=warnings,
        items=items,
        sample_details=sample_details,
    )


def run_file_test(
    source_path: str | Path,
    *,
    preset_id: Optional[str] = "20k",
    standard: Optional[str] = None,
    sample_count: Optional[int] = None,
    fmt: str = "auto",
    bit_order: str = "msb",
    alpha: float = DEFAULT_ALPHA,
    alpha_t: float = DEFAULT_ALPHA_T,
    only_tasks: Optional[List[str]] = None,
    workers: Optional[int] = None,
    keep_details: bool = False,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[ProgressCallback] = None,
    engine: Optional[Engine] = None,
) -> TestReport:
    """对文件或目录中的样本集执行 GM/T 0005 多线程随机性检测。"""
    eng = engine or get_engine()
    preset: Preset = get_preset(preset_id, standard=standard)
    tasks = filter_tasks(preset.tasks, only_tasks)
    if not tasks:
        raise ValueError("未选择任何检测项目。")
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha 必须在 (0, 1) 内，当前为 {alpha}")
    if not (0.0 < alpha_t < 1.0):
        raise ValueError(f"alpha_T 必须在 (0, 1) 内，当前为 {alpha_t}")
    if bit_order not in ("msb", "lsb"):
        raise ValueError(f"bit_order 必须为 'msb' 或 'lsb'，当前为 {bit_order!r}")
    if fmt not in ("auto", "binary", "ascii"):
        raise ValueError(f"fmt 必须为 'auto'、'binary' 或 'ascii'，当前为 {fmt!r}")

    path = Path(source_path)
    files = _collect_input_files(path)
    avail, resolved_fmt = count_available_samples(path, preset.sample_bits, fmt)
    if avail == 0:
        raise ValueError(
            f"输入数据不足 1 个完整样本（当前规格要求单样本 {preset.sample_bits:,} 比特 / "
            f"{preset.sample_bits // 8:,} 字节）。"
        )

    target = avail if sample_count is None else min(sample_count, avail)
    warnings: List[str] = []
    if sample_count is not None and sample_count > avail:
        warnings.append(
            f"请求检测 {sample_count} 个样本，但输入仅包含 {avail} 个完整样本，已按 {avail} 个执行。"
        )
    if target != STANDARD_SAMPLE_COUNT:
        if target == 1:
            if preset.has_uniformity:
                warnings.append(
                    f"当前为单样本检测（s=1），仅依据第 5 章 P_value ≥ {alpha} 判定；"
                    f"GM/T 0005—2021 第 6 章规范要求样本集数量 s={STANDARD_SAMPLE_COUNT} 并同时判定分布均匀性。"
                )
            else:
                warnings.append(
                    f"当前为单样本检测（s=1），依据 GM/T 0005—2012 第 4 章 P_value ≥ {alpha} 判定；"
                    f"第 5 章建议样本数量 s={STANDARD_SAMPLE_COUNT}。"
                )
        else:
            clause = "第 6.1 节要求" if preset.has_uniformity else "第 5.1 节建议"
            warnings.append(
                f"当前样本数量 s={target}（{preset.standard_label} {clause} s={STANDARD_SAMPLE_COUNT}）。"
            )
    if only_tasks:
        warnings.append(
            f"仅执行了选定的 {sum(len(t.item_keys) for t in tasks)}/{preset.item_count} 个检测项，"
            f"完整合规判定需执行全部 {preset.item_count} 项。"
        )

    cpu_cnt = os.cpu_count() or 1
    n_workers = max(1, min(workers or cpu_cnt, target))
    # Cap in-flight samples for 100Mbit to prevent excessive RAM usage during DFT
    if preset.sample_bits >= 100_000_000 and workers is None:
        n_workers = min(n_workers, 2)

    accs = _build_accumulators(tasks, DEFAULT_BINS)
    details: Optional[List[Dict[str, object]]] = [] if keep_details else None
    lsb = bit_order == "lsb"

    def _run_one(sample_idx: int, fname: str, payload: bytes) -> Tuple[int, str, List[ItemResult]]:
        res = eng.run_tasks(payload, preset.sample_bits, tasks, lsb_first=lsb)
        return sample_idx, fname, res

    t0 = time.perf_counter()
    done = 0
    if on_progress:
        on_progress(0, target, 0.0)

    sample_iter = _iter_samples(files, preset.sample_bits, resolved_fmt, target, eng)
    max_in_flight = n_workers * 2

    if n_workers == 1:
        for s_idx, fname, payload in sample_iter:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("检测任务已取消。")
            _, _, results = _run_one(s_idx, fname, payload)
            for acc, r in zip(accs, results):
                acc.add(s_idx, r, alpha)
            if details is not None:
                details.append(_detail_row(s_idx, fname, accs, results, alpha))
            done += 1
            if on_progress:
                on_progress(done, target, time.perf_counter() - t0)
    else:
        pending: set[Future] = set()
        exhausted = False
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            while not exhausted or pending:
                if cancel_event and cancel_event.is_set():
                    for fut in pending:
                        fut.cancel()
                    raise InterruptedError("检测任务已取消。")
                while not exhausted and len(pending) < max_in_flight:
                    try:
                        s_idx, fname, payload = next(sample_iter)
                        pending.add(pool.submit(_run_one, s_idx, fname, payload))
                    except StopIteration:
                        exhausted = True
                if not pending:
                    break
                completed, pending = wait(pending, return_when=FIRST_COMPLETED)
                for fut in completed:
                    s_idx, fname, results = fut.result()
                    for acc, r in zip(accs, results):
                        acc.add(s_idx, r, alpha)
                    if details is not None:
                        details.append(_detail_row(s_idx, fname, accs, results, alpha))
                    done += 1
                if on_progress:
                    on_progress(done, target, time.perf_counter() - t0)

    if details is not None:
        details.sort(key=lambda r: int(r["sample"]))  # type: ignore[arg-type]

    elapsed = time.perf_counter() - t0
    return _finalize_report(
        accs=accs,
        engine=eng,
        source_desc=str(path.name if path.is_file() else path),
        source_format=resolved_fmt,
        bit_order=bit_order,
        preset_id=preset.id,
        preset_name=preset.name,
        sample_bits=preset.sample_bits,
        sample_count=done,
        alpha=alpha,
        alpha_t=alpha_t,
        k_bins=DEFAULT_BINS,
        elapsed_sec=elapsed,
        workers=n_workers,
        warnings=warnings,
        sample_details=details,
        standard_version=preset.standard,
        standard_label=preset.standard_label,
        has_uniformity=preset.has_uniformity,
    )


def _detail_row(
    sample_idx: int,
    fname: str,
    accs: Sequence[_ItemAccumulator],
    results: Sequence[ItemResult],
    alpha: float,
) -> Dict[str, object]:
    row: Dict[str, object] = {"sample": sample_idx, "file": fname}
    for acc, r in zip(accs, results):
        row[acc.key] = {
            "stat": r.stat,
            "p": r.p_value,
            "q": r.q_value,
            "ok": r.status == GMT_OK and r.p_value >= alpha,
        }
    return row


def run_quick_sample(
    text: str,
    *,
    input_mode: str = "bits",
    alpha: float = DEFAULT_ALPHA,
    standard: str = "2021",
    engine: Optional[Engine] = None,
) -> dict:
    """对用户粘贴的 0/1 比特串或十六进制串执行单样本全适用项快速检测。"""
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
        _t,
    )

    is_2012 = standard == "2012"
    eng = engine or get_engine()
    if input_mode == "hex":
        cleaned = "".join(text.split())
        if cleaned.lower().startswith("0x"):
            cleaned = cleaned[2:]
        if not cleaned or len(cleaned) % 2 != 0:
            raise ValueError("十六进制字符串长度必须为非零偶数。")
        try:
            data = bytes.fromhex(cleaned)
        except ValueError as e:
            raise ValueError(f"非法的十六进制字符串: {e}") from e
        n_bits = len(data) * 8
    else:
        data, n_bits = eng.pack_ascii_bits(text.encode("ascii", errors="strict"))

    if n_bits < 2:
        raise ValueError("输入比特串长度至少为 2 比特。")

    # Choose sensible parameters based on n_bits & standard version
    if is_2012 and n_bits >= 1_000_000:
        tasks: List[TaskSpec] = list(get_preset("2012-1m").tasks)
    elif not is_2012 and n_bits >= 1_000_000:
        tasks = list(get_preset("1m").tasks)
    elif not is_2012 and n_bits >= 20_000:
        tasks = list(get_preset("20k").tasks)
        if n_bits >= 1024:
            tasks.append(_t("matrix_rank", TEST_MATRIX_RANK, param_desc="32×32"))
        if n_bits >= 50000:
            tasks.append(_t("lin_comp_500", TEST_LINEAR_COMPLEXITY, 500, param_desc="m=500"))
        if n_bits >= 387840:
            tasks.append(_t("maurer_6_640", TEST_MAURER, 6, 640, param_desc="L=6, Q=640"))
    else:
        tasks = [_t("monobit", TEST_MONOBIT, section="4.4.2" if is_2012 else None)]
        if n_bits >= 20:
            bm = 100 if n_bits >= 1000 else (10 if n_bits >= 100 else max(2, n_bits // 10))
            tasks.append(_t(f"block_freq_{bm}", TEST_BLOCK_FREQ, bm, param_desc=f"m={bm}",
                            section="4.4.3" if is_2012 else None))
        if n_bits >= 16:
            pm = 4 if n_bits >= 64 else 2
            tasks.append(_t(f"poker_{pm}", TEST_POKER, pm, param_desc=f"m={pm}",
                            section="4.4.4" if is_2012 else None))
        if n_bits >= 4:
            sm = 2 if is_2012 else (3 if n_bits >= 256 else 2)
            tasks.append(_t(f"serial_{sm}", TEST_SERIAL, sm, combine_serial=is_2012,
                            section="4.4.5" if is_2012 else None))
        tasks.append(_t("runs", TEST_RUNS, section="4.4.6" if is_2012 else None))
        if n_bits >= 64:
            tasks.append(_t("runs_dist_2012" if is_2012 else "runs_dist",
                            TEST_RUNS_DIST_2012 if is_2012 else TEST_RUNS_DIST))
        if n_bits >= 128:
            lm = 10000 if n_bits >= 750000 else (128 if n_bits >= 6272 else 8)
            lr_id = TEST_LONGEST_RUN_2012 if is_2012 else TEST_LONGEST_RUN
            tasks.append(_t(f"longest_{lm}_1", lr_id, lm, 1,
                            param_desc=f"m={lm}, \"1\"游程",
                            label=f"块内最大“1”游程检测 (m={lm})"))
            if not is_2012:
                tasks.append(_t(f"longest_{lm}_0", lr_id, lm, 0,
                                param_desc=f"m={lm}, \"0\"游程",
                                label=f"块内最大“0”游程检测 (m={lm})"))
        if n_bits > 3:
            tasks.append(_t("bin_deriv_3", TEST_BINARY_DERIV, 3, param_desc="k=3",
                            section="4.4.9" if is_2012 else None))
        if n_bits > 1:
            tasks.append(_t("autocorr_1", TEST_AUTOCORRELATION, 1, param_desc="d=1",
                            section="4.4.10" if is_2012 else None))
        if n_bits >= 1024:
            tasks.append(_t("matrix_rank", TEST_MATRIX_RANK, param_desc="32×32",
                            section="4.4.11" if is_2012 else None))
        tasks.append(_t("cusum_fwd", TEST_CUSUM, 0, param_desc="前向", label="累加和检测（前向）",
                        section="4.4.12" if is_2012 else None))
        if not is_2012:
            tasks.append(_t("cusum_bwd", TEST_CUSUM, 1, param_desc="后向", label="累加和检测（后向）"))
        if n_bits >= 4:
            tasks.append(_t("apen_2", TEST_APPROX_ENTROPY, 2, param_desc="m=2",
                            section="4.4.13" if is_2012 else None))
        if is_2012 and n_bits >= 500:
            tasks.append(_t("lin_comp_500", TEST_LINEAR_COMPLEXITY, 500, param_desc="m=500",
                            section="4.4.14"))
        if is_2012 and n_bits >= 387840:
            tasks.append(_t("maurer_6_640", TEST_MAURER, 6, 640, param_desc="L=6, Q=640",
                            section="4.4.15"))
        tasks.append(_t("dft_2012" if is_2012 else "dft",
                        TEST_DFT_2012 if is_2012 else TEST_DFT))

    t0 = time.perf_counter()
    results = eng.run_tasks(data, n_bits, tasks)
    elapsed = time.perf_counter() - t0

    rows = []
    idx = 0
    for t in tasks:
        for ik, lbl in zip(t.item_keys, t.item_labels):
            r = results[idx]
            idx += 1
            stat_val = abs(r.stat) if (is_2012 and t.test_id in (TEST_MONOBIT, TEST_BINARY_DERIV)) else r.stat
            row = {
                "key": ik,
                "section": t.section,
                "label": lbl,
                "param": t.param_desc,
                "status": r.status,
                "stat": stat_val,
                "p_value": r.p_value,
                "q_value": None if is_2012 else r.q_value,
                "passed": r.status == GMT_OK and r.p_value >= alpha,
            }
            if r.p_value1 is not None and r.p_value2 is not None:
                row["p_value1"] = r.p_value1
                row["p_value2"] = r.p_value2
            rows.append(row)

    ones = sum(bin(b).count("1") for b in data)
    return {
        "standard": "2012" if is_2012 else "2021",
        "standard_label": "GM/T 0005—2012" if is_2012 else "GM/T 0005—2021",
        "has_uniformity": not is_2012,
        "n_bits": n_bits,
        "ones": ones,
        "zeros": n_bits - ones,
        "alpha": alpha,
        "elapsed_ms": round(elapsed * 1000.0, 3),
        "passed": all(r["passed"] for r in rows if r["status"] == GMT_OK),
        "passed_items": sum(1 for r in rows if r["passed"]),
        "total_items": len(rows),
        "items": rows,
    }
