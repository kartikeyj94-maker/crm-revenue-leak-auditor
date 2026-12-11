"""Configurable CRM CSV ingestion and canonical record mapping."""

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from scripts.config_loader import (
    VALID_FIELDS,
    AuditConfig,
    ConfigError,
    UniqueKeyLoader,
    validate_keys,
)
from scripts.models import (
    CompanyRecord,
    ContactRecord,
    DealRecord,
    RecordType,
)


class MappingError(ValueError):
    """Raised when CRM field mapping is invalid."""


class IngestionError(ValueError):
    """Raised when a CSV cannot be safely processed."""


CRMRecord = CompanyRecord | ContactRecord | DealRecord


@dataclass(frozen=True)
class IngestionIssue:
    source_row: int
    record_id: str | None
    field_name: str
    message: str


@dataclass
class IngestionResult:
    record_type: RecordType
    records: list[CRMRecord] = field(default_factory=list)
    issues: list[IngestionIssue] = field(default_factory=list)
    available_fields: set[str] = field(default_factory=set)
    unavailable_fields: set[str] = field(default_factory=set)
    total_rows: int = 0
    default_currency_applied: str | None = None
    default_currency_record_count: int = 0


@dataclass(frozen=True)
class FieldMapping:
    source: str
    mappings: dict[str, dict[str, str]]


def load_mapping(path):
    """Load and validate a CRM field mapping."""

    try:
        with Path(path).open(encoding="utf-8") as file:
            data = yaml.load(file, Loader=UniqueKeyLoader)

        validate_keys(
            data,
            {"version", "source", "company", "contact", "deal"},
            "field mapping",
        )

    except (OSError, UnicodeError, yaml.YAMLError, ConfigError) as exc:
        raise MappingError(str(exc)) from exc

    if type(data["version"]) is not int or data["version"] != 1:
        raise MappingError("Unsupported mapping version")

    source = data["source"]

    if not isinstance(source, str) or not source.strip():
        raise MappingError("Mapping source must be a non-empty string")

    mappings = {}

    for record_type in RecordType:
        mapping = data[record_type.value]

        if not isinstance(mapping, dict):
            raise MappingError(
                f"{record_type.value} mapping must be a dictionary"
            )

        if "record_id" not in mapping:
            raise MappingError(
                f"{record_type.value} mapping requires record_id"
            )

        seen_headers = set()
        normalized_mapping = {}

        for canonical, header in mapping.items():
            if canonical not in VALID_FIELDS[record_type.value]:
                raise MappingError(
                    f"Unsupported canonical field: {canonical}"
                )

            if not isinstance(header, str) or not header.strip():
                raise MappingError(
                    f"Invalid CSV header for {canonical}"
                )

            header = header.strip()

            if header in seen_headers:
                raise MappingError(
                    f"Duplicate mapped CSV header: {header}"
                )

            seen_headers.add(header)
            normalized_mapping[canonical] = header

        mappings[record_type.value] = normalized_mapping

    return FieldMapping(
        source=source.strip(),
        mappings=mappings,
    )


def clean_text(value):
    """Normalise whitespace while preserving missing values."""

    if value is None:
        return None

    value = value.strip()

    return value or None


def parse_amount(value):
    """Parse non-negative decimal monetary values."""

    if value is None:
        return None

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("Invalid monetary amount")

    return Decimal(value)


def parse_date(value):
    """Parse ISO dates and timestamps using the source calendar date."""
    from datetime import datetime

    if value is None:
        return None

    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value)

    timestamp_pattern = (
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]"
        r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
        r"(?:\.[0-9]{1,6})?"
        r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
    )

    if re.fullmatch(timestamp_pattern, value):
        return datetime.fromisoformat(value).date()

    raise ValueError(
        "Expected YYYY-MM-DD or an ISO timestamp"
    )


def parse_currency(value):
    """Validate the format of a currency code."""

    if value is None:
        return None

    value = value.upper()

    if not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("Expected a three-letter currency code")

    return value


