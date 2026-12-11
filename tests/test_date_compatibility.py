"""Regression tests for unambiguous CRM date formats."""

from datetime import date

import pytest

from scripts.data_mapper import parse_date


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-11",
        "2026-12-11T14:30:00",
        "2026-12-11T14:30:00Z",
        "2026-12-11T14:30:00+05:30",
        "2026-12-11T23:59:59-08:00",
        "2026-12-11 14:30:00",
        "2026-12-11 14:30:00Z",
        "2026-12-11T14:30:00.123456Z",
        "2026-12-11T00:30:00+14:00",
    ],
)
def test_supported_iso_formats(value):
    assert parse_date(value) == date(2026, 12, 11)


@pytest.mark.parametrize(
    "value",
    [
        "11/12/2026",
        "12/11/2026",
        "20261211",
        "2026-02-30",
        "2026-02-30T12:00:00Z",
        "2026-12-11T25:00:00Z",
        "2026-12-11T12:60:00Z",
        "2026-12-11T12:00:60Z",
        "2026-12-11T12:00:00+05:99",
        "2026-12-11T12:00:00+25:00",
        "2026-12-11T",
        "2026-12-11INVALID",
        "1796999400",
    ],
)
def test_reject_invalid_or_ambiguous_formats(value):
    with pytest.raises(ValueError):
        parse_date(value)


def test_valid_leap_year():
    assert parse_date(
        "2028-02-29T10:00:00Z"
    ) == date(2028, 2, 29)


def test_missing_date():
    assert parse_date(None) is None
