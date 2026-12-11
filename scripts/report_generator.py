"""Generate actionable CRM audit reports."""

import csv
import json
import os
import tempfile
from collections import Counter
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from scripts.models import AuditResult, Severity
from scripts.revenue_risk import ExposureResult

SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
}

DISCLAIMER = (
    "Flagged opportunity value is not confirmed lost "
    "or recoverable revenue."
)


def sort_findings(findings):
    """Prioritise findings by severity and record."""

    return sorted(
        findings,
        key=lambda finding: (
            SEVERITY_ORDER[finding.severity],
            finding.record_type.value,
            finding.record_id,
            finding.rule_id,
            finding.source_row or 0,
        ),
    )


MARKDOWN_FINDING_LIMIT = 50
MARKDOWN_INGESTION_LIMIT = 50
MARKDOWN_LIMITATION_LIMIT = 25
MARKDOWN_EXCLUSION_LIMIT = 25


def assessment_limitations(audit):
    """Separate assessment limitations from ingestion corrections."""

    return {
        key: reason
        for key, reason in audit.rules_not_assessed.items()
        if not key.startswith((
            "company.ingestion_issue.",
            "contact.ingestion_issue.",
            "deal.ingestion_issue.",
        ))
    }


def append_truncation_notice(
    lines, total, limit, destination
):
    """Disclose omitted detail without changing audit totals."""

    if total > limit:
        lines.extend([
            "",
            (
                f"Showing {limit} of {total} entries. "
                f"{total - limit} additional entries "
                f"are available in {destination}."
            ),
        ])


def build_summary(audit, exposure):
    """Build a reusable audit summary."""

    severity_counts = Counter(
        finding.severity.value
        for finding in audit.findings
    )

    rule_counts = Counter(
        finding.rule_id
        for finding in audit.findings
    )

    flagged_records = {
        (finding.record_type, finding.record_id)
        for finding in audit.findings
    }

    return {
        "audit_date": audit.audit_date.isoformat(),
        "records_assessed": dict(audit.records_assessed),
        "total_records_assessed": sum(
            audit.records_assessed.values()
        ),
        "total_findings": len(audit.findings),
        "total_ingestion_remediations": len(
            audit.ingestion_remediations
        ),
        "total_remediation_actions": (
            len(audit.findings)
            + len(audit.ingestion_remediations)
        ),
        "unique_flagged_records": len(flagged_records),
        "findings_by_severity": {
            severity.value: severity_counts[severity.value]
            for severity in SEVERITY_ORDER
        },
        "findings_by_rule": dict(
            sorted(rule_counts.items())
        ),
        "rules_not_assessed": len(
            audit.rules_not_assessed
        ),
        "assessment_limitation_count": len(
            assessment_limitations(audit)
        ),
        "total_skipped_rows": audit.metrics.get(
            "total_skipped_rows", 0
        ),
        "flagged_deal_count": exposure.flagged_deal_count,
        "quantified_deal_count": exposure.quantified_deal_count,
        "flagged_value_by_currency": {
            currency: format(amount, "f")
            for currency, amount in sorted(
                exposure.flagged_value_by_currency.items()
            )
        },
        "excluded_deal_count": len(
            exposure.excluded_deals
        ),
        "default_currency_applied": exposure.default_currency_applied,
        "default_currency_record_count": (
            exposure.default_currency_record_count
        ),
        "disclaimer": DISCLAIMER,
    }


def json_default(value):
    """Preserve dates and exact decimal amounts."""

    if isinstance(value, Decimal):
        return format(value, "f")

    if isinstance(value, date):
        return value.isoformat()

    raise TypeError(
        f"Unsupported JSON type: {type(value).__name__}"
    )


def csv_safe(value):
    """Reduce spreadsheet formula injection risk."""

    if value is None:
        return ""

    if not isinstance(value, str):
        return value

    stripped = value.lstrip()

    if (
        stripped.startswith(("=", "+", "-", "@"))
        or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value

    return value


def markdown_safe(value):
    """Escape untrusted content in Markdown tables."""

    if value is None:
        return ""

    text = str(value)

    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    text = text.replace("|", "&#124;")
    text = text.replace("\r\n", " ")
    text = text.replace("\n", " ")
    text = text.replace("\r", " ")

    for character in ("\\", "`", "*", "_", "[", "]", "!"):
        text = text.replace(character, "\\" + character)

    return text


def generate_json(audit, exposure):
    """Generate structured machine-readable audit results."""

    payload = {
        "schema_version": 1,
        "summary": build_summary(audit, exposure),
        "findings": [
            asdict(finding)
            for finding in sort_findings(audit.findings)
        ],
        "ingestion_remediations": [
            asdict(item)
            for item in audit.ingestion_remediations
        ],
        "rules_not_assessed": audit.rules_not_assessed,
        "metrics": audit.metrics,
        "financial_exposure": asdict(exposure),
    }

    return json.dumps(
        payload,
        indent=2,
        ensure_ascii=False,
        default=json_default,
        allow_nan=False,
    ) + "\n"


def generate_csv(audit, output_path):
    """Write prioritised audit and ingestion remediation actions."""

    fields = [
        "severity",
        "rule_id",
        "record_type",
        "record_id",
        "source_row",
        "message",
        "evidence",
        "recommendation",
        "responsible_function",
        "action_type",
        "field_name",
    ]

    actions = []

    for finding in audit.findings:
        data = asdict(finding)
        data["action_type"] = "audit_finding"
        data["field_name"] = ""
        actions.append(data)

    for item in audit.ingestion_remediations:
        data = asdict(item)
        data["action_type"] = "ingestion_remediation"
        data["rule_id"] = ""
        data["evidence"] = (
            f"CSV row {item.source_row}; "
            f"field: {item.field_name}"
        )
        actions.append(data)

    actions.sort(
        key=lambda item: (
            SEVERITY_ORDER[item["severity"]],
            item["record_type"],
            item["record_id"] or "",
            item["rule_id"],
            item["source_row"] or 0,
            item["field_name"],
        )
    )

    with Path(output_path).open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fields,
        )

        writer.writeheader()

        for action in actions:
            writer.writerow({
                key: csv_safe(action.get(key))
                for key in fields
            })


