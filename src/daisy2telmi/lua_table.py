"""Read the Lua table a Flam pack's `script/nodes.lua` holds.

Only the shape `flam_pk` writes is read back: strings, numbers, `true`, `false`,
`nil`, and tables written either as a run of values or as named fields. A table
whose fields are named 1..n comes back as a list, the way it was written.
"""

from __future__ import annotations

import re

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_TOKEN = re.compile(
    r"""\s+
      | --[^\n]*
      | "(?:[^"\\]|\\.)*"
      | -?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?)
      | [A-Za-z_][A-Za-z0-9_]*
      | [{}=,\[\];]
    """,
    re.VERBOSE,
)
_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


class LuaTableError(ValueError):
    """A Lua table that cannot be read back."""


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    at = 0
    while at < len(text):
        found = _TOKEN.match(text, at)
        if found is None:
            raise LuaTableError(f"unexpected {text[at]!r}")
        at = found.end()
        piece = found[0]
        if not piece.isspace() and not piece.startswith("--"):
            out.append(piece)
    return out


def _string(token: str) -> str:
    body = token[1:-1]
    out: list[str] = []
    at = 0
    while at < len(body):
        char = body[at]
        if char != "\\":
            out.append(char)
            at += 1
            continue
        at += 1
        if at >= len(body):
            raise LuaTableError("a string ends on a backslash")
        mark = body[at]
        at += 1
        if mark in _ESCAPES or mark in ('"', "'", "\\"):
            out.append(_ESCAPES.get(mark, mark))
        elif mark == "\n":
            out.append("\n")
        elif mark == "z":
            while at < len(body) and body[at].isspace():
                at += 1
        elif mark == "x":
            if at + 2 > len(body):
                raise LuaTableError("a \\x escape needs two digits")
            out.append(chr(int(body[at : at + 2], 16)))
            at += 2
        elif mark.isdigit():
            digits = mark
            while at < len(body) and len(digits) < 3 and body[at].isdigit():
                digits += body[at]
                at += 1
            out.append(chr(int(digits, 10)))
        else:
            raise LuaTableError(f"unknown escape \\{mark}")
    return "".join(out)


def _number(token: str) -> int | float:
    if "x" in token or "X" in token:
        return int(token, 16)
    if "." in token or "e" in token or "E" in token:
        return float(token)
    return int(token)


class _Reader:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.at = 0

    def peek(self, ahead: int = 0) -> str | None:
        index = self.at + ahead
        return self.tokens[index] if index < len(self.tokens) else None

    def expect(self, token: str) -> None:
        if self.peek() != token:
            raise LuaTableError(f"expected {token}")
        self.at += 1

    def value(self) -> object:
        token = self.peek()
        if token is None:
            raise LuaTableError("the table ends before a value")
        self.at += 1
        if token == "{":
            return self.fields()
        if token[0] == '"':
            return _string(token)
        if token == "true":
            return True
        if token == "false":
            return False
        if token == "nil":
            return None
        if token[0].isdigit() or token[0] == "-":
            return _number(token)
        raise LuaTableError(f"{token} is not a value")

    def fields(self) -> dict | list:
        """One table's fields: named ones keyed as spelled, the rest kept in order."""
        fields: dict[object, object] = {}
        position = 0
        while True:
            token = self.peek()
            if token is None:
                raise LuaTableError("the table is never closed")
            if token == "}":
                self.at += 1
                break
            if token in (",", ";"):
                self.at += 1
                continue
            if token == "[":
                self.at += 1
                key: object = self.value()
                self.expect("]")
                self.expect("=")
            elif _NAME.fullmatch(token) and self.peek(1) == "=":
                key = token
                self.at += 2
            else:
                position += 1
                key = position
            fields[key] = self.value()
        if position and len(fields) == position and all(step in fields for step in range(1, position + 1)):
            return [fields[step] for step in range(1, position + 1)]
        return fields


def parse(text: str) -> object:
    """The one table a `script/nodes.lua` returns."""
    reader = _Reader(_tokens(text))
    if reader.peek() == "return":
        reader.at += 1
    graph = reader.value()
    if reader.peek() is not None:
        raise LuaTableError("more than one table follows")
    return graph
