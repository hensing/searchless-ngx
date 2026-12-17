from semantic.chunking import (
    OVERLAP_CHARS,
    SINGLE_CHUNK_CHARS,
    TARGET_CHARS,
    build_context_header,
    chunk_text,
    normalize,
)


def test_normalize_keeps_lines():
    assert normalize("a   b\t c \n\n\n\n d \r\n e") == "a b c\n\nd\ne"


def test_short_document_single_chunk():
    text = "Rechnung Nr. 42\nPosition 1: Diesel 81,43 EUR\nSumme 81,43 EUR"
    assert chunk_text(text) == [text]


def test_threshold_single_chunk():
    text = "x " * (SINGLE_CHUNK_CHARS // 2 - 1)
    assert len(chunk_text(text)) == 1


def test_long_document_respects_size_and_structure():
    lines = [f"Pos {i:03d}  Artikel Nummer {i}  1 Stk  {i},00 EUR" for i in range(300)]
    chunks = chunk_text("\n".join(lines))
    assert len(chunks) > 3
    assert all(len(c) <= TARGET_CHARS for c in chunks)
    # chunks break at line boundaries, never mid-line
    for c in chunks:
        assert c.split("\n")[0].startswith("Pos ")
        assert c.split("\n")[-1].endswith("EUR")


def test_overlap_between_chunks():
    paras = [f"Absatz {i}. " + ("Vertragstext " * 30).strip() for i in range(20)]
    chunks = chunk_text("\n\n".join(paras))
    assert len(chunks) > 2
    # the start of chunk n+1 repeats text from the end of chunk n
    tail = chunks[0][-OVERLAP_CHARS:]
    assert any(piece in chunks[1] for piece in tail.split("\n") if len(piece) > 20)


def test_giant_word_is_hard_split():
    chunks = chunk_text("A" * (TARGET_CHARS * 3))
    assert all(len(c) <= TARGET_CHARS for c in chunks)
    assert sum(len(c) for c in chunks) >= TARGET_CHARS * 3


def test_empty():
    assert chunk_text("") == []
    assert chunk_text("   \n  ") == []


def test_context_header():
    h = build_context_header(
        title="Stromrechnung 2025", correspondent="Stadtwerke Bonn", document_type="Rechnung",
        created="2025-12-20T00:00:00", tags=["Haus/Energie"], custom_fields={"Betrag": "EUR927.60", "Leer": None},
    )
    assert h.splitlines() == [
        "Title: Stromrechnung 2025",
        "Correspondent: Stadtwerke Bonn",
        "Document type: Rechnung",
        "Date: 2025-12-20",
        "Tags: Haus/Energie",
        "Fields: Betrag: EUR927.60",
    ]


def test_context_header_skips_unknowns():
    assert build_context_header(title="T", correspondent="Unknown", document_type="Unknown") == "Title: T"
