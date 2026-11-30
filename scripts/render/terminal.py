"""Corre comandos REALES y guarda su salida como una ventana de terminal (HTML) para capturar con Playwright.

    python scripts/render/terminal.py <nombre> "<titulo>" -- "<comando 1>" ["<comando 2>" ...]

Genera docs/capturas/html/<nombre>.html; scripts/render/screenshot.js lo convierte en PNG.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "capturas" / "html"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SECRETS = [(re.compile(r"(Bearer )[A-Za-z0-9._\-]+"), r"\1<token>"),
           (re.compile(r"(access_token\":\s*\")[^\"]+"), r"\1<token>")]

CSS = """
body{margin:0;background:#e9ecef;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;padding:28px}
.win{max-width:1180px;margin:auto;border-radius:12px;overflow:hidden;box-shadow:0 18px 50px rgba(0,0,0,.25);background:#1e1e2e}
.bar{background:#2b2b3c;padding:10px 14px;display:flex;align-items:center;gap:8px}
.dot{width:12px;height:12px;border-radius:50%}.r{background:#ff5f57}.y{background:#febc2e}.g{background:#28c840}
.title{color:#cdd6f4;font-size:13px;margin-left:12px;opacity:.85}
pre{margin:0;padding:18px 20px;color:#cdd6f4;font:13.5px/1.5 'JetBrains Mono','Cascadia Code',Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-word}
.p{color:#a6e3a1}.c{color:#f9e2af}.ok{color:#a6e3a1}.err{color:#f38ba8}.warn{color:#fab387}.dim{color:#7f849c}.hi{color:#89b4fa}
"""


def colorize(line: str) -> str:
    s = html.escape(line)
    if re.search(r"(FAILED|ERROR|Traceback|IncompleteExtraction|Error:|✗)", line):
        return f'<span class="err">{s}</span>'
    if re.search(r"(WARNING|WARN )", line):
        return f'<span class="warn">{s}</span>'
    if re.search(r"(PASSED|passed| ok |^ok |INFO .*(COPY|tick|backfill|resultado|gestiones leídas)|HTTP/1.1 2\d\d|✓)", line):
        return f'<span class="ok">{s}</span>'
    if re.search(r"^(HTTP/|x-|X-|content-type|date:|server:)", line, re.I):
        return f'<span class="hi">{s}</span>'
    return s


def run(cmds: list[str], max_lines: int) -> str:
    env = {**os.environ, "PYTHONPATH": "src:.", "FORCE_COLOR": "0", "NO_COLOR": "1", "COLUMNS": "130"}
    parts = []
    for cmd in cmds:
        shown = cmd.split(" #", 1)[0]
        parts.append(f'<span class="p">andes@local</span>:<span class="hi">~/Andes-credito</span>$ '
                     f'<span class="c">{html.escape(shown)}</span>')
        r = subprocess.run(["bash", "-lc", cmd], cwd=ROOT, env=env, capture_output=True, text=True)
        out = ANSI.sub("", (r.stdout or "") + (r.stderr or ""))
        for rx, rep in SECRETS:
            out = rx.sub(rep, out)
        lines = out.rstrip("\n").splitlines()
        if len(lines) > max_lines:
            lines = lines[: max_lines // 3] + [f"… ({len(lines) - max_lines} líneas más) …"] + lines[-(2 * max_lines // 3):]
        parts.extend(colorize(ln) for ln in lines)
        parts.append("")
    return "\n".join(parts)


if __name__ == "__main__":
    name, title = sys.argv[1], sys.argv[2]
    sep = sys.argv.index("--")
    cmds = sys.argv[sep + 1:]
    max_lines = int(os.getenv("MAX_LINES", "60"))
    body = run(cmds, max_lines)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(
        f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body><div class='win'>"
        f"<div class='bar'><span class='dot r'></span><span class='dot y'></span><span class='dot g'></span>"
        f"<span class='title'>{html.escape(title)}</span></div><pre>{body}</pre></div></body></html>",
        encoding="utf-8")
    print(f"ok {name}")
