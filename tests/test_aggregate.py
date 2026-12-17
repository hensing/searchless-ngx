from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from server.aggregate import aggregate, format_value, parse_amount, totals_by_currency

FIELDS = {
    1: {"name": "Betrag", "data_type": "monetary", "select_options": [], "document_count": 9},
    2: {"name": "Bezugsjahr", "data_type": "integer", "select_options": [], "document_count": 9},
    3: {"name": "Zahlart", "data_type": "select", "select_options": ["SEPA"], "document_count": 3},
    4: {"name": "Verbrauch", "data_type": "float", "select_options": [], "document_count": 2},
}
NAMES = {
    "correspondent": {1: "Stadtwerke", 2: "Telekom"}.get,
    "document_type": {1: "Rechnung"}.get,
    "tag": {10: "Haus/Energie", 11: "Steuer"}.get,
}


def _doc(i, created, amount, corr=1, tags=(10,), field=1):
    cfs = [] if amount is None else [{"field": field, "value": amount}]
    return {"id": i, "created": created, "correspondent": corr, "document_type": 1,
            "tags": list(tags), "custom_fields": cfs}


# --- parse_amount -----------------------------------------------------------

@pytest.mark.parametrize(("value", "expected"), [
    ("EUR123.45", ("EUR", Decimal("123.45"))),
    ("eur5", ("EUR", Decimal(5))),
    ("123.45", (None, Decimal("123.45"))),
    ("EUR-12.50", ("EUR", Decimal("-12.50"))),
    (" USD 9.99 ", ("USD", Decimal("9.99"))),
    (42, (None, Decimal(42))),
])
def test_parse_monetary(value, expected):
    assert parse_amount(value, "monetary") == expected


@pytest.mark.parametrize("value", [None, "", "EUR", "abc", "12,50", "EUR1.2.3", True])
def test_parse_monetary_rejects(value):
    assert parse_amount(value, "monetary") is None


def test_parse_numbers():
    assert parse_amount(2025, "integer") == (None, Decimal(2025))
    assert parse_amount(12.5, "float") == (None, Decimal("12.5"))
    assert parse_amount("x", "float") is None


# --- aggregate ----------------------------------------------------------------

def test_sum_is_exact_in_cents():
    docs = [_doc(i, "2025-01-01", "EUR0.10") for i in range(1, 4)]
    totals = totals_by_currency(aggregate(docs, 1, "monetary", "none", NAMES))
    assert totals["EUR"].result("sum") == Decimal("0.30")  # float would give 0.30000000000000004


def test_group_by_month_sorted_and_missing_reported():
    docs = [
        _doc(1, "2025-03-05", "EUR10.00"),
        _doc(2, "2025-01-20", "EUR20.00"),
        _doc(3, "2025-01-02", "EUR5.50"),
        _doc(4, "2025-02-11", None),
    ]
    r = aggregate(docs, 1, "monetary", "month", NAMES)
    assert [k[0] for k in r.buckets] == ["2025-01", "2025-03"]
    assert r.buckets[("2025-01", "EUR")].result("sum") == Decimal("25.50")
    assert r.missing_ids == [4]
    assert sorted(r.included_ids) == [1, 2, 3]


def test_group_by_correspondent_and_quarter():
    docs = [_doc(1, "2025-02-01", "EUR1", corr=1), _doc(2, "2025-05-01", "EUR2", corr=2)]
    r = aggregate(docs, 1, "monetary", "correspondent", NAMES)
    assert {k[0] for k in r.buckets} == {"Stadtwerke", "Telekom"}
    r = aggregate(docs, 1, "monetary", "quarter", NAMES)
    assert [k[0] for k in r.buckets] == ["2025-Q1", "2025-Q2"]


def test_multi_tag_counts_once_in_total():
    docs = [_doc(1, "2025-01-01", "EUR100", tags=(10, 11)), _doc(2, "2025-01-01", "EUR50", tags=(10,))]
    r = aggregate(docs, 1, "monetary", "tag", NAMES)
    assert r.multi_tag
    assert r.buckets[("Haus/Energie", "EUR")].result("sum") == Decimal(150)
    assert r.buckets[("Steuer", "EUR")].result("sum") == Decimal(100)
    assert totals_by_currency(r)["EUR"].result("sum") == Decimal(150)


