from datetime import datetime

import pytest

from server.time_ranges import resolve_time_range

TODAY = datetime(2026, 12, 17)


@pytest.mark.parametrize("expr,expected", [
    ("2024", ("2024-01-01", "2024-12-31")),
    ("2023-2024", ("2023-01-01", "2024-12-31")),
    ("Q1 2024", ("2024-01-01", "2024-03-31")),
    ("q4/2025", ("2025-10-01", "2025-12-31")),
    ("2024-Q2", ("2024-04-01", "2024-06-30")),
    ("3. Quartal 2025", ("2025-07-01", "2025-09-30")),
    ("März 2025", ("2025-03-01", "2025-03-31")),
    ("february 2024", ("2024-02-01", "2024-02-29")),
    ("2025-11", ("2025-11-01", "2025-11-30")),
    ("02/2026", ("2026-02-01", "2026-02-28")),
    ("letzte 6 Monate", ("2026-06-17", "2026-12-17")),
    ("last 30 days", ("2026-11-17", "2026-12-17")),
    ("past 2 years", ("2024-12-17", "2026-12-17")),
    ("seit Januar", ("2026-01-01", "2026-12-17")),
    ("since 2023", ("2023-01-01", "2026-12-17")),
    ("seit März 2025", ("2025-03-01", "2026-12-17")),
    ("this quarter", ("2026-10-01", "2026-12-17")),
    ("last quarter", ("2026-07-01", "2026-09-30")),
    ("vorjahr", ("2025-01-01", "2025-12-31")),
    ("letzten Monat", ("2026-11-01", "2026-11-30")),
])
def test_resolves(expr, expected):
    assert resolve_time_range(expr, TODAY) == expected


def test_since_month_in_future_means_last_year():
    assert resolve_time_range("seit Dezember", datetime(2026, 3, 1)) == ("2025-12-01", "2026-03-01")


def test_since_free_date_uses_dateparser():
    after, before = resolve_time_range("seit 15.03.2024", TODAY)
    assert (after, before) == ("2024-03-15", "2026-12-17")


def test_unknown():
    assert resolve_time_range("whenever", TODAY) == ("", "")
