"""Tests for CRM audit configuration loading and validation."""

from pathlib import Path

import pytest
import yaml

from scripts.config_loader import (
    ConfigError,
    load_config,
    validate_config,
)
from scripts.models import DealStatus

CONFIG_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "audit_rules.yaml"
)


@pytest.fixture
def valid_config():
    return yaml.safe_load(
        CONFIG_PATH.read_text(encoding="utf-8")
    )


def test_load_default_configuration():
    config = load_config(CONFIG_PATH)

    assert config.version == 1
    assert config.stale_threshold_days == 30
    assert len(config.rules) == 7
    assert all(config.rules.values())


def test_required_fields_are_loaded():
    config = load_config(CONFIG_PATH)

    assert config.required_fields["company"] == (
        "company_name",
        "domain",
        "owner",
    )


@pytest.mark.parametrize(
    "stage, expected",
    [
        ("Discovery", DealStatus.OPEN),
        ("  PROPOSAL  ", DealStatus.OPEN),
        ("Closed Won", DealStatus.CLOSED_WON),
        ("closedlost", DealStatus.CLOSED_LOST),
        ("Unknown Stage", DealStatus.UNKNOWN),
        ("", DealStatus.UNKNOWN),
        (None, DealStatus.UNKNOWN),
        (123, DealStatus.UNKNOWN),
    ],
)
def test_stage_classification(stage, expected):
    config = load_config(CONFIG_PATH)

    assert config.get_deal_status(stage) == expected


@pytest.mark.parametrize("threshold", [1, 14, 3650])
def test_valid_thresholds(valid_config, threshold):
    valid_config["audit"]["stale_threshold_days"] = threshold

    config = validate_config(valid_config)

    assert config.stale_threshold_days == threshold


@pytest.mark.parametrize(
    "threshold",
    [0, -1, 3651, True, 30.5, "30", None],
)
def test_invalid_thresholds(valid_config, threshold):
    valid_config["audit"]["stale_threshold_days"] = threshold

    with pytest.raises(ConfigError):
        validate_config(valid_config)


@pytest.mark.parametrize("version", [0, 2, True, "1", None])
def test_invalid_versions(valid_config, version):
    valid_config["version"] = version

    with pytest.raises(ConfigError):
        validate_config(valid_config)


def test_missing_configuration_section(valid_config):
    del valid_config["rules"]

    with pytest.raises(ConfigError, match="missing keys"):
        validate_config(valid_config)


def test_unknown_configuration_section(valid_config):
    valid_config["unexpected"] = {}

    with pytest.raises(ConfigError, match="unknown keys"):
        validate_config(valid_config)


@pytest.mark.parametrize("data", [None, [], "invalid", 123])
def test_invalid_configuration_structure(data):
    with pytest.raises(ConfigError, match="mapping"):
        validate_config(data)


def test_disabled_rule(valid_config):
    valid_config["rules"]["stale_deals"] = False

    config = validate_config(valid_config)

    assert config.is_rule_enabled("stale_deals") is False


def test_enabled_rule():
    config = load_config(CONFIG_PATH)

    assert config.is_rule_enabled("stale_deals") is True


def test_unknown_rule_lookup():
    config = load_config(CONFIG_PATH)

    with pytest.raises(ConfigError, match="Unknown audit rule"):
        config.is_rule_enabled("unsupported_rule")


@pytest.mark.parametrize("value", ["true", 1, None, []])
def test_invalid_rule_boolean(valid_config, value):
    valid_config["rules"]["stale_deals"] = value

    with pytest.raises(ConfigError, match="boolean"):
        validate_config(valid_config)


def test_unknown_rule_in_configuration(valid_config):
    valid_config["rules"]["unsupported_rule"] = True

    with pytest.raises(ConfigError, match="unknown keys"):
        validate_config(valid_config)


def test_missing_rule(valid_config):
    del valid_config["rules"]["stale_deals"]

    with pytest.raises(ConfigError, match="missing keys"):
        validate_config(valid_config)


def test_unsupported_required_field(valid_config):
    valid_config["required_fields"]["company"].append(
        "unsupported_field"
    )

    with pytest.raises(ConfigError, match="Unsupported"):
        validate_config(valid_config)


def test_duplicate_required_field(valid_config):
    valid_config["required_fields"]["company"].append("owner")

    with pytest.raises(ConfigError, match="Duplicate required"):
        validate_config(valid_config)


def test_invalid_required_field_type(valid_config):
    valid_config["required_fields"]["company"].append(123)

    with pytest.raises(ConfigError, match="strings"):
        validate_config(valid_config)


def test_required_fields_must_be_list(valid_config):
    valid_config["required_fields"]["company"] = "owner"

    with pytest.raises(ConfigError, match="list"):
        validate_config(valid_config)


def test_empty_required_fields_allowed(valid_config):
    valid_config["required_fields"]["company"] = []

    config = validate_config(valid_config)

    assert config.required_fields["company"] == ()


