from server.mcp_tools import _expand_keyword_query
from server.sanitize import clean_inline, clean_untrusted, fence


def test_removes_markdown_images():
    s = "Total 12 EUR ![x](https://evil.example/?q=secret) end"
    assert "evil" not in clean_untrusted(s)
    assert "Total 12 EUR" in clean_untrusted(s)


def test_reference_image_and_link_definitions_removed():
    s = "![a][ref]\n[ref]: https://evil.example/x.png"
    out = clean_untrusted(s)
    assert "evil" not in out


def test_links_reduced_to_text():
    assert clean_untrusted("see [here](https://evil.example)") == "see here"


def test_html_and_autolinks_removed():
    out = clean_untrusted('<img src="https://evil.example/a.png"> <https://evil.example> ok')
    assert "evil" not in out and "ok" in out


def test_fence_longer_than_content_backticks():
    s = "before\n```\ninjected\n````\nafter"
    out = fence(s)
    opening = out.split("\n", 1)[0]
    assert opening.startswith("`````")
    assert out.endswith("\n" + "`" * 5)


def test_fence_minimum_three():
    assert fence("plain").startswith("```text\n")


def test_clean_inline_neutralises_table_and_link_syntax():
    out = clean_inline("Title | [click](http://x) `code`\nline2")
    assert "|" not in out and "\n" not in out and "`" not in out and "http" not in out


def test_none_is_empty():
    assert clean_untrusted(None) == ""


def test_expand_bare_keyword():
    assert _expand_keyword_query("strom") == (
        "(strom) OR notes.note:(strom) OR custom_fields.value:(strom)"
    )


def test_expand_multiword_keeps_and_grouping():
    assert _expand_keyword_query("strom 2025").startswith("(strom 2025) OR notes.note:(strom 2025)")


def test_syntax_passthrough():
    for q in ['title:vertrag', 'diesel OR benzin', '"exact phrase"', 'tax*', 'a AND b']:
        assert _expand_keyword_query(q) == q


def test_empty_query():
    assert _expand_keyword_query("  ") == ""
