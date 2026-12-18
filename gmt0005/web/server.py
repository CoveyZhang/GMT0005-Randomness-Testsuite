"""零第三方依赖的本地 ThreadingHTTPServer REST API 与静态资源服务。"""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import __standard__, __version__
from ..engine import get_engine
from ..report import export_csv, export_html, export_json
from ..runner import TestReport, count_available_samples, run_file_test, run_quick_sample
from ..spec import DEFAULT_ALPHA, DEFAULT_ALPHA_T, PRESETS, get_preset

STATIC_DIR = Path(__file__).resolve().parent / "static"


@dataclass
class JobState:
    id: str
    status: str  # running | done | error | cancelled
    created_at: str
    source_label: str
    preset_id: str
    done: int = 0
    total: int = 0
    elapsed_sec: float = 0.0
    error: Optional[str] = None
    report: Optional[TestReport] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_status_dict(self, include_report: bool = False) -> dict:
        d = {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "source_label": self.source_label,
            "preset_id": self.preset_id,
            "done": self.done,
            "total": self.total,
            "elapsed_sec": round(self.elapsed_sec, 3),
            "error": self.error,
        }
        if self.report is not None:
            d["standard"] = self.report.standard
            d["passed"] = self.report.passed
            d["passed_items"] = self.report.passed_items
            d["total_items"] = self.report.total_items
            d["sample_count"] = self.report.sample_count
            if include_report:
                d["report"] = self.report.to_dict(include_details=False)
        return d


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobState] = {}
        self._uploads: Dict[str, Path] = {}
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="gmt0005_web_"))

    def save_upload_stream(self, filename: str, rfile, length: int) -> Tuple[str, str, int]:
        safe_name = Path(filename or "sample.bin").name
        uid = uuid.uuid4().hex[:12]
        dest = self._tmp_dir / f"{uid}_{safe_name}"
        rem = length
        written = 0
        with dest.open("wb") as f:
            while rem > 0:
                chunk = rfile.read(min(rem, 1024 * 1024))
                if not chunk:
                    break
                f.write(chunk)
                written += len(chunk)
                rem -= len(chunk)
        with self._lock:
            self._uploads[uid] = dest
        return uid, safe_name, written

    def get_upload_path(self, uid: str) -> Optional[Path]:
        with self._lock:
            return self._uploads.get(uid)

    def create_demo_file(self, preset_id: str, samples: int, biased: bool) -> Tuple[str, str, int]:
        preset = get_preset(preset_id)
        samples = max(1, min(samples, 2000))
        if preset.sample_bits >= 100_000_000:
            samples = min(samples, 5)
        elif preset.sample_bits >= 1_000_000:
            samples = min(samples, 200)
        total_bytes = (preset.sample_bits // 8) * samples
        uid = uuid.uuid4().hex[:12]
        tag = "biased" if biased else "csprng"
        fname = f"demo_{tag}_{preset_id}_{samples}.bin"
        dest = self._tmp_dir / f"{uid}_{fname}"
        with dest.open("wb") as f:
            rem = total_bytes
            while rem > 0:
                chunk = min(rem, 4 * 1024 * 1024)
                if biased:
                    raw = bytearray(os.urandom(chunk))
                    for i in range(0, len(raw), 4):
                        raw[i] |= 0x01
                    f.write(raw)
                else:
                    f.write(os.urandom(chunk))
                rem -= chunk
        with self._lock:
            self._uploads[uid] = dest
        return uid, fname, total_bytes

    def start_job(
        self,
        *,
        source_path: Path,
        source_label: str,
        preset_id: str,
        sample_count: Optional[int],
        fmt: str,
        bit_order: str,
        alpha: float,
        alpha_t: float,
        only_tasks: Optional[List[str]],
        workers: Optional[int],
    ) -> JobState:
        jid = uuid.uuid4().hex[:12]
        job = JobState(
            id=jid,
            status="running",
            created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            source_label=source_label,
            preset_id=preset_id,
        )
        with self._lock:
            self._jobs[jid] = job

        def _worker() -> None:
            def on_progress(done: int, total: int, elapsed: float) -> None:
                job.done = done
                job.total = total
                job.elapsed_sec = elapsed

            try:
                report = run_file_test(
                    source_path,
                    preset_id=preset_id,
                    sample_count=sample_count,
                    fmt=fmt,
                    bit_order=bit_order,
                    alpha=alpha,
                    alpha_t=alpha_t,
                    only_tasks=only_tasks,
                    workers=workers,
                    keep_details=False,
                    cancel_event=job.cancel_event,
                    on_progress=on_progress,
                )
                report.source = source_label
                job.report = report
                job.done = report.sample_count
                job.total = report.sample_count
                job.elapsed_sec = report.elapsed_sec
                job.status = "done"
            except InterruptedError:
                job.status = "cancelled"
            except Exception as e:
                job.error = str(e)
                job.status = "error"

        threading.Thread(target=_worker, daemon=True).start()
        return job

    def get_job(self, jid: str) -> Optional[JobState]:
        with self._lock:
            return self._jobs.get(jid)

    def list_jobs(self) -> List[dict]:
        with self._lock:
            jobs = list(self._jobs.values())
        jobs.reverse()
        return [j.to_status_dict(include_report=False) for j in jobs]

    def cancel_job(self, jid: str) -> bool:
        job = self.get_job(jid)
        if not job or job.status != "running":
            return False
        job.cancel_event.set()
        return True

    def cleanup(self) -> None:
        shutil.rmtree(self._tmp_dir, ignore_errors=True)


def _run_self_check() -> dict:
    """运行附录 C 的 13 组短向量快速校验（< 2 ms）。"""
    eng = get_engine()
    s128 = (
        "1100110000010101011011000100110011100000000000100100110101010001"
        "0001001111010110100000001101011111001100111001101101100010110010"
    )
    s100 = (
        "11001001000011111101101010100010001000010110100011"
        "00001000110100110001001100011001100010100010111000"
    )
    b128, n128 = eng.pack_ascii_bits(s128.encode())
    b100, n100 = eng.pack_ascii_bits(s100.encode())

    checks = []

    def add(ref: str, name: str, got_p: float, exp_p: float, got_q: float, exp_q: float) -> None:
        ok = abs(got_p - exp_p) < 1e-6 and abs(got_q - exp_q) < 1e-6
        checks.append({
            "ref": ref, "name": name,
            "got_p": round(got_p, 6), "exp_p": exp_p,
            "got_q": round(got_q, 6), "exp_q": exp_q,
            "ok": ok,
        })

    r = eng.monobit(b128, n128); add("C.1", "单比特频数检测", r.p_value, 0.215925, r.q_value, 0.892038)
    r = eng.block_freq(b100, n100, 10); add("C.2", "块内频数检测 (m=10)", r.p_value, 0.706438, r.q_value, 0.706438)
    r = eng.poker(b128, n128, 4); add("C.3", "扑克检测 (m=4)", r.p_value, 0.213734, r.q_value, 0.213734)
    r = eng.serial(b128, n128, 2)
    add("C.4", "重叠子序列检测 (m=2, P1)", r.p_value, 0.436868, r.q_value, 0.436868)
    add("C.4", "重叠子序列检测 (m=2, P2)", r.p_value2, 0.723674, r.q_value2, 0.723674)
    r = eng.runs(b128, n128); add("C.5", "游程总数检测", r.p_value, 0.620729, r.q_value, 0.310364)
    r = eng.runs_dist(b128, n128); add("C.6", "游程分布检测", r.p_value, 0.970152, r.q_value, 0.970152)
    r = eng.longest_run(b128, n128, 8, 1); add("C.7(1)", "块内最大“1”游程 (m=8)", r.p_value, 0.180598, r.q_value, 0.180598)
    r = eng.longest_run(b128, n128, 8, 0); add("C.7(2)", "块内最大“0”游程 (m=8)", r.p_value, 0.839299, r.q_value, 0.839299)
    r = eng.binary_deriv(b128, n128, 3); add("C.8", "二元推导检测 (k=3)", r.p_value, 0.039669, r.q_value, 0.980166)
    r = eng.autocorrelation(b128, n128, 1); add("C.9", "自相关检测 (d=1)", r.p_value, 0.790080, r.q_value, 0.395040)
    r = eng.cusum(b100, n100, 0); add("C.11(1)", "累加和检测（前向）", r.p_value, 0.219194, r.q_value, 0.219194)
    r = eng.cusum(b100, n100, 1); add("C.11(2)", "累加和检测（后向）", r.p_value, 0.114866, r.q_value, 0.114866)
    r = eng.approx_entropy(b100, n100, 2); add("C.12", "近似熵检测 (m=2)", r.p_value, 0.235301, r.q_value, 0.235301)
    r = eng.dft(b100, n100); add("C.15", "离散傅立叶检测", r.p_value, 0.654721, r.q_value, 0.327360)
    pt, _ = eng.uniformity_pt([2, 5, 8, 7, 2, 5, 2, 8, 9, 2])
    add("C.16", "样本分布均匀性判定 (P_T)", pt, 0.096578, pt, 0.096578)

    return {
        "passed": all(c["ok"] for c in checks),
        "count": len(checks),
        "checks": checks,
        "note": "C.10（矩阵秩）、C.13（线性复杂度）、C.14（Maurer）使用 e 的前 1,000,000 比特展开，可通过命令行 `python main.py verify` 执行完整 16 项校验。",
    }


_browse_lock = threading.Lock()


def _open_native_dialog(mode: str = "dir", initial_dir: Optional[str] = None) -> Optional[str]:
    """在独立子进程中调用系统原生文件/文件夹选择框（避免 Tk 非主线程问题）。"""
    if mode not in ("dir", "file"):
        raise ValueError("mode 必须为 'dir' 或 'file'")

    init = ""
    if initial_dir:
        p = Path(initial_dir.strip())
        if p.is_file():
            p = p.parent
        if p.is_dir():
            init = str(p)

    script = r"""
import ctypes, json, sys, tkinter as tk
from tkinter import filedialog
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass
mode = sys.argv[1]
init = sys.argv[2] if len(sys.argv) > 2 else ""
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
kw = {}
if init:
    kw["initialdir"] = init
if mode == "dir":
    path = filedialog.askdirectory(parent=root, title="选择待检测的样本文件夹", **kw)
else:
    path = filedialog.askopenfilename(
        parent=root,
        title="选择待检测的样本文件",
        filetypes=[("样本文件", "*.bin *.dat *.txt *.rnd"), ("所有文件", "*.*")],
        **kw,
    )
root.destroy()
sys.stdout.buffer.write(json.dumps(path or "", ensure_ascii=False).encode("utf-8"))
"""
    if not _browse_lock.acquire(blocking=False):
        raise RuntimeError("已有选择窗口正在打开，请先完成或关闭该窗口。")
    try:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-c", script, mode, init],
            capture_output=True,
            env=env,
            timeout=300,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"无法打开系统选择窗口: {err or '未知错误'}")
        chosen = json.loads(proc.stdout.decode("utf-8") or '""')
        if not chosen:
            return None
        return str(Path(chosen))
    finally:
        _browse_lock.release()


