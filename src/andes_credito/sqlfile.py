"""Ejecución de archivos .sql versionados con parámetros ``${nombre}``.

Se usa para todo lo que no vive en el pipeline declarativo: snapshot de cartera,
vistas gold, Metric View, funciones de Unity Catalog y gobierno (grants/máscaras).
"""

from __future__ import annotations

import re
from pathlib import Path

_PARAM = re.compile(r"\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def render(sql: str, params: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        key = m.group(1)
        if key not in params:
            raise KeyError(f"Falta el parámetro SQL '{key}'")
        return str(params[key])

    return _PARAM.sub(repl, sql)


def split_statements(sql: str) -> list[str]:
    """Separa por ``;`` respetando strings '...', bloques $$...$$ y comentarios ``--``."""
    stmts: list[str] = []
    buf: list[str] = []
    i, n = 0, len(sql)
    in_single = in_dollar = in_comment = False
    while i < n:
        c = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if in_comment:
            buf.append(c)
            if c == "\n":
                in_comment = False
            i += 1
            continue
        if in_dollar:
            if c == "$" and nxt == "$":
                buf.append("$$")
                in_dollar = False
                i += 2
                continue
            buf.append(c)
            i += 1
            continue
        if in_single:
            buf.append(c)
            if c == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            if c == "'":
                in_single = False
            i += 1
            continue
        if c == "-" and nxt == "-":
            in_comment = True
            buf.append(c)
            i += 1
            continue
        if c == "$" and nxt == "$":
            in_dollar = True
            buf.append("$$")
            i += 2
            continue
        if c == "'":
            in_single = True
            buf.append(c)
            i += 1
            continue
        if c == ";":
            stmt = "".join(buf).strip()
            if _has_code(stmt):
                stmts.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    tail = "".join(buf).strip()
    if _has_code(tail):
        stmts.append(tail)
    return stmts


def _has_code(stmt: str) -> bool:
    lines = [ln for ln in stmt.splitlines() if ln.strip() and not ln.strip().startswith("--")]
    return bool(lines)


def load(path: str | Path, params: dict[str, str]) -> list[str]:
    return split_statements(render(Path(path).read_text(encoding="utf-8"), params))
