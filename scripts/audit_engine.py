"""Unified orchestration for the CRM Revenue Leak Auditor."""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from scripts.audit_rules import run_audit_rules
from scripts.config_loader import AuditConfig
from scripts.data_mapper import (
    FieldMapping,
    IngestionResult,
    ingest_csv,
)
from scripts.duplicate_detector import (
    detect_company_duplicates,
    detect_contact_duplicates,
)
from scripts.ingestion_remediation import (
    build_ingestion_remediations,
)
from scripts.models import (
    AuditFinding,
    AuditResult,
    RecordType,
    Severity,
)
from scripts.revenue_risk import (
    ExposureResult,
    calculate_revenue_exposure,
)


@dataclass
class AuditRun:
    audit: AuditResult
    exposure: ExposureResult
    ingestions: dict = field(default_factory=dict)


def add_duplicate_findings(ingestion, config, audit):
    """Convert duplicate evidence into actionable findings."""

    record_type = ingestion.record_type

    if record_type == RecordType.COMPANY:
        rule_id = "duplicate_companies"

        criteria = [
            field_name
            for option, field_name in [
                ("company_name", "company_name"),
                ("company_domain", "domain"),
            ]
            if config.duplicate_detection[option]
        ]

        detector = detect_company_duplicates

    elif record_type == RecordType.CONTACT:
        rule_id = "duplicate_contacts"
        criteria = ["email"]
        detector = detect_contact_duplicates

    else:
        return

    if not config.is_rule_enabled(rule_id):
        return

    available = set(criteria) & ingestion.available_fields

    for field_name in sorted(
        set(criteria) - ingestion.available_fields
    ):
        audit.rules_not_assessed[
            f"{record_type.value}.{rule_id}.{field_name}"
        ] = "Matching column is unavailable"

    if not available:
        return

    groups = detector(ingestion.records, config)

    grouped_members = {}

    for group in groups:
        if group.matching_field not in available:
            continue

        sample_members = group.members[:6]

        for member in group.members:
            key = (
                member.record_id,
                member.source_row,
            )

            counterparts = [
                candidate
                for candidate in sample_members
                if candidate != member
            ][:5]

            references = ", ".join(
                (
                    f"{candidate.record_id} "
                    f"(CSV row {candidate.source_row})"
                    if candidate.source_row is not None
                    else candidate.record_id
                )
                for candidate in counterparts
            )

            additional = (
                group.record_count - 1 - len(counterparts)
            )

            if additional > 0:
                references += f"; +{additional} more"

            grouped_members.setdefault(
                key, {}
            )[group.matching_field] = references

    for key, fields in sorted(
        grouped_members.items(),
        key=lambda item: (
            item[0][0],
            item[0][1] or 0,
        ),
    ):
        record_id, source_row = key

        evidence = "; ".join(
            f"{field}: {references}"
            for field, references in sorted(fields.items())
        )

        audit.findings.append(
            AuditFinding(
                rule_id=rule_id,
                record_type=record_type,
                record_id=record_id,
                severity=Severity.MEDIUM,
                message="Potential duplicate CRM record",
                recommendation=(
                    "Review matching records before merging"
                ),
                evidence=f"Matching fields and counterparts: {evidence}",
                responsible_function="Revenue Operations",
                source_row=source_row,
            )
        )


def add_ingestion_metrics(ingestion, audit):
    """Expose ingestion limitations in the audit results."""

    prefix = ingestion.record_type.value

    audit.metrics[f"{prefix}_input_rows"] = (
        ingestion.total_rows
    )

    audit.metrics[f"{prefix}_records_ingested"] = (
        len(ingestion.records)
    )

    audit.metrics[f"{prefix}_ingestion_issues"] = (
        len(ingestion.issues)
    )

    audit.metrics[f"{prefix}_skipped_rows"] = (
        ingestion.total_rows - len(ingestion.records)
    )

    for index, issue in enumerate(
        ingestion.issues, start=1
    ):
        key = f"{prefix}.ingestion_issue.{index}"

        audit.rules_not_assessed[key] = (
            f"CSV row {issue.source_row}; "
            f"field: {issue.field_name}; "
            f"{issue.message}"
        )


def merge_audit_results(target, source):
    """Consolidate results from different CRM objects."""

    target.findings.extend(source.findings)

    target.records_assessed.update(
        source.records_assessed
    )

    target.rules_not_assessed.update(
        source.rules_not_assessed
    )

    target.metrics.update(source.metrics)


def run_full_audit(
    datasets: dict[RecordType, str | Path],
    mapping: FieldMapping,
    config: AuditConfig,
    audit_date: date,
):
    """Execute the complete non-destructive CRM audit."""

    if not datasets:
        raise ValueError(
            "At least one CRM dataset is required"
        )

    audit = AuditResult(audit_date=audit_date)

    ingestions: dict[
        RecordType, IngestionResult
    ] = {}

    deals = []

    for record_type in RecordType:
        if record_type not in datasets:
            audit.rules_not_assessed[
                f"{record_type.value}.dataset"
            ] = "Dataset was not supplied"
            continue

        ingestion = ingest_csv(
            datasets[record_type],
            record_type,
            mapping,
            config,
        )

        ingestions[record_type] = ingestion

        mapped_fields = mapping.mappings[record_type.value]

        for field_name, header in sorted(mapped_fields.items()):
            if field_name not in ingestion.available_fields:
                reason = (
                    f"Mapped CSV column '{header}' is absent. "
                    "Verify the field mapping or export this column."
                )

                audit.rules_not_assessed[
                    f"{record_type.value}.missing_column.{field_name}"
                ] = reason

        result = run_audit_rules(
            ingestion,
            config,
            audit_date,
        )

        merge_audit_results(audit, result)

        add_duplicate_findings(
            ingestion,
            config,
            audit,
        )

        add_ingestion_metrics(
            ingestion,
            audit,
        )

        audit.ingestion_remediations.extend(
            build_ingestion_remediations(ingestion)
        )

        if record_type == RecordType.DEAL:
            deals = ingestion.records

    deal_ingestion = ingestions.get(RecordType.DEAL)

    ambiguous_source_ids = set()

    if deal_ingestion is not None:
        ambiguous_source_ids = {
            issue.record_id
            for issue in deal_ingestion.issues
            if issue.field_name == "record_id"
            and issue.message == "Duplicate record ID"
            and issue.record_id is not None
        }

    exposure = calculate_revenue_exposure(
        deals,
        audit.findings,
        ambiguous_source_ids=ambiguous_source_ids,
    )

    if deal_ingestion is not None:
        exposure.default_currency_applied = (
            deal_ingestion.default_currency_applied
        )
        exposure.default_currency_record_count = (
            deal_ingestion.default_currency_record_count
        )

    audit.flagged_value_by_currency.update(
        exposure.flagged_value_by_currency
    )

    audit.metrics["total_input_rows"] = sum(
        item.total_rows
        for item in ingestions.values()
    )

    audit.metrics["total_ingestion_issues"] = sum(
        len(item.issues)
        for item in ingestions.values()
    )

    audit.metrics["total_skipped_rows"] = sum(
        item.total_rows - len(item.records)
        for item in ingestions.values()
    )

    audit.metrics["unique_flagged_records"] = len({
        (finding.record_type, finding.record_id)
        for finding in audit.findings
    })

    return AuditRun(
        audit=audit,
        exposure=exposure,
        ingestions=ingestions,
    )
