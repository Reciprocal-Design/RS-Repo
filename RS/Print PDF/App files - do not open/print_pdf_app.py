#!/usr/bin/env python3
"""
Make Print PDF - browser app
============================

Starts a small private web page on this Mac (only this computer can open it)
where you drag in a Figma export, check the pages and download the
print-ready PDF. All the real work is done by make_print_pdf.py.

Run:  python3 print_pdf_app.py          (the 'Make Print PDF' file does this)
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import make_print_pdf as mp

HERE = Path(__file__).resolve().parent
INDEX = HERE / "app" / "index.html"
IDLE_MINUTES = 45          # stop by itself when the page has been closed this long
MAX_UPLOAD = 1024 ** 3     # 1 GB per file

WORK = Path(tempfile.mkdtemp(prefix="rs-print-pdf-"))
SESSIONS: dict[str, Path] = {}
LOCK = threading.Lock()
LAST_SEEN = time.time()
TOKEN = secrets.token_urlsafe(16)   # stops other websites talking to this server
SERVER = None


# --------------------------------------------------------------------------
# Work
# --------------------------------------------------------------------------

def session_dir(sid: str) -> Path:
    d = SESSIONS.get(sid)
    if not d:
        raise mp.PrintError("This page has expired. Reload it and add your files again.")
    return d


def safe_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name.strip()
    if not name or name.startswith("."):
        raise mp.PrintError(f"Can't use the file name '{name}'.")
    return name


def accepted(name: str) -> bool:
    ext = Path(name).suffix.lower()
    return ext == ".pdf" or ext in mp.IMAGE_EXTS


def add_upload(sid: str, name: str, data: bytes) -> list[str]:
    """Save an uploaded file. Zips (what Figma downloads) are unpacked."""
    d = session_dir(sid) / "in"
    d.mkdir(exist_ok=True)
    name = safe_name(name)
    added: list[str] = []
    if name.lower().endswith(".zip"):
        zpath = session_dir(sid) / "upload.zip"
        zpath.write_bytes(data)
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                inner = Path(info.filename)
                if info.is_dir() or "__MACOSX" in inner.parts or inner.name.startswith("."):
                    continue
                if not accepted(inner.name) or info.file_size > MAX_UPLOAD:
                    continue
                target = d / safe_name(inner.name)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                added.append(target.name)
        zpath.unlink()
        if not added:
            raise mp.PrintError(f"'{name}' has no PDF or image files in it.")
    elif accepted(name):
        (d / name).write_bytes(data)
        added.append(name)
    else:
        raise mp.PrintError(f"'{name}' isn't a PDF or image, so it was skipped.")
    return added


def settings_from(body: dict) -> dict:
    s = body.get("settings") or {}
    size = mp.SIZES.get(str(s.get("size", "A5")).upper(), mp.SIZES["A5"])
    fmt = s.get("format", "x4")
    return {
        "format": fmt if fmt in mp.FORMATS else "x4",
        "layout": mp.Layout(size[0], size[1], float(s.get("bleed", 3) or 3), marks=bool(s.get("marks", True))),
        "booklet": bool(s.get("booklet", True)),
        "allow_no_bleed": bool(s.get("allowNoBleed", False)),
        "flatten_dpi": 600 if s.get("sharpText") else 400,
    }


def ordered_files(sid: str, order: list[str] | None) -> list[Path]:
    d = session_dir(sid) / "in"
    present = {p.name: p for p in d.iterdir()} if d.exists() else {}
    if not present:
        raise mp.PrintError("Add your Figma export first.")
    if order:
        names = [n for n in order if n in present]
        names += sorted((n for n in present if n not in names), key=lambda n: mp.order_key(Path(n).stem))
    else:
        names = sorted(present, key=lambda n: mp.order_key(Path(n).stem))
    return [present[n] for n in names]


def file_url(sid: str, path: Path) -> str:
    rel = path.relative_to(session_dir(sid))
    return f"/file?s={sid}&t={TOKEN}&p={quote(str(rel))}&v={int(path.stat().st_mtime * 1000)}"


def assemble(sid: str, body: dict):
    cfg = settings_from(body)
    files = ordered_files(sid, body.get("order"))
    sources = mp.collect_sources([str(f) for f in files], 95, sort=False)
    writer, plan, dpi_problems = mp.build_pages(
        sources, cfg["layout"], 0.0035, cfg["allow_no_bleed"], 250)
    rgb = session_dir(sid) / "assembled_rgb.pdf"
    writer.add_metadata({"/Title": "Booklet"})
    with open(rgb, "wb") as fh:
        writer.write(fh)
    return cfg, files, plan, dpi_problems, rgb


def page_list(plan) -> list[dict]:
    pages = []
    for op in plan:
        part = "" if op.kind.startswith("page") else (" · left" if op.half == 0 else " · right")
        pages.append({"label": op.source.label + part, "notes": op.notes})
    return pages


def api_analyse(sid: str, body: dict) -> dict:
    cfg, files, plan, dpi_problems, rgb = assemble(sid, body)
    gs = mp.find_ghostscript()
    thumbs = mp.render_thumbnails(gs, rgb, session_dir(sid) / "thumbs", "rgb", 24)
    pages = page_list(plan)
    for p, t in zip(pages, thumbs):
        p["thumb"] = file_url(sid, t)
    warnings = []
    n = len(pages)
    if cfg["booklet"] and n % 4:
        add, remove = 4 - n % 4, n % 4
        warnings.append(f"{n} pages. A stapled booklet needs a multiple of 4, "
                        f"so {n + add} or {n - remove} pages.")
    if dpi_problems:
        warnings.append(f"{dpi_problems} image file(s) are low resolution. Export them from "
                        "Figma at 4x, or export as PDF instead.")
    return {"files": [f.name for f in files], "pages": pages, "warnings": warnings, **geometry(cfg)}


def geometry(cfg) -> dict:
    lay = cfg["layout"]
    return {"bleed": lay.bleed, "slug": lay.slug / mp.MM, "trimW": lay.trim_w, "trimH": lay.trim_h}


def api_convert(sid: str, body: dict) -> dict:
    cfg, files, plan, dpi_problems, rgb = assemble(sid, body)
    gs = mp.find_ghostscript()
    profile = mp.find_profile(None)
    name = (body.get("name") or "Booklet").strip() or "Booklet"
    name = "".join(c for c in name if c not in '/\\:*?"<>|').strip() or "Booklet"
    out = session_dir(sid) / "out" / f"{name} - PRINT.pdf"
    out.parent.mkdir(exist_ok=True)
    for old in out.parent.glob("*.pdf"):
        old.unlink()
    mp.run_ghostscript(gs, rgb, out, profile, name, cfg["flatten_dpi"], cfg["layout"], cfg["format"])
    issues = mp.preflight(out, cfg["layout"], cfg["booklet"], cfg["format"])
    if dpi_problems:
        issues.append(f"{dpi_problems} image file(s) below 250 dpi at print size")
    thumbs = mp.render_thumbnails(gs, out, session_dir(sid) / "thumbs", "cmyk", 24)
    pages = page_list(plan)
    for p, t in zip(pages, thumbs):
        p["thumb"] = file_url(sid, t)
    return {
        "pages": pages,
        "issues": issues,
        "download": file_url(sid, out) + "&download=1",
        "filename": out.name,
        "sizeMB": round(out.stat().st_size / 1e6, 1),
        "profile": profile.name,
        "format": mp.FORMATS[cfg["format"]],
        **geometry(cfg),
    }


def api_status() -> dict:
    status = {"ghostscript": None, "profile": None, "problems": []}
    try:
        status["ghostscript"] = mp.find_ghostscript()
    except mp.PrintError as e:
        status["problems"].append(str(e))
    try:
        status["profile"] = mp.find_profile(None).name
    except mp.PrintError as e:
        status["problems"].append(str(e))
    return status


# --------------------------------------------------------------------------
# Web server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "MakePrintPDF"

    def log_message(self, fmt, *args):  # keep the Terminal window quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page was reloaded or closed mid-request

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _authorised(self, q) -> bool:
        tok = self.headers.get("X-Token") or (q.get("t") or [""])[0]
        return secrets.compare_digest(tok, TOKEN)

    def do_GET(self):
        global LAST_SEEN
        LAST_SEEN = time.time()
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/":
            if not self._authorised(q):
                return self._send(403, b"Open this page from the 'Make Print PDF' file.", "text/plain")
            html = INDEX.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if not self._authorised(q):
            return self._send(403, b"forbidden", "text/plain")
        if url.path == "/api/status":
            return self._json(200, api_status())
        if url.path == "/api/ping":
            return self._json(200, {"ok": True})
        if url.path == "/file":
            try:
                base = session_dir(q["s"][0]).resolve()
                path = (base / unquote(q["p"][0])).resolve()
                if base not in path.parents or not path.is_file():
                    raise mp.PrintError("not found")
            except (KeyError, mp.PrintError):
                return self._send(404, b"not found", "text/plain")
            ctype = "application/pdf" if path.suffix == ".pdf" else "image/png"
            extra = {}
            if "download" in q:
                extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(path.name)}"
            return self._send(200, path.read_bytes(), ctype, extra)
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        global LAST_SEEN
        LAST_SEEN = time.time()
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if not self._authorised(q):
            return self._send(403, b"forbidden", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            return self._json(413, {"error": "That file is too big (over 1 GB)."})
        data = self.rfile.read(length) if length else b""
        try:
            if url.path == "/api/session":
                sid = secrets.token_hex(8)
                d = WORK / sid
                d.mkdir()
                with LOCK:
                    SESSIONS[sid] = d
                return self._json(200, {"session": sid})
            if url.path == "/api/quit":
                self._json(200, {"ok": True})
                threading.Thread(target=SERVER.shutdown, daemon=True).start()
                return
            if url.path == "/api/upload":
                sid = q["s"][0]
                name = unquote(self.headers.get("X-Filename", ""))
                return self._json(200, {"added": add_upload(sid, name, data)})
            body = json.loads(data or b"{}")
            sid = body.get("session", "")
            if url.path == "/api/clear":
                d = session_dir(sid) / "in"
                if d.exists():
                    shutil.rmtree(d)
                return self._json(200, {"ok": True})
            if url.path == "/api/remove":
                p = session_dir(sid) / "in" / safe_name(body.get("file", ""))
                if p.exists():
                    p.unlink()
                return self._json(200, {"ok": True})
            if url.path == "/api/analyse":
                try:
                    return self._json(200, api_analyse(sid, body))
                except mp.PrintError as e:
                    try:
                        files = [f.name for f in ordered_files(sid, body.get("order"))]
                    except mp.PrintError:
                        files = []
                    return self._json(400, {"error": str(e), "files": files})
            if url.path == "/api/convert":
                return self._json(200, api_convert(sid, body))
            return self._json(404, {"error": "unknown action"})
        except mp.PrintError as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:  # show something useful rather than hanging
            traceback.print_exc()
            return self._json(500, {"error": f"Something went wrong: {e}"})


def free_port() -> int:
    for port in range(8765, 8800):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def watchdog(server):
    while True:
        time.sleep(30)
        if time.time() - LAST_SEEN > IDLE_MINUTES * 60:
            print("\nNo activity for a while, so the app has stopped. Double-click "
                  "'Make Print PDF' to start it again.")
            server.shutdown()
            return


def main() -> int:
    try:
        mp.find_ghostscript()
    except mp.PrintError as e:
        print(e)  # the page also shows this; carry on so people see it there
    global SERVER
    port = free_port()
    server = SERVER = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{server.server_port}/?t={TOKEN}"
    print("Make Print PDF is open in your web browser.")
    print("This window keeps it running, so it tucks itself into your Dock.")
    print("When you're done, click 'Finish' on the page.\n")
    print(f"If the page didn't open, copy this into your browser:\n  {url}\n")
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if not os.environ.get("RS_PRINT_NO_BROWSER"):
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
