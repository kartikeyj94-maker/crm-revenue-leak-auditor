"""Tests for non-destructive CRM duplicate detection."""

from dataclasses import replace
from pathlib import Path

import pytest

from scripts.config_loader import load_config
from scripts.data_mapper import ingest_csv, load_mapping
from scripts.duplicate_detector import (
    build_duplicate_groups,
    count_flagged_records,
    detect_company_duplicates,
    detect_contact_duplicates,
    normalize_company_name,
    normalize_email,
)
from scripts.models import (
    CompanyRecord,
    ContactRecord,
    RecordType,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config():
    return load_config(ROOT / "config/audit_rules.yaml")


@pytest.fixture
def companies():
    return [
        CompanyRecord(
            record_id="C001",
            company_name="Acme Technologies",
            domain="acme.com",
            source_row=2,
        ),
        CompanyRecord(
            record_id="C002",
            company_name="ACME TECHNOLOGIES",
            domain="www.acme.com",
            source_row=3,
        ),
        CompanyRecord(
            record_id="C003",
            company_name="BrightTech",
            domain="brighttech.com",
            source_row=4,
        ),
    ]


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("ACME", "acme"),
        ("  Acme   Technologies  ", "acme technologies"),
        ("Straße", "strasse"),
    ],
)
def test_company_name_normalisation(value, expected):
    assert normalize_company_name(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("invalid", None),
        ("alex@", None),
        ("alex@example", None),
        ("alex@@example.com", None),
        ("alex smith@example.com", None),
        ("Alex@Example.COM", "alex@example.com"),
        (" alex@example.com ", "alex@example.com"),
    ],
)
def test_email_normalisation(value, expected):
    assert normalize_email(value) == expected


def test_company_duplicates_by_name_and_domain(
    companies, config
):
    groups = detect_company_duplicates(companies, config)

    assert len(groups) == 2

    assert {
        group.matching_field for group in groups
    } == {"company_name", "domain"}

    assert count_flagged_records(groups) == 2


def test_duplicate_group_members(companies, config):
    groups = detect_company_duplicates(companies, config)

    for group in groups:
        assert group.record_count == 2

        assert [
            member.record_id for member in group.members
        ] == ["C001", "C002"]

        assert [
            member.source_row for member in group.members
        ] == [2, 3]


def test_company_records_remain_unchanged(
    companies, config
):
    original = tuple(companies)

    detect_company_duplicates(companies, config)

    assert tuple(companies) == original
    assert len(companies) == 3


def test_no_company_duplicates(config):
    records = [
        CompanyRecord(
            record_id="C001",
            company_name="Acme",
            domain="acme.com",
        ),
        CompanyRecord(
            record_id="C002",
            company_name="Beta",
            domain="beta.com",
        ),
    ]

    assert detect_company_duplicates(records, config) == []


def test_empty_company_records(config):
    assert detect_company_duplicates([], config) == []


def test_missing_company_values_not_matched(config):
    records = [
        CompanyRecord(record_id="C001"),
        CompanyRecord(record_id="C002"),
    ]

    assert detect_company_duplicates(records, config) == []


def test_blank_company_names_not_matched(config):
    records = [
        CompanyRecord(
            record_id="C001",
            company_name="   ",
        ),
        CompanyRecord(
            record_id="C002",
            company_name="",
        ),
    ]

    assert detect_company_duplicates(records, config) == []


def test_invalid_domains_not_matched(config):
    records = [
        CompanyRecord(
            record_id="C001",
            company_name="Acme",
            domain="bad..com",
        ),
        CompanyRecord(
            record_id="C002",
            company_name="Beta",
            domain="bad..com",
        ),
    ]

    assert detect_company_duplicates(records, config) == []


def test_same_record_id_not_company_duplicate(config):
    records = [
        CompanyRecord(
            record_id="C001",
            company_name="Acme",
        ),
        CompanyRecord(
            record_id="C001",
            company_name="Acme",
        ),
    ]

    assert detect_company_duplicates(records, config) == []


def test_company_duplicate_rule_disabled(
    companies, config
):
    disabled = replace(
        config,
        rules={
            **config.rules,
            "duplicate_companies": False,
        },
    )

    assert detect_company_duplicates(
        companies, disabled
    ) == []


def test_company_name_matching_disabled(
    companies, config
):
    updated = replace(
        config,
        duplicate_detection={
            **config.duplicate_detection,
            "company_name": False,
        },
    )

    groups = detect_company_duplicates(companies, updated)

    assert len(groups) == 1
    assert groups[0].matching_field == "domain"


def test_company_domain_matching_disabled(
    companies, config
):
    updated = replace(
        config,
        duplicate_detection={
            **config.duplicate_detection,
            "company_domain": False,
        },
    )

    groups = detect_company_duplicates(companies, updated)

    assert len(groups) == 1
    assert groups[0].matching_field == "company_name"


