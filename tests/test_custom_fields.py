import json
from unittest.mock import AsyncMock, patch

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from server.custom_fields import (
    CustomFieldQueryError,
    describe_custom_fields,
    parse_custom_field_query,
)

FIELDS = {
    1: {
        "name": "Betrag",
        "data_type": "monetary",
        "select_options": [],
        "document_count": 120,
    },
    2: {
        "name": "Bezugsjahr",
        "data_type": "integer",
        "select_options": [],
        "document_count": 80,
    },
    3: {
        "name": "Zahlart",
        "data_type": "select",
        "select_options": ["Lastschrift", "Überweisung"],
        "document_count": 30,
    },
    4: {
        "name": "Fällig",
        "data_type": "date",
        "select_options": [],
        "document_count": 5,
    },
}

DEFAULTS = {
    "query": "",
    "page_size": 5,
    "tags": "",
    "correspondent": 0,
    "document_type": 0,
    "created_after": "",
    "created_before": "",
    "time_range": "",
    "response_format": "detailed",
}


def test_valid_leaf_roundtrip():
    assert json.loads(
        parse_custom_field_query('["Bezugsjahr", "exact", 2025]', FIELDS)
    ) == ["Bezugsjahr", "exact", 2025]


def test_nested_and_or_not():
    q = '["AND", [["Bezugsjahr", "exact", 2025], ["OR", [["Betrag", "gt", 10], ["NOT", ["Zahlart", "exact", "Lastschrift"]]]]]]'
    assert parse_custom_field_query(q, FIELDS)


def test_field_by_id():
    assert parse_custom_field_query('[2, "gte", 2024]', FIELDS)


def test_unknown_field_lists_valid_names():
    with pytest.raises(CustomFieldQueryError) as e:
        parse_custom_field_query('["amount", "gt", 1]', FIELDS)
    assert '"Betrag"' in str(e.value) and '"Bezugsjahr"' in str(e.value)


def test_operator_checked_against_type():
    with pytest.raises(CustomFieldQueryError, match="not supported"):
        parse_custom_field_query('["Bezugsjahr", "icontains", "20"]', FIELDS)
    # monetary supports arithmetic
    assert parse_custom_field_query('["Betrag", "range", [10, 20]]', FIELDS)
    # relative dates for date fields
    assert parse_custom_field_query(
        '["Fällig", "range", ["today", "in 30 days"]]', FIELDS
    )


def test_select_option_labels_validated():
    with pytest.raises(CustomFieldQueryError, match="Options: Lastschrift"):
        parse_custom_field_query('["Zahlart", "exact", "Bar"]', FIELDS)
    assert parse_custom_field_query(
        '["Zahlart", "in", ["Lastschrift", "Überweisung"]]', FIELDS
    )


def test_invalid_json_and_shape():
    with pytest.raises(CustomFieldQueryError, match="valid JSON"):
        parse_custom_field_query("Bezugsjahr=2025", FIELDS)
    with pytest.raises(CustomFieldQueryError, match="three parts"):
        parse_custom_field_query('["Bezugsjahr", 2025]', FIELDS)
    with pytest.raises(CustomFieldQueryError):
        parse_custom_field_query('{"Bezugsjahr": 2025}', FIELDS)


def test_empty_is_empty():
    assert parse_custom_field_query("  ", FIELDS) == ""


def test_describe_table():
    rows = describe_custom_fields(FIELDS)
    text = "\n".join(rows)
    assert "| Betrag | monetary | 120 docs |" in text
    assert "Lastschrift, Überweisung" in text


