"""检测报告导出（JSON、CSV、独立可视化 HTML）。"""

from __future__ import annotations

import csv
import html
import io
import json
from pathlib import Path
from typing import Union

from .runner import ItemSummary, TestReport


def export_json(report: TestReport, include_details: bool = False) -> str:
    return json.dumps(report.to_dict(include_details=include_details), ensure_ascii=False, indent=2)


def export_csv(report: TestReport) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "条款", "检测项目", "参数", "有效样本数", "通过样本数", "最低通过数",
        "通过率", "通过率判定", "均匀性统计量V", "均匀性P_T", "均匀性判定",
        "最终判定", "Q分布[0,0.1)", "[0.1,0.2)", "[0.2,0.3)", "[0.3,0.4)",
        "[0.4,0.5)", "[0.5,0.6)", "[0.6,0.7)", "[0.7,0.8)", "[0.8,0.9)", "[0.9,1]",
    ])
    for it in report.items:
        writer.writerow([
            it.section,
            it.label,
            it.param,
            it.valid_count,
            it.pass_count,
            it.min_pass,
            f"{it.pass_rate:.6f}",
            "通过" if it.pass_rate_ok else "未通过",
            f"{it.uniformity_v:.6f}" if report.has_uniformity else "",
            f"{it.uniformity_pt:.6f}" if report.has_uniformity else "",
            ("通过" if it.uniformity_ok else "未通过") if report.has_uniformity else "不适用",
            "通过" if it.passed else "未通过",
            *(it.q_bins if report.has_uniformity else [""] * len(it.q_bins)),
        ])
    return buf.getvalue()


def export_details_csv(report: TestReport) -> str:
    if not report.sample_details:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf)
    header = ["sample", "file"]
    for it in report.items:
        header.extend([f"{it.key}_stat", f"{it.key}_P", f"{it.key}_Q", f"{it.key}_ok"])
    writer.writerow(header)
    for row in report.sample_details:
        line = [row["sample"], row["file"]]
        for it in report.items:
            cell = row[it.key]  # type: ignore[index]
            line.extend([
                f"{cell['stat']:.6f}",
                f"{cell['p']:.6f}",
                f"{cell['q']:.6f}",
                "1" if cell["ok"] else "0",
            ])
        writer.writerow(line)
    return buf.getvalue()


def _svg_sparkline(bins: list[int], expected: float) -> str:
    w, h = 110, 26
    mx = max(max(bins) if bins else 1, expected * 1.25, 1.0)
    bw = w / max(len(bins), 1)
    rects = []
    for i, c in enumerate(bins):
        bh = (c / mx) * (h - 3)
        x = i * bw + 1
        y = h - bh - 1
        rects.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw - 2:.1f}" height="{max(bh, 0.8):.1f}" rx="1" fill="#3b82f6"/>')
    ey = h - (expected / mx) * (h - 3) - 1
    line = f'<line x1="0" y1="{ey:.1f}" x2="{w}" y2="{ey:.1f}" stroke="#ef4444" stroke-width="0.9" stroke-dasharray="2,2"/>'
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">{"".join(rects)}{line}</svg>'