def test_contact_duplicates(config):
    records = [
        ContactRecord(
            record_id="CT001",
            email="Alex@example.com",
            source_row=2,
        ),
        ContactRecord(
            record_id="CT002",
            email=" alex@EXAMPLE.COM ",
            source_row=3,
        ),
        ContactRecord(
            record_id="CT003",
            email="sam@example.com",
            source_row=4,
        ),
    ]

    groups = detect_contact_duplicates(records, config)

    assert len(groups) == 1
    assert groups[0].record_type == RecordType.CONTACT
    assert groups[0].matching_field == "email"
    assert groups[0].matching_value == "alex@example.com"
    assert groups[0].record_count == 2
    assert count_flagged_records(groups) == 2


def test_missing_contact_emails_not_matched(config):
    records = [
        ContactRecord(record_id="CT001"),
        ContactRecord(record_id="CT002"),
    ]

    assert detect_contact_duplicates(records, config) == []


def test_invalid_contact_emails_not_matched(config):
    records = [
        ContactRecord(
            record_id="CT001",
            email="invalid",
        ),
        ContactRecord(
            record_id="CT002",
            email="invalid",
        ),
    ]

    assert detect_contact_duplicates(records, config) == []


def test_contact_duplicate_rule_disabled(config):
    disabled = replace(
        config,
        rules={
            **config.rules,
            "duplicate_contacts": False,
        },
    )

    records = [
        ContactRecord(
            record_id="CT001",
            email="alex@example.com",
        ),
        ContactRecord(
            record_id="CT002",
            email="alex@example.com",
        ),
    ]

    assert detect_contact_duplicates(
        records, disabled
    ) == []


def test_contact_email_matching_disabled(config):
    updated = replace(
        config,
        duplicate_detection={
            **config.duplicate_detection,
            "contact_email": False,
        },
    )

    assert detect_contact_duplicates([], updated) == []


def test_empty_contact_records(config):
    assert detect_contact_duplicates([], config) == []


def test_three_matching_companies(config):
    records = [
        CompanyRecord(
            record_id=f"C00{i}",
            company_name="Acme",
        )
        for i in range(1, 4)
    ]

    groups = detect_company_duplicates(records, config)

    assert len(groups) == 1
    assert groups[0].record_count == 3
    assert count_flagged_records(groups) == 3


def test_deterministic_group_order(companies, config):
    forward = detect_company_duplicates(companies, config)

    backward = detect_company_duplicates(
        list(reversed(companies)),
        config,
    )

    assert forward == backward


def test_empty_duplicate_count():
    assert count_flagged_records([]) == 0


def test_overlapping_evidence_not_double_counted(config):
    records = [
        CompanyRecord(
            record_id="C001",
            company_name="Acme",
            domain="acme.com",
        ),
        CompanyRecord(
            record_id="C002",
            company_name="Acme",
            domain="beta.com",
        ),
        CompanyRecord(
            record_id="C003",
            company_name="Beta",
            domain="beta.com",
        ),
    ]

    groups = detect_company_duplicates(records, config)

    assert len(groups) == 2
    assert count_flagged_records(groups) == 3


def test_record_types_counted_separately(config):
    companies = [
        CompanyRecord(
            record_id="001",
            company_name="Acme",
        ),
        CompanyRecord(
            record_id="002",
            company_name="Acme",
        ),
    ]

    contacts = [
        ContactRecord(
            record_id="001",
            email="alex@example.com",
        ),
        ContactRecord(
            record_id="002",
            email="alex@example.com",
        ),
    ]

    groups = (
        detect_company_duplicates(companies, config)
        + detect_contact_duplicates(contacts, config)
    )

    assert count_flagged_records(groups) == 4


def test_generic_group_builder(companies):
    groups = build_duplicate_groups(
        companies,
        RecordType.COMPANY,
        "company_name",
        normalize_company_name,
    )

    assert len(groups) == 1
    assert groups[0].matching_value == "acme technologies"


def test_end_to_end_example_duplicate_audit(config):
    mapping = load_mapping(
        ROOT / "config/hubspot_mapping.yaml"
    )

    result = ingest_csv(
        ROOT / "examples/hubspot_companies.csv",
        RecordType.COMPANY,
        mapping,
        config,
    )

    groups = detect_company_duplicates(
        result.records,
        config,
    )

    assert len(result.records) == 10
    assert len(groups) == 4
    assert count_flagged_records(groups) == 4

    flagged = {
        member.record_id
        for group in groups
        for member in group.members
    }

    assert flagged == {
        "C001",
        "C002",
        "C008",
        "C009",
    }