def test_currencies_are_not_mixed():
    docs = [_doc(1, "2025-01-01", "EUR10"), _doc(2, "2025-01-01", "USD7")]
    totals = totals_by_currency(aggregate(docs, 1, "monetary", "none", NAMES))
    assert totals["EUR"].result("sum") == Decimal(10)
    assert totals["USD"].result("sum") == Decimal(7)


def test_avg_min_max_and_count():
    docs = [_doc(i, "2025-01-01", f"EUR{v}") for i, v in enumerate([10, 20, 40], start=1)]
    b = totals_by_currency(aggregate(docs, 1, "monetary", "none", NAMES))["EUR"]
    assert b.result("avg") == Decimal("23.33")
    assert b.result("min") == Decimal(10)
    assert b.result("max") == Decimal(40)
    assert b.result("count") == 3


def test_count_without_field_counts_every_document():
    docs = [_doc(1, "2025-01-01", None), _doc(2, "2025-02-01", None)]
    r = aggregate(docs, None, "integer", "none", NAMES)
    assert totals_by_currency(r)[None].result("count") == 2
    assert r.missing_ids == []


def test_format_value():
    assert format_value(Decimal("1234.5"), "EUR", "sum", "monetary") == "1,234.50 EUR"
    assert format_value(Decimal(7), None, "sum", "integer") == "7"
    assert format_value(3, None, "count", "monetary") == "3"


# --- tool -----------------------------------------------------------------------

DEFAULTS = {
    "field": "Betrag", "operation": "sum", "group_by": "none", "query": "", "tags": "",
    "correspondent": 0, "document_type": 0, "created_after": "", "created_before": "",
    "time_range": "", "custom_fields": "",
}


def _patched():
    client = patch("server.mcp_tools.client")
    cache = patch("server.mcp_tools.metadata_cache")
    settings = patch("server.mcp_tools.settings")
    return client, cache, settings


def _setup(mock_cache, mock_settings):
    mock_settings.public_url = "http://p"
    mock_settings.default_currency = "EUR"
    mock_cache.custom_fields = FIELDS
    mock_cache.refresh_if_needed = AsyncMock()
    mock_cache.get_correspondent_name.side_effect = lambda i: {1: "Stadtwerke", 2: "Telekom"}[i]
    mock_cache.get_document_type_name.side_effect = lambda i: "Rechnung"
    mock_cache.get_tag_path.side_effect = lambda i: {10: "Haus/Energie", 11: "Steuer"}[i]


@pytest.mark.asyncio
async def test_tool_pages_through_all_documents_and_passes_filters():
    from server.mcp_tools import aggregate_documents

    pages = [
        {"count": 5, "next": "p2", "results": [_doc(1, "2025-01-10", "EUR100.00"), _doc(2, "2025-02-10", "EUR50.25")]},
        {"count": 5, "next": "p3", "results": [_doc(3, "2025-03-10", "EUR10.00"), _doc(4, "2025-04-10", None)]},
        {"count": 5, "next": None, "results": [_doc(5, "2025-05-10", "EUR0.75")]},
    ]
    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_client.get_documents = AsyncMock(side_effect=pages)
        out = await aggregate_documents(**{
            **DEFAULTS, "tags": "10", "custom_fields": '["Bezugsjahr", "exact", 2025]',
        })

    calls = mock_client.get_documents.call_args_list
    assert [c.kwargs["params"]["page"] for c in calls] == [1, 2, 3]
    params = calls[0].kwargs["params"]
    assert params["tags__id__in"] == "10"
    assert '"Bezugsjahr"' in params["custom_field_query"]
    assert "custom_fields" in params["fields"]
    assert "**Total (sum): 161.00 EUR** over 4 document(s)" in out
    assert "Level:** document totals from custom field 'Betrag'" in out
    assert "1 matching document(s) have no usable value" in out
    assert "/documents/4/details" in out


@pytest.mark.asyncio
async def test_tool_group_by_month_table():
    from server.mcp_tools import aggregate_documents

    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_client.get_documents = AsyncMock(return_value={"count": 2, "next": None, "results": [
            _doc(1, "2025-01-10", "EUR39.95", corr=2), _doc(2, "2025-02-10", "EUR39.95", corr=2),
        ]})
        out = await aggregate_documents(**{**DEFAULTS, "correspondent": 2, "group_by": "month"})
    assert "| 2025-01 | 1 | 39.95 EUR |" in out
    assert "**Total (sum): 79.90 EUR**" in out
    assert "correspondent — Telekom" in out


