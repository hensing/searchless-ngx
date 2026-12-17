"""Custom-field filters via paperless-ngx's own `custom_field_query`.

The LLM passes a JSON expression, which is validated against the cached field
names and forwarded unchanged to `GET /api/documents/?custom_field_query=...`.
Filtering stays deterministic and server-side, in paperless, rather than being
rebuilt on top of Chroma metadata.

Grammar (paperless docs/api.md):
  leaf:   [field_name_or_id, operator, value]
  group:  ["AND" | "OR", [expr, expr, ...]]
  negate: ["NOT", expr]
"""
import json
from typing import Any

OPERATORS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "string": ("exact", "in", "isnull", "exists", "icontains", "istartswith", "iendswith"),
    "longtext": ("exact", "in", "isnull", "exists", "icontains", "istartswith", "iendswith"),
    "url": ("exact", "in", "isnull", "exists", "icontains", "istartswith", "iendswith"),
    "date": ("exact", "in", "isnull", "exists", "gt", "gte", "lt", "lte", "range"),
    "boolean": ("exact", "in", "isnull", "exists"),
    "integer": ("exact", "in", "isnull", "exists", "gt", "gte", "lt", "lte", "range"),
    "float": ("exact", "in", "isnull", "exists", "gt", "gte", "lt", "lte", "range"),
    "monetary": ("exact", "in", "isnull", "exists", "icontains", "istartswith",
                 "iendswith", "gt", "gte", "lt", "lte", "range"),
    "documentlink": ("exact", "in", "isnull", "exists", "contains"),
    "select": ("exact", "in", "isnull", "exists"),
}

EXAMPLES = (
    'Examples: ["Bezugsjahr", "exact", 2025] · '
    '["Betrag", "gte", 100] · '
    '["AND", [["Bezugsjahr", "exact", 2025], ["Betrag", "gt", 0]]] · '
    '["Fälligkeit", "range", ["today", "in 30 days"]]'
)


class CustomFieldQueryError(ValueError):
    pass


def _validate(expr: Any, fields: dict[str, dict[str, Any]], ids: dict[int, dict[str, Any]]) -> None:
    if not isinstance(expr, list) or not expr:
        raise CustomFieldQueryError(f"Each expression must be a non-empty JSON list. {EXAMPLES}")

    head = expr[0]
    if isinstance(head, str) and head.upper() in ("AND", "OR"):
        if len(expr) != 2 or not isinstance(expr[1], list) or not expr[1]:
            raise CustomFieldQueryError(f'"{head}" needs a list of expressions: ["{head}", [expr, ...]].')
        for sub in expr[1]:
            _validate(sub, fields, ids)
        return
    if isinstance(head, str) and head.upper() == "NOT":
        if len(expr) != 2:
            raise CustomFieldQueryError('"NOT" takes exactly one expression: ["NOT", expr].')
        _validate(expr[1], fields, ids)
        return

    if len(expr) != 3:
        raise CustomFieldQueryError(
            f"A condition has exactly three parts [field, operator, value], got {json.dumps(expr, ensure_ascii=False)}. {EXAMPLES}"
        )
    field, op, value = expr
    info = ids.get(field) if isinstance(field, int) else fields.get(field)
    if info is None:
        valid = ", ".join(f'"{n}"' for n in sorted(fields, key=str.lower)) or "(none defined)"
        raise CustomFieldQueryError(
            f"Unknown custom field {json.dumps(field, ensure_ascii=False)}. Field names are case sensitive. "
            f"Valid fields: {valid}."
        )
    allowed = OPERATORS_BY_TYPE.get(info["data_type"])
    if allowed and op not in allowed:
        raise CustomFieldQueryError(
            f'Operator "{op}" is not supported for field "{info["name"]}" ({info["data_type"]}). '
            f"Allowed: {', '.join(allowed)}."
        )
    if info["data_type"] == "select" and info.get("select_options"):
        values = value if isinstance(value, list) else [value]
        bad = [v for v in values if isinstance(v, str) and v not in info["select_options"]]
        if op in ("exact", "in") and bad:
            raise CustomFieldQueryError(
                f'Unknown option(s) {bad} for select field "{info["name"]}". '
                f"Options: {', '.join(info['select_options'])}."
            )


def parse_custom_field_query(raw: str, custom_fields: dict[int, dict[str, Any]]) -> str:
    """Validate a custom_field_query JSON string; return it normalised for the API.

    Raises CustomFieldQueryError with an LLM-actionable message.
    """
    raw = (raw or "").strip()
    if not raw:
        return ""
    try:
        expr = json.loads(raw)
    except json.JSONDecodeError as e:
        raise CustomFieldQueryError(f"custom_fields must be valid JSON ({e.msg}). {EXAMPLES}") from e
    by_name = {cf["name"]: cf for cf in custom_fields.values()}
    _validate(expr, by_name, custom_fields)
    return json.dumps(expr, ensure_ascii=False)


def describe_custom_fields(custom_fields: dict[int, dict[str, Any]]) -> list[str]:
    """Markdown table rows describing the available custom fields."""
    rows = [
        "| Field | Type | Used by | Operators | Select options |",
        "|-------|------|---------|-----------|----------------|",
    ]
    for cf in sorted(custom_fields.values(), key=lambda c: c["name"].lower()):
        ops = ", ".join(OPERATORS_BY_TYPE.get(cf["data_type"], ()))
        count = cf.get("document_count")
        opts = ", ".join(cf.get("select_options") or []) or "—"
        rows.append(
            f"| {cf['name']} | {cf['data_type']} | {count if count is not None else '?'} docs | {ops} | {opts} |"
        )
    return rows
