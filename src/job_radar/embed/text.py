"""The text that gets embedded: the CV (private, never logged) and a posting."""

import hashlib
import re
from pathlib import Path

from job_radar.classify.api import SectionKind, line_kinds

__all__ = ["CvError", "content_hash", "cv_text", "posting_text"]

_POSTING_CHARS = 1500
_CV_SUFFIXES = frozenset({".tex", ".txt", ".md"})

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(
    r"(?:https?://|www\.|\b[\w-]+\.(?:com|org|net|io|dev|co\.il|il)/)\S*", re.IGNORECASE
)
_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d")
_COMMENT = re.compile(r"(?<!\\)%.*$", re.MULTILINE)
_BODY = re.compile(r"\\begin\{document\}(.*)\\end\{document\}", re.DOTALL)
_CENTER = re.compile(r"\\begin\{center\}.*?\\end\{center\}", re.DOTALL)
_LANGUAGES_TEX = re.compile(
    r"\\(?:sub)*(?:cv)?section\*?\{\s*(?:spoken\s+)?(?:languages?|שפות)\s*\}.*?(?=\\(?:sub)*section|\\end\{document\}|\Z)",
    re.DOTALL | re.IGNORECASE,
)
_HEADING = re.compile(r"^\s*(?:#+\s*)?(?:spoken\s+)?(?:languages?|שפות)\s*:?\s*$", re.IGNORECASE)
_MD_HEADING = re.compile(r"^\s*#+\s")
_COMMAND = re.compile(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?")
_ESCAPED = re.compile(r"\\([&%$#_{}])")
_LINE_BREAK = re.compile(r"\\\\")
_NOISE = re.compile(r"[{}~|]")
_SPACES = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")


class CvError(Exception):
    """The CV is missing, unreadable, of an unknown kind or has no text left."""


def _has_contact(line: str) -> bool:
    if _EMAIL.search(line) or _URL.search(line):
        return True
    return any(sum(c.isdigit() for c in m.group()) >= 9 for m in _PHONE.finditer(line))


def _drop_languages(lines: list[str]) -> list[str]:
    """Remove a "Languages" heading and its content (up to the next heading or a blank line)."""
    kept: list[str] = []
    skipping = False
    seen_content = False
    for line in lines:
        if _HEADING.match(line):
            skipping, seen_content = True, False
            continue
        if skipping:
            if _MD_HEADING.match(line) or (not line.strip() and seen_content):
                skipping = False
            else:
                seen_content = seen_content or bool(line.strip())
                continue
        kept.append(line)
    return kept


_HEADER_MAX_LINES = 3


def _drop_plain_header(lines: list[str]) -> list[str]:
    """Drop a plain-text CV's header: a leading title line, or the first block of a few lines."""
    start = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    if start == len(lines):
        return lines
    if _MD_HEADING.match(lines[start]):
        return lines[start + 1 :]
    end = start
    while end < len(lines) and lines[end].strip():
        end += 1
    if end - start <= _HEADER_MAX_LINES and end < len(lines):
        return lines[end:]
    return lines


def cv_text(path: Path) -> str:
    """The CV's visible text without contact details, the header and the languages section."""
    if path.suffix.lower() not in _CV_SUFFIXES:
        raise CvError("the CV must be a .tex, .txt or .md file")
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise CvError("the CV file cannot be read") from None
    is_tex = path.suffix.lower() == ".tex"
    if is_tex:
        raw = _COMMENT.sub("", raw)
        body = _BODY.search(raw)
        raw = body.group(1) if body else raw
        raw = _CENTER.sub("", raw)
        raw = _LANGUAGES_TEX.sub("", raw)
    lines = raw.splitlines()
    if not is_tex:
        lines = _drop_plain_header(lines)
    lines = [line for line in lines if not _has_contact(line)]
    if not is_tex:
        lines = _drop_languages(lines)
    text = "\n".join(lines)
    if is_tex:
        text = _ESCAPED.sub(r"\1", _COMMAND.sub(" ", _LINE_BREAK.sub("\n", text)))
        text = _NOISE.sub(" ", text)
    text = _BLANKS.sub("\n\n", "\n".join(_SPACES.sub(" ", ln).strip() for ln in text.splitlines()))
    text = text.strip()
    if not text:
        raise CvError("the CV has no text left after removing the header and contact details")
    return text


def posting_text(title: str, body: str) -> str:
    """The title and the requirement lines; without a requirement section, the body's start."""
    lines = [
        line.strip()
        for _, line, kind in line_kinds(body)
        if kind == SectionKind.REQUIREMENTS and line.strip()
    ]
    text = "\n".join(lines) if lines else body.strip()
    return f"{title.strip()}\n{text[:_POSTING_CHARS]}".strip()


def content_hash(text: str, model: str) -> str:
    """Hex sha256 of the model name and the text; a change in either re-embeds."""
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()