def generate_markdown(audit, exposure):
    """Generate an executive-friendly audit report."""

    summary = build_summary(audit, exposure)

    lines = [
        "# CRM Revenue Leak Audit",
        "",
        f"**Audit date:** {summary['audit_date']}",
        "",
        "## Executive summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        (
            "| CRM records assessed | "
            f"{summary['total_records_assessed']} |"
        ),
        (
            "| Total audit findings | "
            f"{summary['total_findings']} |"
        ),
        (
            "| Unique flagged records | "
            f"{summary['unique_flagged_records']} |"
        ),
        (
            "| Ingestion corrections | "
            f"{summary['total_ingestion_remediations']} |"
        ),
        (
            "| Total remediation actions | "
            f"{summary['total_remediation_actions']} |"
        ),
        (
            "| Assessment limitations | "
            f"{summary['assessment_limitation_count']} |"
        ),
        (
            "| Skipped input rows | "
            f"{summary['total_skipped_rows']} |"
        ),
        "",
        "## Findings by severity",
        "",
        "| Severity | Findings |",
        "|---|---:|",
    ]

    for severity, count in (
        summary["findings_by_severity"].items()
    ):
        lines.append(
            f"| {severity.title()} | {count} |"
        )

    lines.extend([
        "",
        "## Findings by audit rule",
        "",
        "| Audit rule | Findings |",
        "|---|---:|",
    ])

    if summary["findings_by_rule"]:
        for rule, count in (
            summary["findings_by_rule"].items()
        ):
            label = rule.replace("_", " ").title()

            lines.append(
                f"| {markdown_safe(label)} | {count} |"
            )
    else:
        lines.append("| No findings | 0 |")

    lines.extend([
        "",
        "## Flagged opportunity value",
        "",
        "| Currency | Amount |",
        "|---|---:|",
    ])

    if exposure.flagged_value_by_currency:
        for currency, amount in sorted(
            exposure.flagged_value_by_currency.items()
        ):
            lines.append(
                f"| {markdown_safe(currency)} "
                f"| {amount:,f} |"
            )
    else:
        lines.append("| No quantified exposure | N/A |")

    if exposure.default_currency_applied is not None:
        lines.extend([
            "",
            (
                "Currency assumption: "
                f"{markdown_safe(exposure.default_currency_applied)} "
                "was applied to "
                f"{exposure.default_currency_record_count} deal records "
                "because the mapped currency column was absent."
            ),
            "",
            "Verify the configured currency against the source CRM.",
        ])

    lines.extend([
        "",
        (
            f"Pipeline-risk candidates: "
            f"{exposure.flagged_deal_count}"
        ),
        (
            f"Quantified opportunities: "
            f"{exposure.quantified_deal_count}"
        ),
        "",
        f"> {DISCLAIMER}",
        "",
        "## Prioritised remediation actions",
        "",
        "| Severity | Record | Issue | Action | Owner function |",
        "|---|---|---|---|---|",
    ])

    for finding in sort_findings(
        audit.findings
    )[:MARKDOWN_FINDING_LIMIT]:
        values = [
            finding.severity.value.title(),
            (
                f"{finding.record_type.value}: "
                f"{finding.record_id}"
            ),
            finding.message,
            finding.recommendation,
            finding.responsible_function,
        ]

        lines.append(
            "| "
            + " | ".join(
                markdown_safe(value)
                for value in values
            )
            + " |"
        )

    if not audit.findings:
        lines.append("| - | - | No findings | - | - |")

    append_truncation_notice(
        lines,
        len(audit.findings),
        MARKDOWN_FINDING_LIMIT,
        "remediation.csv and audit_results.json",
    )

    lines.extend([
        "",
        "## Ingestion remediation actions",
        "",
        "These corrections are separate from business audit findings.",
        "",
        (
            "| Priority | Record type | Record ID | CSV row | "
            "Field | Issue | Recommended action |"
        ),
        "|---|---|---|---:|---|---|---|",
    ])

    for item in sorted(
        audit.ingestion_remediations,
        key=lambda item: (
            SEVERITY_ORDER[item.severity],
            item.record_type.value,
            item.record_id or "",
            item.source_row,
            item.field_name,
        ),
    )[:MARKDOWN_INGESTION_LIMIT]:
        values = [
            item.severity.value.title(),
            item.record_type.value,
            item.record_id or "Not available",
            item.source_row,
            item.field_name,
            item.message,
            item.recommendation,
        ]

        lines.append(
            "| "
            + " | ".join(
                markdown_safe(value)
                for value in values
            )
            + " |"
        )

    if not audit.ingestion_remediations:
        lines.append("| - | - | - | - | - | None reported | - |")

    append_truncation_notice(
        lines,
        len(audit.ingestion_remediations),
        MARKDOWN_INGESTION_LIMIT,
        "remediation.csv and audit_results.json",
    )

    lines.extend([
        "",
        "## Assessment limitations",
        "",
        "| Check | Reason |",
        "|---|---|",
    ])

    limitations = assessment_limitations(audit)

    for check, reason in sorted(
        limitations.items()
    )[:MARKDOWN_LIMITATION_LIMIT]:
        lines.append(
            f"| {markdown_safe(check)} "
            f"| {markdown_safe(reason)} |"
        )

    if not limitations:
        lines.append("| None reported | - |")

    append_truncation_notice(
        lines,
        len(limitations),
        MARKDOWN_LIMITATION_LIMIT,
        "audit_results.json",
    )

    lines.extend([
        "",
        "## Excluded financial exposure",
        "",
        "| Deal ID | Exclusion reason |",
        "|---|---|",
    ])

    for deal_id, reason in sorted(
        exposure.excluded_deals.items()
    )[:MARKDOWN_EXCLUSION_LIMIT]:
        lines.append(
            f"| {markdown_safe(deal_id)} "
            f"| {markdown_safe(reason)} |"
        )

    if not exposure.excluded_deals:
        lines.append("| None | - |")

    append_truncation_notice(
        lines,
        len(exposure.excluded_deals),
        MARKDOWN_EXCLUSION_LIMIT,
        "audit_results.json",
    )

    lines.extend([
        "",
        "## Methodology",
        "",
        ("Financial exposure candidates are identified "
        "by missing ownership, stale or missing activity, "
        "or missing next steps."),
        "",
        ("Only open deals with unambiguous IDs and valid "
        "amounts and currencies are quantified. "
        "CRM hygiene findings alone do not qualify."),
        "",
        (
            "This audit applies configurable deterministic rules "
            "to supplied CRM exports."
        ),
        "",
        (
            "Results depend on export completeness, field mappings "
            "and deal-stage configuration."
        ),
        "",
        "Duplicate candidates require human verification.",
        "",
        "No source CRM records are modified.",
        "",
    ])

    return "\n".join(lines)