@pytest.mark.asyncio
async def test_metadata_search_passes_custom_field_query():
    from server.mcp_tools import search_paperless_metadata

    with (
        patch("server.mcp_tools.client") as mock_client,
        patch("server.mcp_tools.metadata_cache") as mock_cache,
        patch("server.mcp_tools.settings") as mock_settings,
    ):
        mock_settings.public_url = "http://p"
        mock_cache.custom_fields = FIELDS
        mock_cache.refresh_if_needed = AsyncMock()
        mock_cache.get_custom_field_name.side_effect = lambda i: FIELDS[i]["name"]
        mock_cache.get_correspondent_name.return_value = "Stadtwerke"
        mock_client.get_documents = AsyncMock(
            return_value={
                "count": 12,
                "results": [
                    {
                        "id": 7,
                        "title": "Strom 2025",
                        "correspondent": 1,
                        "tags": [],
                        "created": "2025-12-01",
                        "content": "Abrechnung",
                        "custom_fields": [{"field": 1, "value": "EUR812.40"}],
                    }
                ],
            }
        )

        out = await search_paperless_metadata(
            **{
                **DEFAULTS,
                "custom_fields": '["Bezugsjahr", "exact", 2025]',
                "response_format": "concise",
            }
        )
        params = mock_client.get_documents.call_args.kwargs["params"]
        assert json.loads(params["custom_field_query"]) == ["Bezugsjahr", "exact", 2025]
        assert "EUR812.40" in out
        assert "1 of 12 matching" in out and "More documents match" in out
        assert "Abrechnung" not in out  # concise: no snippet


@pytest.mark.asyncio
async def test_metadata_search_rejects_unknown_field():
    from server.mcp_tools import search_paperless_metadata

    with patch("server.mcp_tools.metadata_cache") as mock_cache:
        mock_cache.custom_fields = FIELDS
        with pytest.raises(ToolError, match="Valid fields"):
            await search_paperless_metadata(
                **{**DEFAULTS, "custom_fields": '["Amount", "gt", 1]'}
            )


@pytest.mark.asyncio
async def test_semantic_search_restricts_to_filtered_ids():
    from server.mcp_tools import semantic_search_with_filters

    with (
        patch("server.mcp_tools.client") as mock_client,
        patch("server.mcp_tools.metadata_cache") as mock_cache,
        patch("server.mcp_tools.vector_store") as mock_vs,
    ):
        mock_cache.custom_fields = FIELDS
        mock_cache.refresh_if_needed = AsyncMock()
        mock_client.get_documents = AsyncMock(
            side_effect=[
                {"count": 3, "next": "p2", "results": [{"id": 1}, {"id": 2}]},
                {"count": 3, "next": None, "results": [{"id": 5}]},
            ]
        )
        mock_vs.search.return_value = {
            "documents": [],
            "metadatas": [],
            "distances": [],
        }
        await semantic_search_with_filters(
            query="Stromrechnung",
            n_results=5,
            time_range="",
            document_id=0,
            created_after="",
            created_before="",
            added_after="",
            added_before="",
            custom_fields='["Bezugsjahr", "exact", 2025]',
            response_format="detailed",
        )
        where = mock_vs.search.call_args.kwargs["where_filter"]
        assert where == {"document_id": {"$in": [1, 2, 5]}}


@pytest.mark.asyncio
async def test_semantic_search_too_many_filtered_docs():
    from server.mcp_tools import semantic_search_with_filters

    with (
        patch("server.mcp_tools.client") as mock_client,
        patch("server.mcp_tools.metadata_cache") as mock_cache,
        patch("server.mcp_tools.vector_store"),
    ):
        mock_cache.custom_fields = FIELDS
        mock_cache.refresh_if_needed = AsyncMock()
        mock_client.get_documents = AsyncMock(
            return_value={"count": 5000, "next": "x", "results": []}
        )
        with pytest.raises(ToolError, match="Narrow it"):
            await semantic_search_with_filters(
                query="x",
                n_results=5,
                time_range="",
                document_id=0,
                created_after="",
                created_before="",
                added_after="",
                added_before="",
                custom_fields='["Betrag", "exists", true]',
                response_format="detailed",
            )


@pytest.mark.asyncio
async def test_master_data_without_filter_lists_custom_fields():
    from server.mcp_tools import get_paperless_master_data

    with patch("server.mcp_tools.metadata_cache") as mock_cache:
        mock_cache.refresh_if_needed = AsyncMock()
        mock_cache.correspondents = {1: "A"}
        mock_cache.tags = {}
        mock_cache.document_types = {}
        mock_cache.custom_fields = FIELDS
        out = await get_paperless_master_data(
            filter="", time_range="", created_after="", created_before="", page_size=25
        )
        assert "Custom fields (4)" in out
        assert "| Bezugsjahr | integer | 80 docs |" in out
