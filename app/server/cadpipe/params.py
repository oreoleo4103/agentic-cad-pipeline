"""Read and edit the named parameters at the top of part.py without an LLM.

A parameter is a module-level, single-line assignment of a literal number/bool/string:

    base_w = 120.0  # overall width
"""
from __future__ import annotations

import ast
import io
import tokenize
from typing import Any


def _comments(code: str) -> dict[int, str]:
    out: dict[int, str] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type == tokenize.COMMENT:
                out[tok.start[0]] = tok.string.lstrip("#").strip()
    except (tokenize.TokenError, IndentationError):
        pass
    return out


def read_params(code: str) -> list[dict[str, Any]]:
    tree = ast.parse(code)
    comments = _comments(code)
    out = []
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.lineno == node.end_lineno):
            val = node.value
            neg = False
            if isinstance(val, ast.UnaryOp) and isinstance(val.op, ast.USub) and isinstance(val.operand, ast.Constant):
                neg, val = True, val.operand
            if isinstance(val, ast.Constant) and isinstance(val.value, (int, float, bool, str)):
                v = -val.value if neg and not isinstance(val.value, (bool, str)) else val.value
                out.append({"name": node.targets[0].id, "value": v,
                            "type": type(v).__name__, "comment": comments.get(node.lineno, ""),
                            "line": node.lineno})
    return out


def set_params(code: str, changes: dict[str, Any]) -> str:
    params = {p["name"]: p for p in read_params(code)}
    unknown = set(changes) - set(params)
    if unknown:
        raise KeyError(f"unknown parameters: {sorted(unknown)}")
    lines = code.splitlines(keepends=True)
    tree = ast.parse(code)
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in changes:
            name = node.targets[0].id
            old_type = params[name]["type"]
            new = changes[name]
            if old_type == "float":
                new = float(new)
            elif old_type == "int":
                new = int(new)
            elif old_type == "bool":
                new = new if isinstance(new, bool) else str(new).lower() in ("1", "true", "yes")
            else:
                new = str(new)
            i = node.lineno - 1
            raw = lines[i].encode("utf-8")  # ast offsets are UTF-8 byte offsets
            start, end = node.value.col_offset, node.value.end_col_offset
            lines[i] = (raw[:start] + repr(new).encode("utf-8") + raw[end:]).decode("utf-8")
    result = "".join(lines)
    ast.parse(result)
    return result
