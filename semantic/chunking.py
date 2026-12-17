"""Structure-aware chunking and per-chunk context headers.

- Text is split on structure first (paragraphs → lines → sentences → words →
  characters), so invoice line items, addresses and tables keep their line breaks.
- Sizes are approximate tokens (chars / 4); target ~400 tokens with ~15 % overlap.
- Short documents (most invoices and letters) stay a single chunk.
- A deterministic context header (title, correspondent, type, date, tags, custom
  fields) is prepended to the text that is EMBEDDED — a cheap form of contextual
  retrieval. The stored chunk text stays the plain body, so snippets stay clean.
"""
import re
from collections.abc import Iterable

CHARS_PER_TOKEN = 4
TARGET_TOKENS = 400
OVERLAP_RATIO = 0.15
SINGLE_CHUNK_FACTOR = 1.5

TARGET_CHARS = TARGET_TOKENS * CHARS_PER_TOKEN
OVERLAP_CHARS = int(TARGET_CHARS * OVERLAP_RATIO)
SINGLE_CHUNK_CHARS = int(TARGET_CHARS * SINGLE_CHUNK_FACTOR)

# Separators tried in order; each keeps itself attached to the preceding piece.
_SEPARATORS = ["\n\n", "\n", ". ", "; ", ", ", " "]
_MAX_HEADER_FIELDS_CHARS = 400


def normalize(text: str) -> str:
    """Collapse runs of spaces/tabs and excess blank lines; keep line structure."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_keep(text: str, sep: str) -> list[str]:
    parts = text.split(sep)
    return [p + sep for p in parts[:-1]] + [parts[-1]] if len(parts) > 1 else parts


def _atoms(text: str, size: int, seps: list[str]) -> list[str]:
    """Break text into pieces no longer than size, preferring coarse separators."""
    if len(text) <= size:
        return [text]
    if not seps:
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = seps[0], seps[1:]
    pieces = _split_keep(text, sep)
    if len(pieces) == 1:
        return _atoms(text, size, rest)
    out: list[str] = []
    for p in pieces:
        out.extend(_atoms(p, size, rest) if len(p) > size else [p])
    return out


def _merge(atoms: list[str], size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    has_new = False  # does `current` hold anything beyond carried-over overlap?
    for atom in atoms:
        if current and has_new and length + len(atom) > size:
            chunks.append("".join(current).strip())
            # carry trailing atoms as overlap, never so much that the next atom won't fit
            carry: list[str] = []
            carry_len = 0
            for prev in reversed(current):
                if carry_len + len(prev) > min(overlap, size - len(atom)):
                    break
                carry.insert(0, prev)
                carry_len += len(prev)
            current, length, has_new = carry, carry_len, False
        current.append(atom)
        length += len(atom)
        has_new = True
    if current and has_new:
        chunks.append("".join(current).strip())
    return [c for c in chunks if c]


def chunk_text(
    text: str,
    target_chars: int = TARGET_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
    single_chunk_chars: int = SINGLE_CHUNK_CHARS,
) -> list[str]:
    text = normalize(text)
    if not text:
        return []
    if len(text) <= single_chunk_chars:
        return [text]
    return _merge(_atoms(text, target_chars, _SEPARATORS), target_chars, overlap_chars)


def _fmt_field(name: str, value) -> str:
    return f"{name}: {value}"


def build_context_header(
    title: str = "",
    correspondent: str = "",
    document_type: str = "",
    created: str = "",
    tags: Iterable[str] = (),
    custom_fields: dict[str, object] | None = None,
) -> str:
    """Deterministic one-block summary of the document, prepended before embedding."""
    lines = []
    if title:
        lines.append(f"Title: {title}")
    if correspondent and correspondent != "Unknown":
        lines.append(f"Correspondent: {correspondent}")
    if document_type and document_type != "Unknown":
        lines.append(f"Document type: {document_type}")
    if created:
        lines.append(f"Date: {str(created)[:10]}")
    tags = [t for t in tags if t]
    if tags:
        lines.append(f"Tags: {', '.join(tags)}")
    if custom_fields:
        parts = [_fmt_field(k, v) for k, v in custom_fields.items() if v not in (None, "", [])]
        joined = "; ".join(parts)
        if len(joined) > _MAX_HEADER_FIELDS_CHARS:
            joined = joined[:_MAX_HEADER_FIELDS_CHARS].rsplit(";", 1)[0] + "; …"
        if joined:
            lines.append(f"Fields: {joined}")
    return "\n".join(lines)
