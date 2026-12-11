"""Tests for customer-facing CRM audit reports."""

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_rules import run_audit_rules
from scripts.config_loader import load_config
from scripts.data_mapper import ingest_csv, load_mapping
from scripts.models import (
    AuditFinding,
    AuditResult,
    RecordType,
    Severity,
)
from scripts.report_generator import (
    DISCLAIMER,
    build_summary,
    csv_safe,
    generate_csv,
    generate_json,
    generate_markdown,
    json_default,
    markdown_safe,
    sort_findings,
    write_reports,
)
from scripts.revenue_risk import (
    ExposureResult,
    calculate_revenue_exposure,
)

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


def make_finding(
    record_id="D001",
    severity=Severity.HIGH,
    record_type=RecordType.DEAL,
    rule_id="stale_deals",
    source_row=2,
):
    return AuditFinding(
        rule_id=rule_id,
        record_type=record_type,
        record_id=record_id,
        severity=severity,
        message="Open opportunity requires review",
        recommendation="Re-engage the customer",
        evidence="45 inactive days",
        responsible_function="Sales",
        source_row=source_row,
    )


@pytest.fixture
def audit():
    return AuditResult(
        audit_date=AUDIT_DATE,
        findings=[
            make_finding(),
            make_finding(
                record_id="C001",
                severity=Severity.MEDIUM,
                record_type=RecordType.COMPANY,
                rule_id="invalid_domains",
            ),
        ],
        records_assessed={
            "company": 10,
            "deal": 12,
        },
        rules_not_assessed={
            "deal.stale_deals.5": "Missing activity date",
        },
    )


@pytest.fixture
def exposure():
    return ExposureResult(
        flagged_value_by_currency={
            "USD": Decimal("25000.25"),
            "EUR": Decimal("15000.50"),
        },
        flagged_deal_count=4,
        quantified_deal_count=3,
        excluded_deals={
            "D011": "Missing monetary amount",
        },
        quantified_deal_ids=[
            "D001",
            "D003",
            "D006",
        ],
    )


def test_severity_sorting():
    findings = [
        make_finding(severity=Severity.LOW),
        make_finding(severity=Severity.HIGH),
        make_finding(severity=Severity.MEDIUM),
        make_finding(severity=Severity.CRITICAL),
    ]

    ordered = sort_findings(findings)

    assert [item.severity for item in ordered] == [
        Severity.CRITICAL,
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
    ]


def test_empty_sorting():
    assert sort_findings([]) == []


def test_deterministic_sorting():
    findings = [
        make_finding(record_id="D003"),
        make_finding(record_id="D001"),
        make_finding(record_id="D002"),
    ]

    forward = sort_findings(findings)

    backward = sort_findings(
        list(reversed(findings))
    )

    assert forward == backward


def test_sorting_does_not_modify_input():
    findings = [
        make_finding(record_id="D002"),
        make_finding(record_id="D001"),
    ]

    original = list(findings)

    sort_findings(findings)

    assert findings == original


def test_summary_record_counts(audit, exposure):
    summary = build_summary(audit, exposure)

    assert summary["total_records_assessed"] == 22
    assert summary["total_findings"] == 2
    assert summary["unique_flagged_records"] == 2


def test_summary_severity_counts(audit, exposure):
    summary = build_summary(audit, exposure)

    assert summary["findings_by_severity"] == {
        "critical": 0,
        "high": 1,
        "medium": 1,
        "low": 0,
    }


def test_summary_rule_counts(audit, exposure):
    summary = build_summary(audit, exposure)

    assert summary["findings_by_rule"] == {
        "invalid_domains": 1,
        "stale_deals": 1,
    }


def test_summary_financial_values(audit, exposure):
    summary = build_summary(audit, exposure)

    assert summary["flagged_value_by_currency"] == {
        "EUR": "15000.50",
        "USD": "25000.25",
    }

    assert summary["flagged_deal_count"] == 4
    assert summary["quantified_deal_count"] == 3
    assert summary["excluded_deal_count"] == 1


def test_summary_limitations(audit, exposure):
    summary = build_summary(audit, exposure)

    assert summary["rules_not_assessed"] == 1
    assert summary["disclaimer"] == DISCLAIMER


def test_unique_flagged_records(audit, exposure):
    audit.findings.extend([
        make_finding(rule_id="missing_next_steps"),
        make_finding(rule_id="missing_ownership"),
    ])

    summary = build_summary(audit, exposure)

    assert summary["total_findings"] == 4
    assert summary["unique_flagged_records"] == 2