def _make_handler(manager: JobManager):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            pass

        def _send_json(self, data: object, status: int = 200) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, data: bytes, content_type: str, download_name: Optional[str] = None) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if download_name:
                quoted = urllib.parse.quote(download_name)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/info":
                self._send_json({
                    "standard": __standard__,
                    "version": __version__,
                    "cpu_count": os.cpu_count() or 1,
                    "default_alpha": DEFAULT_ALPHA,
                    "default_alpha_t": DEFAULT_ALPHA_T,
                    "presets": {k: v.to_dict() for k, v in PRESETS.items()},
                })
                return

            if path == "/api/jobs":
                self._send_json({"jobs": manager.list_jobs()})
                return

            if path.startswith("/api/jobs/"):
                parts = path.strip("/").split("/")
                jid = parts[2]
                job = manager.get_job(jid)
                if not job:
                    self._send_json({"error": "任务不存在"}, 404)
                    return
                if len(parts) == 4 and parts[3] == "export":
                    if not job.report:
                        self._send_json({"error": "报告尚未生成"}, 400)
                        return
                    qs = urllib.parse.parse_qs(parsed.query)
                    efmt = (qs.get("format", ["html"])[0]).lower()
                    stem = f"gmt0005_{jid}"
                    if efmt == "json":
                        self._send_bytes(export_json(job.report).encode("utf-8"),
                                         "application/json; charset=utf-8", f"{stem}.json")
                    elif efmt == "csv":
                        self._send_bytes(export_csv(job.report).encode("utf-8-sig"),
                                         "text/csv; charset=utf-8", f"{stem}.csv")
                    else:
                        self._send_bytes(export_html(job.report).encode("utf-8"),
                                         "text/html; charset=utf-8", f"{stem}.html")
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                inc = qs.get("include_report", ["1"])[0] != "0"
                self._send_json(job.to_status_dict(include_report=inc and job.status == "done"))
                return

            if path == "/api/verify":
                self._send_json(_run_self_check())
                return

            # Static files
            if path == "/":
                path = "/index.html"
            rel = path.lstrip("/")
            if ".." in rel:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            target = STATIC_DIR / rel
            if not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            ctype = ctype or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            self._send_bytes(target.read_bytes(), ctype)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                if path == "/api/upload":
                    qs = urllib.parse.parse_qs(parsed.query)
                    fname = qs.get("filename", ["sample.bin"])[0]
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0:
                        self._send_json({"error": "上传内容为空"}, 400)
                        return
                    uid, safe_name, size = manager.save_upload_stream(fname, self.rfile, length)
                    self._send_json({"upload_id": uid, "filename": safe_name, "size": size})
                    return

                body = self._read_json()

                if path == "/api/browse":
                    mode = body.get("mode", "dir")
                    initial = body.get("initial_dir") or ""
                    chosen = _open_native_dialog(mode=mode, initial_dir=initial)
                    self._send_json({"path": chosen, "cancelled": chosen is None})
                    return

                if path == "/api/inspect":
                    preset = get_preset(body.get("preset_id"), standard=body.get("standard"))
                    fmt = body.get("format", "auto")
                    src = self._resolve_source(body)
                    avail, resolved = count_available_samples(src, preset.sample_bits, fmt)
                    self._send_json({"available_samples": avail, "resolved_format": resolved})
                    return

                if path == "/api/demo":
                    uid, fname, size = manager.create_demo_file(
                        preset_id=body.get("preset_id") or ("2012-1m" if body.get("standard") == "2012" else "20k"),
                        samples=int(body.get("samples", 200)),
                        biased=bool(body.get("biased", False)),
                    )
                    self._send_json({"upload_id": uid, "filename": fname, "size": size})
                    return

                if path == "/api/jobs":
                    src = self._resolve_source(body)
                    label = body.get("source_label") or str(src.name if src.is_file() else src)
                    sc = body.get("sample_count")
                    wk = body.get("workers")
                    preset = get_preset(body.get("preset_id"), standard=body.get("standard"))
                    job = manager.start_job(
                        source_path=src,
                        source_label=label,
                        preset_id=preset.id,
                        sample_count=int(sc) if sc not in (None, "") else None,
                        fmt=body.get("format", "auto"),
                        bit_order=body.get("bit_order", "msb"),
                        alpha=float(body.get("alpha", DEFAULT_ALPHA)),
                        alpha_t=float(body.get("alpha_t", DEFAULT_ALPHA_T)),
                        only_tasks=body.get("only_tasks") or None,
                        workers=int(wk) if wk not in (None, "") else None,
                    )
                    self._send_json(job.to_status_dict(), 201)
                    return

                if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                    jid = path.strip("/").split("/")[2]
                    ok = manager.cancel_job(jid)
                    self._send_json({"cancelled": ok})
                    return

                if path == "/api/quick":
                    res = run_quick_sample(
                        body.get("sequence", ""),
                        input_mode=body.get("mode", "bits"),
                        alpha=float(body.get("alpha", DEFAULT_ALPHA)),
                        standard=body.get("standard", "2021"),
                    )
                    self._send_json(res)
                    return

                self._send_json({"error": "未知接口"}, 404)
            except Exception as e:
                self._send_json({"error": str(e)}, 400)

        def _resolve_source(self, body: dict) -> Path:
            uid = body.get("upload_id")
            if uid:
                p = manager.get_upload_path(uid)
                if not p or not p.exists():
                    raise FileNotFoundError("上传文件已失效，请重新上传。")
                return p
            local = (body.get("local_path") or "").strip()
            if not local:
                raise ValueError("请先上传样本文件或填写本机文件/目录路径。")
            p = Path(local)
            if not p.exists():
                raise FileNotFoundError(f"本机路径不存在: {local}")
            return p

    return Handler


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    # Ensure C engine loads cleanly before starting server
    get_engine()
    manager = JobManager()
    server = ThreadingHTTPServer((host, port), _make_handler(manager))
    url = f"http://{host}:{port}"
    print(f"{__standard__} 随机性检测 Web 界面已启动: {url}")
    print("按 Ctrl+C 停止服务。")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务...")
    finally:
        server.server_close()
        manager.cleanup()