def write_reports(
    audit: AuditResult,
    exposure: ExposureResult,
    output_dir,
):
    """Stage private reports and publish a complete report set."""

    directory = Path(output_dir)

    if directory.is_symlink() or directory.exists():
        raise FileExistsError(
            f"Output directory already exists: {directory}. "
            "Choose a new output directory."
        )

    directory.parent.mkdir(parents=True, exist_ok=True)

    lock = directory.parent / f".{directory.name}.audit.lock"

    try:
        descriptor = os.open(
            lock,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError as error:
        raise FileExistsError(
            f"Audit output is locked: {lock}. "
            "Another audit may be running or a previous audit "
            "may have terminated unexpectedly. "
            "Choose a new output directory, or remove the lock "
            "only after confirming no audit is using it."
        ) from error

    filenames = {
        "markdown": "audit_report.md",
        "csv": "remediation.csv",
        "json": "audit_results.json",
    }

    try:
        os.close(descriptor)

        if directory.exists() or directory.is_symlink():
            raise FileExistsError(
                f"Output directory already exists: {directory}"
            )

        with tempfile.TemporaryDirectory(
            prefix=f".{directory.name}.staging-",
            dir=directory.parent,
        ) as staging_path:
            staging = Path(staging_path)

            staged = {
                name: staging / filename
                for name, filename in filenames.items()
            }

            staged["markdown"].write_text(
                generate_markdown(audit, exposure),
                encoding="utf-8",
            )

            generate_csv(audit, staged["csv"])

            staged["json"].write_text(
                generate_json(audit, exposure),
                encoding="utf-8",
            )

            for report in staged.values():
                report.chmod(0o600)

            if directory.exists() or directory.is_symlink():
                raise FileExistsError(
                    f"Output directory already exists: {directory}"
                )

            staging.rename(directory)

    finally:
        lock.unlink()

    return {
        name: directory / filename
        for name, filename in filenames.items()
    }