def test_record_types_counted_separately(exposure):
    audit = AuditResult(
        audit_date=AUDIT_DATE,
        findings=[
            make_finding(
                record_id="001",
                record_type=RecordType.COMPANY,
            ),
            make_finding(
                record_id="001",
                record_type=RecordType.DEAL,
            ),
        ],
    )

    summary = build_summary(audit, exposure)

    assert summary["unique_flagged_records"] == 2


def test_empty_summary():
    audit = AuditResult(audit_date=AUDIT_DATE)

    summary = build_summary(
        audit,
        ExposureResult(),
    )

    assert summary["total_findings"] == 0
    assert summary["total_records_assessed"] == 0
    assert summary["flagged_value_by_currency"] == {}


def test_decimal_serialisation():
    assert json_default(
        Decimal("123456789.12345")
    ) == "123456789.12345"


def test_date_serialisation():
    assert json_default(AUDIT_DATE) == "2026-12-11"


def test_unsupported_json_type():
    with pytest.raises(TypeError):
        json_default(object())


@pytest.mark.parametrize(
    "value",
    [
        "=SUM(1,2)",
        "+123",
        "-123",
        "@SUM(1,2)",
        "  =SUM(1,2)",
        "\tformula",
        "\rformula",
        "\nformula",
    ],
)
def test_csv_formula_mitigation(value):
    assert csv_safe(value) == "'" + value


@pytest.mark.parametrize(
    "value",
    [
        "Acme Technologies",
        "C001",
        "user@example.com",
        "",
        "Sales Operations",
    ],
)
def test_safe_csv_values_preserved(value):
    assert csv_safe(value) == value


def test_csv_none_value():
    assert csv_safe(None) == ""


def test_csv_numeric_value():
    assert csv_safe(123) == 123


def test_markdown_none_value():
    assert markdown_safe(None) == ""


def test_markdown_html_escaping():
    result = markdown_safe("<script>alert(1)</script>")

    assert "<script>" not in result
    assert "&lt;script&gt;" in result


def test_markdown_ampersand_escaping():
    assert markdown_safe("A&B") == "A&amp;B"


def test_markdown_table_escaping():
    result = markdown_safe("Acme | Beta")

    assert "|" not in result
    assert "&#124;" in result


@pytest.mark.parametrize(
    "value",
    [
        "Line one\nLine two",
        "Line one\rLine two",
        "Line one\r\nLine two",
    ],
)
def test_markdown_line_break_escaping(value):
    assert markdown_safe(value) == "Line one Line two"


@pytest.mark.parametrize(
    "character",
    ["`", "*", "_", "[", "]", "!", "\\"],
)
def test_markdown_special_character_escaping(character):
    assert markdown_safe(character) == "\\" + character


def test_json_report_schema(audit, exposure):
    payload = json.loads(
        generate_json(audit, exposure)
    )

    assert payload["schema_version"] == 1
    assert payload["summary"]["audit_date"] == "2026-12-11"
    assert len(payload["findings"]) == 2


def test_json_preserves_decimal_precision(audit, exposure):
    payload = json.loads(
        generate_json(audit, exposure)
    )

    assert payload["financial_exposure"][
        "flagged_value_by_currency"
    ]["USD"] == "25000.25"


def test_json_preserves_limitations(audit, exposure):
    payload = json.loads(
        generate_json(audit, exposure)
    )

    assert payload["rules_not_assessed"] == (
        audit.rules_not_assessed
    )


def test_json_rejects_non_finite_metrics(audit, exposure):
    audit.metrics["invalid"] = float("nan")

    with pytest.raises(ValueError):
        generate_json(audit, exposure)


def test_json_findings_are_prioritised(audit, exposure):
    payload = json.loads(
        generate_json(audit, exposure)
    )

    assert payload["findings"][0]["severity"] == "high"
    assert payload["findings"][1]["severity"] == "medium"


def test_csv_report(audit, tmp_path):
    path = tmp_path / "remediation.csv"

    generate_csv(audit, path)

    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 2
    assert rows[0]["severity"] == "high"
    assert rows[0]["record_id"] == "D001"
    assert rows[0]["source_row"] == "2"
    assert rows[0]["responsible_function"] == "Sales"


def test_empty_csv_report(tmp_path):
    path = tmp_path / "remediation.csv"

    generate_csv(
        AuditResult(audit_date=AUDIT_DATE),
        path,
    )

    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        rows = list(reader)

    assert rows == []
    assert "record_id" in reader.fieldnames


