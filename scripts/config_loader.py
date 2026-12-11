"""Load and validate CRM audit configuration."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from scripts.models import DealStatus


class ConfigError(ValueError):
    """Raised when audit configuration is invalid."""


class UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate keys."""


def construct_unique_mapping(loader, node):
    mapping = {}

    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)

        if not isinstance(key, str):
            raise ConfigError(
                "Configuration keys must be strings"
            )

        if key in mapping:
            raise ConfigError(
                f"Duplicate configuration key: {key}"
            )

        mapping[key] = loader.construct_object(value_node)

    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    construct_unique_mapping,
)


VALID_RULES = frozenset({
    "duplicate_companies",
    "duplicate_contacts",
    "missing_ownership",
    "missing_required_fields",
    "invalid_domains",
    "stale_deals",
    "missing_next_steps",
})


VALID_FIELDS = {
    "company": frozenset({
        "record_id",
        "company_name",
        "domain",
        "owner",
    }),
    "contact": frozenset({
        "record_id",
        "first_name",
        "last_name",
        "email",
        "company_id",
        "owner",
    }),
    "deal": frozenset({
        "record_id",
        "deal_name",
        "company_id",
        "owner",
        "stage",
        "amount",
        "currency",
        "last_activity_date",
        "close_date",
        "next_step",
    }),
}


DUPLICATE_OPTIONS = frozenset({
    "company_name",
    "company_domain",
    "contact_email",
})


@dataclass(frozen=True)
class AuditConfig:
    version: int
    stale_threshold_days: int
    required_fields: dict[str, tuple[str, ...]]
    rules: dict[str, bool]
    stage_mapping: dict[str, DealStatus]
    duplicate_detection: dict[str, bool]
    default_currency: str | None = None

    def get_deal_status(self, stage):
        if not isinstance(stage, str):
            return DealStatus.UNKNOWN

        return self.stage_mapping.get(
            stage.strip().casefold(),
            DealStatus.UNKNOWN,
        )

    def is_rule_enabled(self, rule_id):
        if rule_id not in VALID_RULES:
            raise ConfigError(
                f"Unknown audit rule: {rule_id}"
            )

        return self.rules[rule_id]


def validate_keys(data, expected, section):
    if not isinstance(data, dict):
        raise ConfigError(
            f"{section} must be a mapping"
        )

    missing = expected - set(data)
    unknown = set(data) - expected

    if missing:
        raise ConfigError(
            f"{section}: missing keys {sorted(missing)}"
        )

    if unknown:
        raise ConfigError(
            f"{section}: unknown keys {sorted(unknown)}"
        )


def validate_boolean_mapping(data, expected, section):
    validate_keys(data, expected, section)

    for key, value in data.items():
        if type(value) is not bool:
            raise ConfigError(
                f"{section}.{key} must be a boolean"
            )

    return dict(data)


def validate_required_fields(data):
    validate_keys(
        data,
        set(VALID_FIELDS),
        "required_fields",
    )

    result = {}

    for record_type, fields in data.items():
        if not isinstance(fields, list):
            raise ConfigError(
                f"Required fields for {record_type} "
                "must be a list"
            )

        seen = set()

        for field_name in fields:
            if not isinstance(field_name, str):
                raise ConfigError(
                    "Field names must be strings"
                )

            if field_name not in VALID_FIELDS[record_type]:
                raise ConfigError(
                    f"Unsupported {record_type} field: "
                    f"{field_name}"
                )

            if field_name in seen:
                raise ConfigError(
                    f"Duplicate required field: {field_name}"
                )

            seen.add(field_name)

        result[record_type] = tuple(fields)

    return result


def validate_stage_mapping(data):
    expected = {
        "open",
        "closed_won",
        "closed_lost",
    }

    validate_keys(
        data,
        expected,
        "deal_status_mapping",
    )

    result = {}

    for status, stages in data.items():
        if not isinstance(stages, list) or not stages:
            raise ConfigError(
                f"Stages for {status} must be a non-empty list"
            )

        for stage in stages:
            if not isinstance(stage, str):
                raise ConfigError(
                    "Deal stages must be strings"
                )

            normalized = stage.strip().casefold()

            if not normalized:
                raise ConfigError(
                    "Deal stages cannot be empty"
                )

            if normalized in result:
                raise ConfigError(
                    f"Duplicate or conflicting stage: {stage}"
                )

            result[normalized] = DealStatus(status)

    return result


def validate_config(data):
    expected = {
        "version",
        "audit",
        "required_fields",
        "rules",
        "deal_status_mapping",
        "duplicate_detection",
    }

    validate_keys(data, expected, "configuration")

    version = data["version"]

    if type(version) is not int or version != 1:
        raise ConfigError(
            "Unsupported configuration version"
        )

    audit = data["audit"]

    expected_audit_keys = {"stale_threshold_days"}

    if isinstance(audit, dict) and "default_currency" in audit:
        expected_audit_keys.add("default_currency")

    validate_keys(audit, expected_audit_keys, "audit")

    default_currency = audit.get("default_currency")

    if default_currency is not None:
        if not isinstance(default_currency, str):
            raise ConfigError(
                "Default currency must be a three-letter currency code"
            )

        default_currency = default_currency.strip().upper()

        if not re.fullmatch(r"[A-Z]{3}", default_currency):
            raise ConfigError(
                "Default currency must be a three-letter currency code"
            )

    threshold = audit["stale_threshold_days"]

    if type(threshold) is not int:
        raise ConfigError(
            "Stale threshold must be an integer"
        )

    if not 1 <= threshold <= 3650:
        raise ConfigError(
            "Stale threshold must be between 1 and 3650 days"
        )

    required_fields = validate_required_fields(
        data["required_fields"]
    )

    rules = validate_boolean_mapping(
        data["rules"],
        VALID_RULES,
        "rules",
    )

    stage_mapping = validate_stage_mapping(
        data["deal_status_mapping"]
    )

    duplicate_detection = validate_boolean_mapping(
        data["duplicate_detection"],
        DUPLICATE_OPTIONS,
        "duplicate_detection",
    )

    if rules["duplicate_companies"] and not (
        duplicate_detection["company_name"]
        or duplicate_detection["company_domain"]
    ):
        raise ConfigError(
            "Company duplicate detection requires "
            "at least one matching criterion"
        )

    if (
        rules["duplicate_contacts"]
        and not duplicate_detection["contact_email"]
    ):
        raise ConfigError(
            "Contact duplicate detection requires email matching"
        )

    return AuditConfig(
        version=version,
        stale_threshold_days=threshold,
        required_fields=required_fields,
        rules=rules,
        stage_mapping=stage_mapping,
        duplicate_detection=duplicate_detection,
        default_currency=default_currency,
    )


def load_config(path):
    """Load a YAML file and validate its configuration."""

    path = Path(path)

    try:
        with path.open(encoding="utf-8") as file:
            data = yaml.load(
                file,
                Loader=UniqueKeyLoader,
            )

    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigError(
            f"Unable to load configuration: {exc}"
        ) from exc

    return validate_config(data)