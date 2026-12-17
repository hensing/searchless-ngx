"""Deterministic aggregation of custom-field values over whole documents.

The agent should never add numbers up itself: totals from result cards stop at the
page size and are exposed to arithmetic slips. This module does the arithmetic in
code, with Decimal so cent amounts add up exactly, and keeps currencies apart.

Pure functions only (no I/O), so they are easy to test.
"""
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

NUMERIC_TYPES = ("monetary", "float", "integer")
OPERATIONS = ("sum", "count", "avg", "min", "max")
GROUP_BY = ("none", "year", "quarter", "month", "correspondent", "document_type", "tag")

# Paperless stores monetary values as "<ISO currency><amount>", e.g. "EUR123.45";
# the currency prefix is optional ("123.45" uses the instance default currency).
_MONETARY = re.compile(r"^\s*([A-Za-z]{3})?\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_amount(value, data_type: str) -> tuple[str | None, Decimal] | None:
    """Return (currency or None, amount), or None if the value is missing or unparseable."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if data_type == "monetary":
        if isinstance(value, (int, float)):
            return None, Decimal(str(value))
        m = _MONETARY.match(str(value))
        if not m:
            return None
        currency = m.group(1).upper() if m.group(1) else None
        return currency, Decimal(m.group(2))
    try:
        return None, Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


@dataclass
class Bucket:
    """Values of one group and one currency."""
    values: list[Decimal] = field(default_factory=list)
    doc_ids: list[int] = field(default_factory=list)

    def result(self, operation: str) -> Decimal | int:
        if operation == "count":
            return len(self.doc_ids)
        if operation == "sum":
            return sum(self.values, Decimal(0))
        if operation == "avg":
            return (sum(self.values, Decimal(0)) / len(self.values)).quantize(Decimal("0.01"))
        if operation == "min":
            return min(self.values)
        return max(self.values)


@dataclass
class AggregateResult:
    # (group label, currency) -> Bucket; insertion order is the display order
    buckets: dict[tuple[str, str | None], Bucket]
    included_ids: list[int]
    missing_ids: list[int]
    multi_tag: bool = False
    # Monetary values stored without a currency code, counted as the default currency
    assumed_currency_ids: list[int] = field(default_factory=list)


def _quarter(month: int) -> int:
    return (month - 1) // 3 + 1


def group_labels(doc: dict, group_by: str, names: dict[str, Callable[[int], str]]) -> list[str]:
    """Group label(s) for one document. A document with several tags gets one per tag."""
    created = str(doc.get("created") or "")[:10]
    year, month = created[:4], created[5:7]
    if group_by == "none":
        return ["all"]
    if group_by == "year":
        return [year or "unknown date"]
    if group_by == "quarter":
        return [f"{year}-Q{_quarter(int(month))}" if month.isdigit() else "unknown date"]
    if group_by == "month":
        return [created[:7] if month.isdigit() else "unknown date"]
    if group_by == "correspondent":
        cid = doc.get("correspondent")
        return [names["correspondent"](cid) if cid else "no correspondent"]
    if group_by == "document_type":
        tid = doc.get("document_type")
        return [names["document_type"](tid) if tid else "no document type"]
    if group_by == "tag":
        tags = doc.get("tags") or []
        return [names["tag"](t) for t in tags] or ["no tag"]
    raise ValueError(f"unknown group_by '{group_by}'")


def aggregate(
    docs: Iterable[dict],
    field_id: int | None,
    data_type: str,
    group_by: str,
    names: dict[str, Callable[[int], str]],
    default_currency: str | None = None,
) -> AggregateResult:
    """Group documents and collect their field values.

    With field_id None, every document counts (operation "count" without a field).
    Documents where the field is missing or unparseable are reported, not dropped silently.
    Paperless shows a monetary value without a currency code in the instance's default
    currency; pass default_currency to count such values as that currency (they are listed).
    """
    buckets: dict[tuple[str, str | None], Bucket] = {}
    included: list[int] = []
    missing: list[int] = []
    multi_tag = False
    assumed: list[int] = []

    for doc in docs:
        doc_id = doc.get("id")
        if field_id is None:
            parsed = (None, Decimal(0))
        else:
            raw = next(
                (cf.get("value") for cf in doc.get("custom_fields") or [] if cf.get("field") == field_id),
                None,
            )
            parsed = parse_amount(raw, data_type)
        if parsed is None:
            missing.append(doc_id)
            continue
        currency, amount = parsed
        if currency is None and data_type == "monetary" and default_currency:
            currency = default_currency
            assumed.append(doc_id)
        labels = group_labels(doc, group_by, names)
        if len(labels) > 1:
            multi_tag = True
        for label in labels:
            b = buckets.setdefault((label, currency), Bucket())
            b.values.append(amount)
            b.doc_ids.append(doc_id)
        included.append(doc_id)

    if group_by in ("year", "quarter", "month"):
        buckets = dict(sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")))
    return AggregateResult(buckets, included, missing, multi_tag, assumed)


def totals_by_currency(result: AggregateResult) -> dict[str | None, Bucket]:
    """Overall bucket per currency, counting each document once (even with multi-tag groups)."""
    seen: set[tuple[int, str | None]] = set()
    totals: dict[str | None, Bucket] = {}
    for (_, currency), bucket in result.buckets.items():
        for doc_id, value in zip(bucket.doc_ids, bucket.values, strict=True):
            if (doc_id, currency) in seen:
                continue
            seen.add((doc_id, currency))
            t = totals.setdefault(currency, Bucket())
            t.values.append(value)
            t.doc_ids.append(doc_id)
    return totals


def format_value(value: Decimal | int, currency: str | None, operation: str, data_type: str) -> str:
    """Money with two decimals and its currency; counts and integers as plain numbers."""
    if operation == "count":
        return str(value)
    if data_type == "monetary" or operation == "avg":
        text = f"{Decimal(value):,.2f}"
    else:
        text = f"{value:,}"
    return f"{text} {currency}" if currency else text
