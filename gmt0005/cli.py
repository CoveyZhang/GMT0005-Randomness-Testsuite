"""GM/T 0005-2021 命令行工具入口。"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import List, Optional

from . import __standard__, __version__
from .report import export_details_csv, write_report
from .runner import TestReport, run_file_test, run_quick_sample
from .spec import DEFAULT_ALPHA, DEFAULT_ALPHA_T, PRESETS, get_preset


def _print_report(report: TestReport) -> None:
    print()
    print(f"=== {report.standard} 随机性检测报告 ===")
    print(f"数据源    : {report.source} ({report.source_format}, {report.bit_order.upper()})")
    print(f"检测规格  : {report.preset_name}")
    print(f"样本规模  : {report.sample_count:,} × {report.sample_bits:,} bit")
    alpha_info = f"α={report.alpha}, α_T={report.alpha_t}" if report.has_uniformity else f"α={report.alpha} (2012 版无均匀性判定)"
    print(
        f"判定阈值  : {alpha_info}, "
        f"最低通过数 ≥ {report.min_pass}/{report.sample_count} (精确 {report.min_pass_exact:.2f})"
    )
    print(f"耗时      : {report.elapsed_sec:.3f} s ({report.workers} 线程)")
    if report.warnings:
        print("提示:")
        for w in report.warnings:
            print(f"  ! {w}")
    print()
    header = f"{'#':>2}  {'条款':<4}  {'检测项目':<30}  {'通过数':>11}  {'通过率':>7}  {'P_T':>9}  {'判定'}"
    print(header)
    print("-" * len(header) + "-" * 18)
    for i, it in enumerate(report.items, 1):
        pt_s = "   —    " if (not report.has_uniformity or report.sample_count == 1) else f"{it.uniformity_pt:9.6f}"
        verdict = "PASS" if it.passed else "FAIL"
        print(
            f"{i:>2}  {it.section:<4}  {it.label:<30}  "
            f"{it.pass_count:>5}/{it.valid_count:<5}  {it.pass_rate*100:6.2f}%  {pt_s}  {verdict}"
        )
    print()
    verdict_str = "通过 (PASS)" if report.passed else "未通过 (FAIL)"
    print(f"综合判定: {verdict_str}  （通过检测项 {report.passed_items}/{report.total_items}）")


def _cmd_test(args: argparse.Namespace) -> int:
    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    keep_details = bool(args.details_csv or args.include_details)
    last_print = [0.0]

    def on_progress(done: int, total: int, elapsed: float) -> None:
        now = time.perf_counter()
        if done < total and now - last_print[0] < 0.15:
            return
        last_print[0] = now
        pct = (done / total * 100.0) if total > 0 else 100.0
        rate = (done / elapsed) if elapsed > 0 else 0.0
        eta = ((total - done) / rate) if rate > 0 else 0.0
        sys.stderr.write(f"\r进度: {done}/{total} ({pct:5.1f}%) | 已用 {elapsed:5.1f}s | 预计剩余 {eta:5.1f}s")
        sys.stderr.flush()

    try:
        report = run_file_test(
            args.path,
            preset_id=args.preset,
            standard=args.standard,
            sample_count=args.samples,
            fmt=args.format,
            bit_order=args.bit_order,
            alpha=args.alpha,
            alpha_t=args.alpha_t,
            only_tasks=only,
            workers=args.workers,
            keep_details=keep_details,
            on_progress=None if args.quiet else on_progress,
        )
    except Exception as e:
        sys.stderr.write(f"\n错误: {e}\n")
        return 2

    if not args.quiet:
        sys.stderr.write("\n")

    _print_report(report)

    for out_p in args.out or []:
        saved = write_report(report, out_p, include_details=args.include_details)
        print(f"已保存报告: {saved}")

    if args.details_csv and report.sample_details is not None:
        dp = Path(args.details_csv)
        dp.parent.mkdir(parents=True, exist_ok=True)
        dp.write_text(export_details_csv(report), encoding="utf-8-sig")
        print(f"已保存逐样本明细: {dp}")

    return 0 if report.passed else 1


def _cmd_quick(args: argparse.Namespace) -> int:
    res = run_quick_sample(
        args.sequence,
        input_mode="hex" if args.hex else "bits",
        alpha=args.alpha,
        standard=args.standard,
    )
    print(f"标准: {res['standard_label']} | 长度: {res['n_bits']} bit (0: {res['zeros']}, 1: {res['ones']}) | 耗时: {res['elapsed_ms']} ms")
    print(f"{'条款':<6}  {'检测项目':<30}  {'统计量 V':>12}  {'P_value':>10}  {'Q_value':>10}  {'判定'}")
    print("-" * 90)
    for it in res["items"]:
        q_s = "    —     " if it["q_value"] is None else f"{it['q_value']:10.6f}"
        print(
            f"{it['section']:<6}  {it['label']:<30}  {it['stat']:12.6f}  "
            f"{it['p_value']:10.6f}  {q_s}  {'PASS' if it['passed'] else 'FAIL'}"
        )
    print(f"\n判定: {'PASS' if res['passed'] else 'FAIL'} ({res['passed_items']}/{res['total_items']})")
    return 0 if res["passed"] else 1


def _cmd_generate(args: argparse.Namespace) -> int:
    preset = get_preset(args.preset)
    n_samples = args.samples
    total_bits = preset.sample_bits * n_samples
    total_bytes = total_bits // 8
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    if args.format == "binary":
        with out.open("wb") as f:
            rem = total_bytes
            while rem > 0:
                chunk = min(rem, 4 * 1024 * 1024)
                if args.biased:
                    raw = bytearray(os.urandom(chunk))
                    for i in range(0, len(raw), 4):
                        raw[i] |= 0x01
                    f.write(raw)
                else:
                    f.write(os.urandom(chunk))
                rem -= chunk
    else:
        with out.open("wb") as f:
            rem = total_bytes
            while rem > 0:
                chunk = min(rem, 512 * 1024)
                raw = os.urandom(chunk)
                if args.biased:
                    b = bytearray(raw)
                    for i in range(0, len(b), 4):
                        b[i] |= 0x01
                    raw = bytes(b)
                bits_str = "".join(f"{byte:08b}" for byte in raw)
                f.write(bits_str.encode("ascii"))
                rem -= chunk

    dt = time.perf_counter() - t0
    print(f"已生成测试样本: {out} ({n_samples} × {preset.sample_bits:,} bit, {args.format}, {out.stat().st_size:,} 字节, {dt:.2f}s)")
    return 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    for pid, p in PRESETS.items():
        print(f"[{pid}] {p.name} — {len({t.test_id for t in p.tasks})} 种方法, {p.item_count} 个独立检测项")
        for t in p.tasks:
            print(f"  {t.section:<4} {t.key:<22} {t.method_name} ({t.param_desc})")
        print()
    return 0


def _cmd_verify(_args: argparse.Namespace) -> int:
    import unittest

    root = Path(__file__).resolve().parent.parent
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


def _cmd_web(args: argparse.Namespace) -> int:
    from .web.server import run_server

    run_server(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gmt0005",
        description=f"{__standard__} 随机性检测规范软件 v{__version__}",
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    # test
    p_test = sub.add_parser("test", help="对文件或目录中的样本集执行随机性检测")
    p_test.add_argument("path", help="待检测的二进制/ASCII 文件路径，或包含多个样本文件的目录")
    p_test.add_argument("--standard", default="2021", choices=["2021", "2012"],
                        help="标准版本：2021（默认）或 2012")
    p_test.add_argument("-p", "--preset", default=None, choices=["20k", "1m", "100m", "2012-1m", "2012"],
                        help="样本长度预设（2021 默认 20k；2012 默认 2012-1m）")
    p_test.add_argument("-s", "--samples", type=int, default=None,
                        help="检测样本数量（默认检测全部可用完整样本）")
    p_test.add_argument("-f", "--format", default="auto", choices=["auto", "binary", "ascii"],
                        help="输入格式（默认: auto）")
    p_test.add_argument("--bit-order", default="msb", choices=["msb", "lsb"],
                        help="二进制字节内比特序（默认: msb）")
    p_test.add_argument("--alpha", type=float, default=DEFAULT_ALPHA,
                        help=f"样本通过率显著性水平 α（默认: {DEFAULT_ALPHA}）")
    p_test.add_argument("--alpha-t", type=float, default=DEFAULT_ALPHA_T,
                        help=f"分布均匀性显著性水平 α_T（默认: {DEFAULT_ALPHA_T}）")
    p_test.add_argument("-w", "--workers", type=int, default=None,
                        help="并发线程数（默认: CPU 核心数）")
    p_test.add_argument("--only", default=None,
                        help="仅运行指定任务 key（逗号分隔，可用 presets 命令查看）")
    p_test.add_argument("-o", "--out", action="append",
                        help="导出报告路径（.html / .json / .csv，可多次指定）")
    p_test.add_argument("--details-csv", default=None,
                        help="导出逐样本 P/Q 明细 CSV 路径")
    p_test.add_argument("--include-details", action="store_true",
                        help="在 JSON 报告中包含逐样本明细")
    p_test.add_argument("-q", "--quiet", action="store_true", help="不显示进度条")
    p_test.set_defaults(func=_cmd_test)

    # quick
    p_q = sub.add_parser("quick", help="对 0/1 比特串或十六进制串执行单样本快速检测")
    p_q.add_argument("sequence", help="0/1 比特串或十六进制字符串")
    p_q.add_argument("--standard", default="2021", choices=["2021", "2012"], help="标准版本（默认: 2021）")
    p_q.add_argument("--hex", action="store_true", help="按十六进制解析输入")
    p_q.add_argument("--alpha", type=float, default=DEFAULT_ALPHA, help="显著性水平 α")
    p_q.set_defaults(func=_cmd_quick)

    # generate
    p_gen = sub.add_parser("generate", help="使用系统 CSPRNG (os.urandom) 生成测试样本")
    p_gen.add_argument("out", help="输出文件路径")
    p_gen.add_argument("-p", "--preset", default="20k", choices=["20k", "1m", "100m", "2012-1m"])
    p_gen.add_argument("-s", "--samples", type=int, default=100, help="样本数量（默认: 100）")
    p_gen.add_argument("-f", "--format", default="binary", choices=["binary", "ascii"])
    p_gen.add_argument("--biased", action="store_true", help="注入明显偏差（用于验证未通过场景）")
    p_gen.set_defaults(func=_cmd_generate)

    # presets
    p_pr = sub.add_parser("presets", help="列出附录 A 全部预设规格与检测项")
    p_pr.set_defaults(func=_cmd_presets)

    # verify
    p_v = sub.add_parser("verify", help="运行附录 C 全部 16 例标准向量校验")
    p_v.set_defaults(func=_cmd_verify)

    # web
    p_w = sub.add_parser("web", help="启动本地 Web 可视化检测界面")
    p_w.add_argument("--host", default="127.0.0.1", help="监听地址（默认: 127.0.0.1）")
    p_w.add_argument("--port", type=int, default=8765, help="监听端口（默认: 8765）")
    p_w.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    p_w.set_defaults(func=_cmd_web)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
