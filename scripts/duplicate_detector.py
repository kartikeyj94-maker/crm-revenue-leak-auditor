"""Non-destructive CRM duplicate candidate detection."""

import re
from collections import defaultdict
from dataclasses import dataclass

from scripts.config_loader import AuditConfig
from scripts.domain_normalizer import normalize_domain
from scripts.models import (
    CompanyRecord,
    ContactRecord,
    RecordType,
)


@dataclass(frozen=True)
class DuplicateMember:
    record_id: str
    source_row: int | None


@dataclass(frozen=True)
class DuplicateGroup:
    record_type: RecordType
    matching_field: str
    matching_value: str
    members: tuple[DuplicateMember, ...]

    @property
    def record_count(self):
        return len(self.members)


def normalize_company_name(value):
    """Normalize names without removing meaningful words."""

    if value is None:
        return None

    normalized = " ".join(value.split()).casefold()

    return normalized or None


def normalize_email(value):
    """Normalize plausible email addresses for matching."""

    if value is None:
        return None

    normalized = value.strip().casefold()

    if not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        normalized,
    ):
        return None

    return normalized


def build_duplicate_groups(
    records,
    record_type,
    matching_field,
    normalizer,
):
    """Group records sharing the same normalized value."""

    index = defaultdict(list)

    for record in records:
        raw_value = getattr(record, matching_field)

        if raw_value is None:
            continue

        normalized = normalizer(raw_value)

        if not normalized:
            continue

        index[normalized].append(
            DuplicateMember(
                record_id=record.record_id,
                source_row=record.source_row,
            )
        )

    groups = []

    for value, members in sorted(index.items()):
        if len(members) < 2:
            continue

        if len({member.record_id for member in members}) < 2:
            continue

        ordered_members = sorted(
            members,
            key=lambda member: (
                member.record_id,
                member.source_row or 0,
            ),
        )

        groups.append(
            DuplicateGroup(
                record_type=record_type,
                matching_field=matching_field,
                matching_value=value,
                members=tuple(ordered_members),
            )
        )

    return groups


def detect_company_duplicates(
    records: list[CompanyRecord],
    config: AuditConfig,
):
    """Detect company duplicate candidates."""

    if not config.is_rule_enabled("duplicate_companies"):
        return []

    groups = []

    if config.duplicate_detection["company_name"]:
        groups.extend(
            build_duplicate_groups(
                records,
                RecordType.COMPANY,
                "company_name",
                normalize_company_name,
            )
        )

    if config.duplicate_detection["company_domain"]:
        groups.extend(
            build_duplicate_groups(
                records,
                RecordType.COMPANY,
                "domain",
                normalize_domain,
            )
        )

    return groups


def detect_contact_duplicates(
    records: list[ContactRecord],
    config: AuditConfig,
):
    """Detect contact duplicate candidates by email."""

    if not config.is_rule_enabled("duplicate_contacts"):
        return []

    if not config.duplicate_detection["contact_email"]:
        return []

    return build_duplicate_groups(
        records,
        RecordType.CONTACT,
        "email",
        normalize_email,
    )


def count_flagged_records(groups):
    """Count unique CRM record IDs across duplicate groups."""

    return len({
        (group.record_type, member.record_id)
        for group in groups
        for member in group.members
    })