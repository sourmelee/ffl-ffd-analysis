"""FFL Mobile system text: the jar's ``sysmes.dat`` / ``dbgmes.dat`` and the ``<tag>``
substitutions of ``j.a(Ljava/lang/String;)Ljava/lang/String;`` (decompile
``class_20.method_1052`` / ``method_1053`` / ``method_1047``).

* ``sysmes.dat`` (jar resource, read at boot into ``j.field_1040``): s16 count, then
  ``count`` strings, each an s16 byte length + Shift-JIS bytes (``method_1035``).  The
  retail file carries 5 stale bytes after the last string.  ``j.a(I)Ljava/lang/String;``
  (``method_950``) returns entry ``id`` with its tags expanded.
* ``dbgmes.dat``: s16 count, then u8-length strings — a debug table no code loads.

Tags: ``<name><number>`` (nestable: the number may itself be a tag); ``name`` is one of
:data:`TAGS`.  Anything else between ``<`` and ``>`` fails ``Integer.parseInt`` in the
original (NumberFormatException).
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

#: tag -> what it expands to (``method_1047``)
TAGS = {
    "tmp": "bank-2 event variable n (decimal)",
    "cha": "member n's name (j.a[n].field_171)",
    "par": "name of the member in party slot n",
    "ite": "item n's name",
    "job": "job n's name",
    "abc": "command ability n's name",
    "abp": "ability n's name",
    "mag": "magic n's name",
    "blv": "battle value c.method_789(3, n)",
    "bsv": "battle value c.method_789(6, n)",
    "usv": "j.field_1076[n] (decimal)",
    "usm": "j.field_1077[n] (string)",
}
TAG_ORDER = ("tmp", "cha", "par", "ite", "job", "abc", "abp", "mag", "blv", "bsv", "usv", "usm")


def _pstr_table(b: bytes, width: int) -> List[str]:
    n = int.from_bytes(b[0:2], "big", signed=True)
    p = 2
    out = []
    for _ in range(n):
        ln = int.from_bytes(b[p:p + width], "big")
        p += width
        out.append(bytes(b[p:p + ln]).decode("cp932", errors="replace"))
        p += ln
    return out


def parse_sysmes(b: bytes) -> List[str]:
    """``sysmes.dat``: the raw (unexpanded) system messages, index = message id."""
    return _pstr_table(b, 2)


def parse_dbgmes(b: bytes) -> List[str]:
    """``dbgmes.dat``: the debug strings (u8 lengths)."""
    return _pstr_table(b, 1)


def _close(s: str, p: int) -> int:
    """``method_1054``: index of the ``>`` that closes the tag opened before ``p``."""
    depth = 1
    i = p
    while i < len(s):
        if s[i] == "<":
            depth += 1
        elif s[i] == ">":
            depth -= 1
        if depth == 0:
            break
        i += 1
    return max(i, p) if max(i, p) < len(s) else len(s)


def _tag(s: str, p: int, resolve: Callable[[str, int], str]) -> str:
    """``method_1053`` + ``method_1047``: the expansion of the tag body starting at ``p``."""
    lt = s.find("<", p)
    end = _close(s, p)
    if 0 <= lt < end:
        body = s[p:lt] + _tag(s, lt + 1, resolve)
    else:
        body = s[p:s.find(">", p)]
    for name in TAG_ORDER:                     # first tag name contained anywhere in the body
        if name in body:
            return resolve(name, int(body[len(name):]))
    raise ValueError(f"no tag name in {body!r} (original: ArrayIndexOutOfBoundsException)")


def expand(s: str, resolve: Callable[[str, int], str]) -> str:
    """``method_1052``: expand every ``<tag n>`` of ``s`` with ``resolve(tag, n)``."""
    out = []
    i = 0
    while i < len(s):
        lt = s.find("<", i)
        if lt == i:
            out.append(_tag(s, lt + 1, resolve))
            i = _close(s, lt + 1) + 1
        else:
            j = len(s) if lt == -1 else min(lt, len(s))
            out.append(s[i:j])
            i = j
    return "".join(out)


def tag_names(messages: List[str]) -> Dict[str, int]:
    """How often each tag occurs in a message table."""
    import re
    out: Dict[str, int] = {}
    for m in messages:
        for t in re.findall(r"<([a-z]{3})", m):
            out[t] = out.get(t, 0) + 1
    return out


def placeholder(tag: str, n: int) -> str:
    """A readable stand-in for a tag (for viewers without game state)."""
    return f"[{tag}{n}]"


def preview(s: str, resolve: Optional[Callable[[str, int], str]] = None) -> str:
    return expand(s, resolve or placeholder)