def export_html(report: TestReport) -> str:
    esc = html.escape
    status_cls = "pass" if report.passed else "fail"
    status_txt = "通过（PASS）" if report.passed else "未通过（FAIL）"
    expected_bin = report.sample_count / max(report.uniformity_bins, 1)

    rows_html = []
    for idx, it in enumerate(report.items, 1):
        pr_badge = '<span class="b b-ok">通过</span>' if it.pass_rate_ok else '<span class="b b-bad">未通过</span>'
        if not report.has_uniformity:
            pt_cell = "—"
            u_badge = '<span class="b b-na">2012版无</span>'
            spark = '<span style="color:#94a3b8;font-size:12px;">—</span>'
        elif report.sample_count == 1:
            pt_cell = "—"
            u_badge = '<span class="b b-na">单样本</span>'
            spark = _svg_sparkline(it.q_bins, expected_bin)
        else:
            pt_cell = f"{it.uniformity_pt:.6f}"
            u_badge = '<span class="b b-ok">通过</span>' if it.uniformity_ok else '<span class="b b-bad">未通过</span>'
            spark = _svg_sparkline(it.q_bins, expected_bin)
        f_badge = '<span class="b b-ok">通过</span>' if it.passed else '<span class="b b-bad">未通过</span>'
        rows_html.append(f"""
        <tr>
          <td>{idx}</td>
          <td>{esc(it.section)}</td>
          <td class="left">{esc(it.label)}</td>
          <td>{esc(it.param)}</td>
          <td>{it.pass_count} / {it.valid_count}</td>
          <td>{it.pass_rate * 100:.2f}% {pr_badge}</td>
          <td>{pt_cell} {u_badge}</td>
          <td>{spark}</td>
          <td>{f_badge}</td>
        </tr>""")

    warn_html = ""
    if report.warnings:
        items_li = "".join(f"<li>{esc(w)}</li>" for w in report.warnings)
        warn_html = f'<div class="warn"><strong>提示：</strong><ul>{items_li}</ul></div>'

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{esc(report.standard)} 随机性检测报告 - {esc(report.source)}</title>
<style>
  body {{ font-family: "Microsoft YaHei", "Segoe UI", system-ui, sans-serif; margin: 28px auto; max-width: 1180px; color: #0f172a; background: #f8fafc; padding: 0 18px; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  .sub {{ color: #475569; font-size: 13px; margin-bottom: 18px; }}
  .banner {{ display: flex; justify-content: space-between; align-items: center; padding: 16px 20px; border-radius: 10px; margin-bottom: 16px; border: 1px solid #e2e8f0; background: #fff; }}
  .banner.pass {{ border-left: 6px solid #10b981; }}
  .banner.fail {{ border-left: 6px solid #ef4444; }}
  .verdict {{ font-size: 20px; font-weight: 700; }}
  .pass .verdict {{ color: #059669; }}
  .fail .verdict {{ color: #dc2626; }}
  .meta {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 14px; }}
  .card .k {{ font-size: 12px; color: #64748b; }}
  .card .v {{ font-size: 15px; font-weight: 600; margin-top: 2px; word-break: break-all; }}
  .warn {{ background: #fffbeb; border: 1px solid #fde68a; color: #92400e; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }}
  .warn ul {{ margin: 4px 0 0 18px; padding: 0; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e2e8f0; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #e2e8f0; padding: 8px 10px; text-align: center; }}
  th {{ background: #f1f5f9; font-weight: 600; color: #334155; }}
  td.left {{ text-align: left; }}
  .b {{ display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; margin-left: 4px; }}
  .b-ok {{ background: #d1fae5; color: #065f46; }}
  .b-bad {{ background: #fee2e2; color: #991b1b; }}
  .b-na {{ background: #e2e8f0; color: #475569; }}
  .foot {{ margin-top: 14px; font-size: 12px; color: #64748b; text-align: right; }}
</style>
</head>
<body>
  <h1>{esc(report.standard)} 随机性检测报告</h1>
  <div class="sub">生成时间：{esc(report.created_at)} · 依据标准：中华人民共和国密码行业标准 {esc(report.standard)}</div>
  <div class="banner {status_cls}">
    <div>
      <div class="verdict">综合判定：{status_txt}</div>
      <div style="font-size:13px;color:#475569;margin-top:4px;">通过检测项：{report.passed_items} / {report.total_items} · 耗时：{report.elapsed_sec:.3f} 秒（{report.workers} 线程）</div>
    </div>
    <div style="text-align:right;font-size:13px;color:#334155;">
      <div>通过率阈值：≥ {report.min_pass} / {report.sample_count}（精确 {report.min_pass_exact:.2f}）</div>
      <div>{f"α = {report.alpha}，α<sub>T</sub> = {report.alpha_t}" if report.has_uniformity else f"α = {report.alpha}（2012 版仅判定通过率）"}</div>
    </div>
  </div>
  <div class="meta">
    <div class="card"><div class="k">待检数据源</div><div class="v">{esc(report.source)}</div></div>
    <div class="card"><div class="k">检测规格</div><div class="v">{esc(report.preset_name)}</div></div>
    <div class="card"><div class="k">样本数量 × 长度</div><div class="v">{report.sample_count:,} × {report.sample_bits:,} bit</div></div>
    <div class="card"><div class="k">格式 / 比特序</div><div class="v">{esc(report.source_format)} / {esc(report.bit_order.upper())}</div></div>
  </div>
  {warn_html}
  <table>
    <thead>
      <tr>
        <th>#</th><th>条款</th><th style="text-align:left">检测项目</th><th>参数</th>
        <th>通过样本数</th><th>通过率判定</th><th>分布均匀性 P<sub>T</sub></th>
        <th>Q_value 分布</th><th>判定</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
  <div class="foot">{f"红色虚线为 Q_value 10 区间均匀分布理论期望值（s / 10 = {expected_bin:.1f}）。" if report.has_uniformity else "GM/T 0005—2012 仅依据各检测项的样本通过率进行判定，不包含 Q_value 分布均匀性检测。"}</div>
</body>
</html>"""


def write_report(
    report: TestReport,
    out_path: Union[str, Path],
    include_details: bool = False,
) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    if ext == ".json":
        path.write_text(export_json(report, include_details=include_details), encoding="utf-8")
    elif ext == ".csv":
        path.write_text(export_csv(report), encoding="utf-8-sig")
    elif ext in (".html", ".htm"):
        path.write_text(export_html(report), encoding="utf-8")
    else:
        raise ValueError(f"不支持的报告格式: {ext}，请使用 .json / .csv / .html")
    return path