def test_conflicting_stage_mapping(valid_config):
    valid_config["deal_status_mapping"]["closed_won"].append(
        "  DISCOVERY  "
    )

    with pytest.raises(ConfigError, match="conflicting stage"):
        validate_config(valid_config)


def test_duplicate_stage_mapping(valid_config):
    valid_config["deal_status_mapping"]["open"].append(
        "Discovery"
    )

    with pytest.raises(ConfigError, match="Duplicate"):
        validate_config(valid_config)


def test_empty_stage_name(valid_config):
    valid_config["deal_status_mapping"]["open"].append("   ")

    with pytest.raises(ConfigError, match="cannot be empty"):
        validate_config(valid_config)


def test_invalid_stage_type(valid_config):
    valid_config["deal_status_mapping"]["open"].append(123)

    with pytest.raises(ConfigError, match="strings"):
        validate_config(valid_config)


@pytest.mark.parametrize("stages", [[], "discovery", None])
def test_invalid_stage_collection(valid_config, stages):
    valid_config["deal_status_mapping"]["open"] = stages

    with pytest.raises(ConfigError, match="non-empty list"):
        validate_config(valid_config)


def test_company_duplicates_require_matching_criteria(valid_config):
    valid_config["duplicate_detection"]["company_name"] = False
    valid_config["duplicate_detection"]["company_domain"] = False

    with pytest.raises(ConfigError, match="matching criterion"):
        validate_config(valid_config)


def test_contact_duplicates_require_email_matching(valid_config):
    valid_config["duplicate_detection"]["contact_email"] = False

    with pytest.raises(ConfigError, match="email matching"):
        validate_config(valid_config)


def test_disabled_duplicate_rules_allow_disabled_criteria(valid_config):
    valid_config["rules"]["duplicate_companies"] = False
    valid_config["rules"]["duplicate_contacts"] = False

    for key in valid_config["duplicate_detection"]:
        valid_config["duplicate_detection"][key] = False

    config = validate_config(valid_config)

    assert not any(config.duplicate_detection.values())


def test_invalid_duplicate_option(valid_config):
    valid_config["duplicate_detection"]["company_name"] = "yes"

    with pytest.raises(ConfigError, match="boolean"):
        validate_config(valid_config)


def test_duplicate_yaml_keys(tmp_path):
    path = tmp_path / "duplicate.yaml"

    path.write_text(
        "version: 1\nversion: 2\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Duplicate configuration key"):
        load_config(path)


def test_nested_duplicate_yaml_keys(tmp_path):
    path = tmp_path / "duplicate.yaml"

    path.write_text(
        "audit:\n"
        "  stale_threshold_days: 30\n"
        "  stale_threshold_days: 60\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Duplicate configuration key"):
        load_config(path)


def test_non_string_yaml_key(tmp_path):
    path = tmp_path / "invalid.yaml"

    path.write_text("123: value\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="keys must be strings"):
        load_config(path)


def test_malformed_yaml(tmp_path):
    path = tmp_path / "invalid.yaml"

    path.write_text("audit: [", encoding="utf-8")

    with pytest.raises(ConfigError, match="Unable to load"):
        load_config(path)


def test_missing_configuration_file(tmp_path):
    with pytest.raises(ConfigError, match="Unable to load"):
        load_config(tmp_path / "missing.yaml")


def test_invalid_encoding(tmp_path):
    path = tmp_path / "invalid.yaml"
    path.write_bytes(b"\xff\xfe\xfa")

    with pytest.raises(ConfigError, match="Unable to load"):
        load_config(path)


def test_unsafe_yaml_tag_rejected(tmp_path):
    path = tmp_path / "unsafe.yaml"

    path.write_text(
        "value: !!python/object:builtins.object {}\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Unable to load"):
        load_config(path)

def test_default_currency_disabled():
    config = load_config(CONFIG_PATH)
    assert config.default_currency is None


def test_legacy_config_without_default_currency(valid_config):
    valid_config["audit"].pop("default_currency", None)
    config = validate_config(valid_config)
    assert config.default_currency is None


@pytest.mark.parametrize(
    "value, expected",
    [
        ("USD", "USD"),
        ("eur", "EUR"),
        (" inr ", "INR"),
        ("GBP", "GBP"),
        (None, None),
    ],
)
def test_valid_default_currency(valid_config, value, expected):
    valid_config["audit"]["default_currency"] = value
    config = validate_config(valid_config)
    assert config.default_currency == expected


@pytest.mark.parametrize(
    "value",
    ["", " ", "US", "USDD", "$", 123, True, [], {}],
)
def test_invalid_default_currency(valid_config, value):
    valid_config["audit"]["default_currency"] = value

    with pytest.raises(ConfigError, match="Default currency"):
        validate_config(valid_config)


def test_unknown_audit_setting_rejected(valid_config):
    valid_config["audit"]["unsupported_setting"] = True

    with pytest.raises(ConfigError, match="unknown keys"):
        validate_config(valid_config)