def convert_field(field_name, value):
    """Convert CSV strings into canonical Python types."""

    if field_name == "amount":
        return parse_amount(value)

    if field_name in {"last_activity_date", "close_date"}:
        return parse_date(value)

    if field_name == "currency":
        return parse_currency(value)

    return value


def build_record(record_type, values, config):
    """Construct the appropriate canonical CRM record."""

    if record_type == RecordType.COMPANY:
        return CompanyRecord(**values)

    if record_type == RecordType.CONTACT:
        return ContactRecord(**values)

    values["status"] = config.get_deal_status(
        values.get("stage")
    )

    return DealRecord(**values)


def ingest_csv(
    path,
    record_type: RecordType,
    mapping: FieldMapping,
    config: AuditConfig,
):
    """Read a CRM CSV without modifying the source file."""

    record_type = RecordType(record_type)

    result = IngestionResult(record_type=record_type)

    field_mapping = mapping.mappings[record_type.value]
    seen_ids = set()

    try:
        with Path(path).open(
            encoding="utf-8-sig",
            newline="",
        ) as file:
            reader = csv.reader(file, strict=True)

            raw_headers = next(reader, None)

            if not raw_headers:
                raise IngestionError("CSV has no headers")

            headers = [
                header.strip()
                for header in raw_headers
            ]

            if any(not header for header in headers):
                raise IngestionError("CSV contains an empty header")

            if len(headers) != len(set(headers)):
                raise IngestionError("CSV contains duplicate headers")


            if field_mapping["record_id"] not in headers:
                raise IngestionError(
                    "CSV is missing the mapped record ID column"
                )

            result.available_fields = {
                canonical
                for canonical, header in field_mapping.items()
                if header in headers
            }

            result.unavailable_fields = (
                set(VALID_FIELDS[record_type.value])
                - result.available_fields
            )

            use_default_currency = (
                record_type == RecordType.DEAL
                and "currency" in field_mapping
                and "currency" not in result.available_fields
                and config.default_currency is not None
            )

            while True:
                source_row = reader.line_num + 1

                try:
                    raw_row = next(reader)

                except StopIteration:
                    break

                if not raw_row:
                    continue

                result.total_rows += 1

                row = dict(zip(headers, raw_row, strict=False))

                record_id = clean_text(
                    row.get(field_mapping["record_id"])
                )

                if record_id is not None:
                    if record_id in seen_ids:
                        result.issues.append(
                            IngestionIssue(
                                source_row=source_row,
                                record_id=record_id,
                                field_name="record_id",
                                message="Duplicate record ID",
                            )
                        )

                    seen_ids.add(record_id)

                if len(raw_row) != len(headers):
                    result.issues.append(
                        IngestionIssue(
                            source_row=source_row,
                            record_id=record_id,
                            field_name="row",
                            message="Incorrect number of CSV columns",
                        )
                    )
                    continue

                if record_id is None:
                    result.issues.append(
                        IngestionIssue(
                            source_row=source_row,
                            record_id=None,
                            field_name="record_id",
                            message="Missing record ID",
                        )
                    )
                    continue


                values = {
                    "record_id": record_id,
                    "source_row": source_row,
                }

                for canonical, header in field_mapping.items():
                    if canonical == "record_id":
                        continue

                    if canonical not in result.available_fields:
                        continue

                    raw_value = clean_text(row.get(header))

                    try:
                        values[canonical] = convert_field(
                            canonical,
                            raw_value,
                        )

                    except ValueError as exc:
                        values[canonical] = None

                        result.issues.append(
                            IngestionIssue(
                                source_row=source_row,
                                record_id=record_id,
                                field_name=canonical,
                                message=str(exc),
                            )
                        )

                if use_default_currency:
                    values["currency"] = config.default_currency
                    result.default_currency_applied = (
                        config.default_currency
                    )
                    result.default_currency_record_count += 1

                result.records.append(
                    build_record(
                        record_type,
                        values,
                        config,
                    )
                )

    except (OSError, UnicodeError, csv.Error) as exc:
        raise IngestionError(
            f"Unable to read CRM CSV: {exc}"
        ) from exc

    return result