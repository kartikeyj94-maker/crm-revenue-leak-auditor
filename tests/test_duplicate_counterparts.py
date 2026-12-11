"""Regression tests for actionable duplicate evidence."""

from datetime import date
from pathlib import Path

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType

ROOT = Path(__file__).resolve().parents[1]


def audit_companies(tmp_path, rows):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID,Company name,Company Domain Name,"
        "Company owner\n" + rows,
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        date(2026, 12, 11),
    )

    return [
        finding
        for finding in run.audit.findings
        if finding.rule_id == "duplicate_companies"
    ]


def test_counterpart_ids_and_source_rows(tmp_path):
    findings = audit_companies(
        tmp_path,
        "C001,Alpha,alpha.example,Alex\n"
        "C002,Alpha,alpha.example,Sam\n",
    )

    assert len(findings) == 2

    first, second = findings

    assert "C002 (CSV row 3)" in first.evidence
    assert "C001 (CSV row 2)" in second.evidence

    assert "C001 (CSV row 2)" not in first.evidence
    assert "C002 (CSV row 3)" not in second.evidence


def test_matching_fields_remain_consolidated(tmp_path):
    findings = audit_companies(
        tmp_path,
        "C001,Alpha,alpha.example,Alex\n"
        "C002,Alpha,alpha.example,Sam\n",
    )

    assert len(findings) == 2

    for finding in findings:
        assert "company_name:" in finding.evidence
        assert "domain:" in finding.evidence


def test_distinct_matching_groups(tmp_path):
    findings = audit_companies(
        tmp_path,
        "C001,Alpha,alpha.example,Alex\n"
        "C002,Alpha,beta.example,Sam\n"
        "C003,Gamma,alpha.example,Alex\n",
    )

    assert len(findings) == 3

    first = findings[0]

    assert "company_name: C002 (CSV row 3)" in first.evidence
    assert "domain: C003 (CSV row 4)" in first.evidence


def test_large_group_evidence_is_bounded(tmp_path):
    rows = "".join(
        f"C{i:03},Alpha,alpha.example,Alex\n"
        for i in range(1, 101)
    )

    findings = audit_companies(tmp_path, rows)

    assert len(findings) == 100

    for finding in findings:
        assert "+94 more" in finding.evidence
        assert finding.evidence.count("(CSV row ") == 10

        own_reference = (
            f"{finding.record_id} "
            f"(CSV row {finding.source_row})"
        )

        assert own_reference not in finding.evidence


def test_contact_counterpart_evidence(tmp_path):
    path = tmp_path / "contacts.csv"

    path.write_text(
        "Record ID,First Name,Last Name,Email,Contact owner\n"
        "P001,Alice,Smith,alice@example.com,Alex\n"
        "P002,Alice,Smith,alice@example.com,Sam\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.CONTACT: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        date(2026, 12, 11),
    )

    findings = [
        finding
        for finding in run.audit.findings
        if finding.rule_id == "duplicate_contacts"
    ]

    assert len(findings) == 2
    assert "email: P002 (CSV row 3)" in findings[0].evidence
    assert "email: P001 (CSV row 2)" in findings[1].evidence