def test_csv_untrusted_record_id(tmp_path):
    audit = AuditResult(
        audit_date=AUDIT_DATE,
        findings=[
            make_finding(record_id="=1+1"),
        ],
    )

    path = tmp_path / "remediation.csv"

    generate_csv(audit, path)

    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    assert rows[0]["record_id"] == "'=1+1"


def test_markdown_report_sections(audit, exposure):
    report = generate_markdown(audit, exposure)

    for section in [
        "# CRM Revenue Leak Audit",
        "## Executive summary",
        "## Findings by severity",
        "## Findings by audit rule",
        "## Flagged opportunity value",
        "## Prioritised remediation actions",
        "## Assessment limitations",
        "## Excluded financial exposure",
        "## Methodology",
    ]:
        assert section in report


def test_markdown_financial_totals(audit, exposure):
    report = generate_markdown(audit, exposure)

    assert "| USD | 25,000.25 |" in report
    assert "| EUR | 15,000.50 |" in report
    assert DISCLAIMER in report


def test_markdown_empty_report():
    report = generate_markdown(
        AuditResult(audit_date=AUDIT_DATE),
        ExposureResult(),
    )

    assert "No findings" in report
    assert "No quantified exposure" in report
    assert "None reported" in report


def test_markdown_untrusted_record_id():
    audit = AuditResult(
        audit_date=AUDIT_DATE,
        findings=[
            make_finding(
                record_id="D001|<script>",
            ),
        ],
    )

    report = generate_markdown(
        audit,
        ExposureResult(),
    )

    assert "<script>" not in report
    assert "D001&#124;&lt;script&gt;" in report


def test_write_all_reports(audit, exposure, tmp_path):
    directory = tmp_path / "nested" / "reports"

    paths = write_reports(
        audit,
        exposure,
        directory,
    )

    assert set(paths) == {
        "markdown",
        "csv",
        "json",
    }

    for path in paths.values():
        assert path.exists()
        assert path.stat().st_size > 0


def test_consistent_output(audit, exposure, tmp_path):
    first = write_reports(
        audit,
        exposure,
        tmp_path / "first",
    )

    second = write_reports(
        audit,
        exposure,
        tmp_path / "second",
    )

    for name in first:
        assert first[name].read_bytes() == (
            second[name].read_bytes()
        )


def test_end_to_end_reporting(tmp_path):
    config = load_config(
        ROOT / "config/audit_rules.yaml"
    )

    mapping = load_mapping(
        ROOT / "config/hubspot_mapping.yaml"
    )

    combined = AuditResult(audit_date=AUDIT_DATE)

    datasets = [
        (RecordType.COMPANY, "hubspot_companies.csv"),
        (RecordType.CONTACT, "hubspot_contacts.csv"),
        (RecordType.DEAL, "hubspot_deals.csv"),
    ]

    deals = []

    for record_type, filename in datasets:
        ingestion = ingest_csv(
            ROOT / "examples" / filename,
            record_type,
            mapping,
            config,
        )

        result = run_audit_rules(
            ingestion,
            config,
            AUDIT_DATE,
        )

        combined.findings.extend(result.findings)

        combined.records_assessed.update(
            result.records_assessed
        )

        combined.rules_not_assessed.update(
            result.rules_not_assessed
        )

        if record_type == RecordType.DEAL:
            deals = ingestion.records

    exposure = calculate_revenue_exposure(
        deals,
        combined.findings,
    )

    paths = write_reports(
        combined,
        exposure,
        tmp_path / "audit",
    )

    payload = json.loads(
        paths["json"].read_text(encoding="utf-8")
    )

    summary = payload["summary"]

    assert summary["total_records_assessed"] == 30
    assert summary["total_findings"] == 14
    assert summary["unique_flagged_records"] == 11

    assert summary["findings_by_severity"] == {
        "critical": 0,
        "high": 9,
        "medium": 5,
        "low": 0,
    }

    assert summary["flagged_value_by_currency"] == {
        "EUR": "15000",
        "USD": "37000",
    }

    assert summary["rules_not_assessed"] == 4

    with paths["csv"].open(
        encoding="utf-8",
        newline="",
    ) as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 14


def test_financial_eligibility_methodology(audit, exposure):
    report = generate_markdown(audit, exposure)

    assert "Pipeline-risk candidates: 4" in report
    assert "Quantified opportunities: 3" in report
    assert "CRM hygiene findings alone do not qualify." in report
    assert "missing ownership" in report
    assert "stale or missing activity" in report
    assert "missing next steps" in report
    assert DISCLAIMER in report