@pytest.mark.asyncio
async def test_tool_rejects_too_many_documents():
    from server.mcp_tools import aggregate_documents

    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_client.get_documents = AsyncMock(return_value={"count": 5000, "next": "x", "results": []})
        with pytest.raises(ToolError, match="5000 documents"):
            await aggregate_documents(**DEFAULTS)


@pytest.mark.asyncio
@pytest.mark.parametrize(("field", "message"), [
    ("Zahlart", "type select and can't be summed"),
    ("Nope", "Unknown custom field 'Nope'"),
])
async def test_tool_rejects_non_numeric_or_unknown_field(field, message):
    from server.mcp_tools import aggregate_documents

    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_client.get_documents = AsyncMock()
        with pytest.raises(ToolError, match=message) as exc:
            await aggregate_documents(**{**DEFAULTS, "field": field})
    assert "Betrag, Bezugsjahr, Verbrauch" in str(exc.value)
    mock_client.get_documents.assert_not_called()


@pytest.mark.asyncio
async def test_tool_count_without_field():
    from server.mcp_tools import aggregate_documents

    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_client.get_documents = AsyncMock(return_value={"count": 3, "next": None, "results": [
            _doc(1, "2025-01-10", None), _doc(2, "2025-02-10", None), _doc(3, "2025-02-11", None),
        ]})
        out = await aggregate_documents(**{
            **DEFAULTS, "field": "", "operation": "count", "document_type": 1, "group_by": "month",
        })
    assert "**Total (count): 3** over 3 document(s)" in out
    assert "| month | documents |\n" in out
    assert "| 2025-02 | 2 |\n" in out
    assert "no usable value" not in out


@pytest.mark.asyncio
async def test_tool_sum_without_field_is_an_error():
    from server.mcp_tools import aggregate_documents

    with patch("server.mcp_tools.metadata_cache") as mock_cache:
        mock_cache.refresh_if_needed = AsyncMock()
        mock_cache.custom_fields = FIELDS
        with pytest.raises(ToolError, match="needs a numeric custom field"):
            await aggregate_documents(**{**DEFAULTS, "field": ""})


@pytest.mark.asyncio
async def test_tool_filters_match_metadata_search():
    """Both tools build the same Paperless filter params from the same arguments."""
    from server.mcp_tools import _build_document_filters

    with patch("server.mcp_tools.metadata_cache") as mock_cache:
        mock_cache.custom_fields = FIELDS
        f = _build_document_filters("strom", "10,11", 1, 1, "", "", "2025", '["Bezugsjahr", "exact", 2025]')
    assert f.params["created__date__gte"] == "2025-01-01"
    assert f.params["created__date__lte"] == "2025-12-31"
    assert f.params["correspondent__id"] == 1
    assert f.params["query"].startswith("(strom) OR notes.note:")


def test_values_without_currency_use_default_currency():
    docs = [_doc(1, "2025-01-01", "EUR10.00"), _doc(2, "2025-01-01", "747.83")]
    r = aggregate(docs, 1, "monetary", "none", NAMES, default_currency="EUR")
    totals = totals_by_currency(r)
    assert list(totals) == ["EUR"]
    assert totals["EUR"].result("sum") == Decimal("757.83")
    assert r.assumed_currency_ids == [2]
    # without a default, they stay apart
    totals = totals_by_currency(aggregate(docs, 1, "monetary", "none", NAMES))
    assert set(totals) == {"EUR", None}


@pytest.mark.asyncio
async def test_tool_notes_assumed_currency():
    from server.mcp_tools import aggregate_documents

    c, k, s = _patched()
    with c as mock_client, k as mock_cache, s as mock_settings:
        _setup(mock_cache, mock_settings)
        mock_settings.default_currency = "EUR"
        mock_client.get_documents = AsyncMock(return_value={"count": 2, "next": None, "results": [
            _doc(1, "2025-01-10", "EUR10.00"), _doc(2, "2025-02-10", "5.50"),
        ]})
        out = await aggregate_documents(**DEFAULTS)
    assert "**Total (sum): 15.50 EUR** over 2 document(s)" in out
    assert "1 value(s) had no currency code and were counted as EUR" in out
