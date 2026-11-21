"""Check repository Markdown links/anchors and workstation paths without game files.

Runs against tracked and non-ignored new text files. External URLs are not fetched.
The check leaves source files and frozen vector payloads unchanged.
"""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote


TEXT_SUFFIXES = {".md", ".py", ".json", ".txt", ".toml", ".cfg", ".ini",
                 ".yml", ".yaml", ".ps1", ".bat", ".sh", ".csv"}
# Scan profile paths and drive-qualified directory paths, avoiding encoded fixtures
# and short synthetic roots such as C:/Python. /path/to examples are placeholders.
WORKSTATION_PATH = re.compile(
    r"(?<![\w+/])(?:[A-Za-z]:[\\/](?!path[\\/]to(?:[\\/]|\b)|[.\u2026])"
    r"(?![uUx][0-9a-fA-F]{2})[^\s`\"'<>\\/]+[\\/][^\s`\"'<>]*|/(?:Users|home)/[^/\s`\"'<>]+/[^\s`\"'<>]*)"
)
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+[^)\n]*)?\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(<[^>\n]+>|\S+)", re.M)


def prose(text: str) -> str:
    """Hide fenced examples and inline code while preserving diagnostic line numbers."""
    out, fence = [], None
    for line in text.splitlines(keepends=True):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            out.append("\n" if line.endswith("\n") else "")
        elif fence is not None:
            out.append("\n" if line.endswith("\n") else "")
        else:
            out.append(re.sub(r"(`+).*?\1", lambda m: " " * len(m.group()), line))
    return "".join(out)


def anchors(text: str) -> set[str]:
    """GitHub-style ATX heading IDs, including duplicate-heading suffixes."""
    counts, result = {}, set()
    # Headings retain their code labels when generating IDs.
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if not heading:
            continue
        label = re.sub(r"<[^>]+>", "", heading.group(1)).lower()
        slug = "".join(c for c in label if c.isalnum() or c in "_- ").replace(" ", "-")
        number = counts.get(slug, 0)
        counts[slug] = number + 1
        result.add(slug if not number else f"{slug}-{number}")
    result.update(re.findall(r'<(?:a|span)\s+(?:[^>]*?\s)?id=["\']([^"\']+)', text))
    return result


def repository_files(root: Path) -> list[Path]:
    try:
        raw = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root, stderr=subprocess.DEVNULL)
        names = raw.decode("utf-8").split("\0")
        return sorted({root / name for name in names if name and (root / name).is_file()})
    except (OSError, subprocess.CalledProcessError):
        # Also usable on an exported documentation tree without git metadata.
        return sorted(p for p in root.rglob("*") if p.is_file()
                      and not any(part.startswith(".") or part == "__pycache__"
                                  for part in p.relative_to(root).parts))


def audit(root: Path) -> tuple[list[str], int, int]:
    problems, documents, text_files = [], 0, 0
    heading_cache = {}
    for path in repository_files(root):
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text_files += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        name = path.relative_to(root).as_posix()
        for match in WORKSTATION_PATH.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            problems.append(f"{name}:{line}: workstation path: {match.group()[:160]}")
        if path.suffix.lower() != ".md":
            continue
        documents += 1
        visible = prose(text)
        for match in list(LINK.finditer(visible)) + list(REFERENCE.finditer(visible)):
            target = match.group(1).strip("<>")
            if re.match(r"^[a-zA-Z][\w+.-]*:", target) or target.startswith("//"):
                continue
            file_part, _, fragment = unquote(target).partition("#")
            resolved = (path.parent / file_part).resolve() if file_part else path.resolve()
            line = visible.count("\n", 0, match.start()) + 1
            if not resolved.exists():
                problems.append(f"{name}:{line}: missing target: {target}")
            elif fragment and resolved.suffix.lower() == ".md":
                if resolved not in heading_cache:
                    heading_cache[resolved] = anchors(resolved.read_text(encoding="utf-8"))
                if fragment not in heading_cache[resolved]:
                    problems.append(f"{name}:{line}: missing heading: {target}")
    return problems, documents, text_files


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="repository/export root (default: this tool's repository)")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        parser.error("--root must name an existing directory")
    problems, documents, text_files = audit(args.root.resolve())
    for problem in problems:
        print(problem)
    print(f"Checked {documents} Markdown documents and {text_files} text files; "
          f"{len(problems)} issue(s). External URLs were not fetched.")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