@pytest.mark.parametrize(
    "function_name",
    ["generate_markdown", "generate_csv", "generate_json"],
)
def test_failed_report_generation_is_retryable(
    audit, exposure, tmp_path, monkeypatch, function_name
):
    from scripts import report_generator

    directory = tmp_path / "reports"

    def simulate_failure(*args, **kwargs):
        raise OSError("Simulated report generation failure")

    with monkeypatch.context() as patch:
        patch.setattr(
            report_generator,
            function_name,
            simulate_failure,
        )

        with pytest.raises(
            OSError, match="Simulated report generation failure"
        ):
            write_reports(audit, exposure, directory)

    assert not directory.exists()
    assert list(tmp_path.iterdir()) == []

    paths = write_reports(audit, exposure, directory)

    assert len(paths) == 3
    assert all(path.is_file() for path in paths.values())


def test_reports_are_private(audit, exposure, tmp_path):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX permissions required")

    directory = tmp_path / "reports"

    paths = write_reports(audit, exposure, directory)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700

    for path in paths.values():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_direct_writer_prevents_overwrites(
    audit, exposure, tmp_path
):
    directory = tmp_path / "reports"

    paths = write_reports(audit, exposure, directory)

    before = {
        name: path.read_bytes()
        for name, path in paths.items()
    }

    with pytest.raises(FileExistsError):
        write_reports(audit, exposure, directory)

    after = {
        name: path.read_bytes()
        for name, path in paths.items()
    }

    assert before == after


def test_existing_empty_directory_preserved(
    audit, exposure, tmp_path
):
    directory = tmp_path / "reports"
    directory.mkdir()

    with pytest.raises(FileExistsError):
        write_reports(audit, exposure, directory)

    assert directory.is_dir()
    assert list(directory.iterdir()) == []


def test_successful_publication_cleans_staging(
    audit, exposure, tmp_path
):
    directory = tmp_path / "reports"

    write_reports(audit, exposure, directory)

    assert list(tmp_path.iterdir()) == [directory]
    assert len(list(directory.iterdir())) == 3


def test_existing_lock_is_preserved(
    audit, exposure, tmp_path
):
    directory = tmp_path / "reports"
    lock = tmp_path / ".reports.audit.lock"

    lock.write_text(
        "Another audit owns this lock",
        encoding="utf-8",
    )

    with pytest.raises(
        FileExistsError, match="Audit output is locked"
    ) as error:
        write_reports(audit, exposure, directory)

    assert str(lock) in str(error.value)
    assert "Choose a new output directory" in str(error.value)
    assert "only after confirming" in str(error.value)

    assert not directory.exists()

    assert lock.read_text(
        encoding="utf-8"
    ) == "Another audit owns this lock"

    assert list(tmp_path.iterdir()) == [lock]

    lock.unlink()

    paths = write_reports(audit, exposure, directory)

    assert all(path.is_file() for path in paths.values())
    assert not lock.exists()


def test_destination_created_during_lock_acquisition(
    audit, exposure, tmp_path, monkeypatch
):
    from scripts import report_generator

    directory = tmp_path / "reports"
    original_open = report_generator.os.open

    def competing_publication(path, flags, *args, **kwargs):
        if Path(path).name == ".reports.audit.lock":
            directory.mkdir()
            (directory / "customer.txt").write_text(
                "Preserve customer data",
                encoding="utf-8",
            )

        return original_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(
            report_generator.os,
            "open",
            competing_publication,
        )

        with pytest.raises(
            FileExistsError,
            match="Output directory already exists",
        ):
            write_reports(audit, exposure, directory)

    assert (directory / "customer.txt").read_text(
        encoding="utf-8"
    ) == "Preserve customer data"

    assert list(tmp_path.iterdir()) == [directory]
    assert len(list(directory.iterdir())) == 1


def test_destination_created_before_publication(
    audit, exposure, tmp_path, monkeypatch
):
    from scripts import report_generator

    directory = tmp_path / "reports"
    original_generate_json = report_generator.generate_json

    def competing_publication(*args, **kwargs):
        result = original_generate_json(*args, **kwargs)

        directory.mkdir()
        (directory / "customer.txt").write_text(
            "Preserve customer data",
            encoding="utf-8",
        )

        return result

    monkeypatch.setattr(
        report_generator,
        "generate_json",
        competing_publication,
    )

    with pytest.raises(
        FileExistsError,
        match="Output directory already exists",
    ):
        write_reports(audit, exposure, directory)

    assert (directory / "customer.txt").read_text(
        encoding="utf-8"
    ) == "Preserve customer data"

    assert list(tmp_path.iterdir()) == [directory]
    assert len(list(directory.iterdir())) == 1
