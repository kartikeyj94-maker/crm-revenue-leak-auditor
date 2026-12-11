"""Tests for CRM CSV ingestion and configurable field mapping."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from scripts.config_loader import load_config
from scripts.data_mapper import (
    IngestionError,
    MappingError,
    clean_text,
    ingest_csv,
    load_mapping,
    parse_amount,
    parse_currency,
    parse_date,
)
from scripts.models import (
    CompanyRecord,
    ContactRecord,
    DealRecord,
    DealStatus,
    RecordType,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config():
    return load_config(ROOT / "config/audit_rules.yaml")


@pytest.fixture
def mapping():
    return load_mapping(ROOT / "config/hubspot_mapping.yaml")


@pytest.fixture
def mapping_data():
    return yaml.safe_load(
        (ROOT / "config/hubspot_mapping.yaml").read_text(
            encoding="utf-8"
        )
    )


def write_csv(tmp_path, content):
    path = tmp_path / "records.csv"
    path.write_text(content, encoding="utf-8")
    return path


def write_mapping(tmp_path, data):
    path = tmp_path / "mapping.yaml"
    path.write_text(
        yaml.safe_dump(data),
        encoding="utf-8",
    )
    return path


# Mapping configuration tests


@pytest.mark.parametrize("source", ["hubspot", "salesforce"])
def test_load_mapping_templates(source):
    mapping = load_mapping(
        ROOT / f"config/{source}_mapping.yaml"
    )

    assert mapping.source == source
    assert len(mapping.mappings["company"]) == 4
    assert len(mapping.mappings["contact"]) == 6
    assert len(mapping.mappings["deal"]) == 10


def test_missing_mapping_file(tmp_path):
    with pytest.raises(MappingError):
        load_mapping(tmp_path / "missing.yaml")


def test_malformed_mapping_yaml(tmp_path):
    path = tmp_path / "mapping.yaml"
    path.write_text("company: [", encoding="utf-8")

    with pytest.raises(MappingError):
        load_mapping(path)


@pytest.mark.parametrize("version", [0, 2, True, "1"])
def test_invalid_mapping_version(
    tmp_path, mapping_data, version
):
    mapping_data["version"] = version

    with pytest.raises(MappingError, match="version"):
        load_mapping(write_mapping(tmp_path, mapping_data))


@pytest.mark.parametrize("source", ["", "  ", None, 123])
def test_invalid_mapping_source(
    tmp_path, mapping_data, source
):
    mapping_data["source"] = source

    with pytest.raises(MappingError, match="source"):
        load_mapping(write_mapping(tmp_path, mapping_data))


def test_missing_mapping_section(tmp_path, mapping_data):
    del mapping_data["contact"]

    with pytest.raises(MappingError, match="missing keys"):
        load_mapping(write_mapping(tmp_path, mapping_data))


def test_invalid_record_mapping(tmp_path, mapping_data):
    mapping_data["company"] = []

    with pytest.raises(MappingError, match="dictionary"):
        load_mapping(write_mapping(tmp_path, mapping_data))


def test_missing_record_id_mapping(tmp_path, mapping_data):
    del mapping_data["company"]["record_id"]

    with pytest.raises(MappingError, match="record_id"):
        load_mapping(write_mapping(tmp_path, mapping_data))


def test_unknown_canonical_field(tmp_path, mapping_data):
    mapping_data["company"]["invalid"] = "Invalid"

    with pytest.raises(MappingError, match="Unsupported"):
        load_mapping(write_mapping(tmp_path, mapping_data))


@pytest.mark.parametrize("header", ["", "  ", None, 123])
def test_invalid_header_mapping(
    tmp_path, mapping_data, header
):
    mapping_data["company"]["owner"] = header

    with pytest.raises(MappingError, match="Invalid CSV header"):
        load_mapping(write_mapping(tmp_path, mapping_data))


def test_duplicate_header_mapping(tmp_path, mapping_data):
    mapping_data["company"]["owner"] = "Company name"

    with pytest.raises(MappingError, match="Duplicate mapped"):
        load_mapping(write_mapping(tmp_path, mapping_data))


# Field conversion tests


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        (" Acme ", "Acme"),
        ("Orbit AI", "Orbit AI"),
    ],
)
def test_clean_text(value, expected):
    assert clean_text(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("0", Decimal(0)),
        ("25000.50", Decimal("25000.50")),
        ("0.01", Decimal("0.01")),
        ("100000000.99", Decimal("100000000.99")),
    ],
)
def test_valid_amounts(value, expected):
    assert parse_amount(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "-1",
        "NaN",
        "Infinity",
        "abc",
        "$500",
        "1,000",
        "1e5",
        "10.2.3",
        "",
    ],
)
def test_invalid_amounts(value):
    with pytest.raises(ValueError):
        parse_amount(value)


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("2026-12-11", date(2026, 12, 11)),
        ("2024-02-29", date(2024, 2, 29)),
    ],
)
def test_valid_dates(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "11/12/2026",
        "2026-02-29",
        "2026-13-01",
        "2026-1-01",
        "invalid",
        "",
    ],
)
def test_invalid_dates(value):
    with pytest.raises(ValueError):
        parse_date(value)


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("usd", "USD"),
        ("EUR", "EUR"),
        ("inr", "INR"),
    ],
)
def test_valid_currencies(value, expected):
    assert parse_currency(value) == expected


@pytest.mark.parametrize(
    "value",
    ["US", "USDD", "$", "123", ""],
)
def test_invalid_currencies(value):
    with pytest.raises(ValueError):
        parse_currency(value)


# CSV ingestion tests


def test_example_company_dataset(mapping, config):
    result = ingest_csv(
        ROOT / "examples/hubspot_companies.csv",
        RecordType.COMPANY,
        mapping,
        config,
    )

    assert result.total_rows == 10
    assert len(result.records) == 10
    assert result.issues == []
    assert result.unavailable_fields == set()
    assert len(result.available_fields) == 4

    assert isinstance(result.records[0], CompanyRecord)
    assert result.records[0].record_id == "C001"
    assert result.records[0].source_row == 2

    assert result.records[2].owner is None
    assert result.records[5].company_name is None
    assert result.records[6].domain is None


def test_salesforce_company_mapping(tmp_path, config):
    mapping = load_mapping(
        ROOT / "config/salesforce_mapping.yaml"
    )

    path = write_csv(
        tmp_path,
        "Id,Name,Website,OwnerId\n"
        "C001,Acme,acme.com,Alex\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert len(result.records) == 1
    assert result.records[0].company_name == "Acme"
    assert result.records[0].owner == "Alex"


def test_contact_ingestion(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,First Name,Last Name,Email,"
        "Associated Company IDs,Contact owner\n"
        "CT001,Alex,Smith,alex@example.com,C001,Priya\n",
    )

    result = ingest_csv(
        path, RecordType.CONTACT, mapping, config
    )

    contact = result.records[0]

    assert isinstance(contact, ContactRecord)
    assert contact.email == "alex@example.com"
    assert contact.company_id == "C001"
    assert contact.owner == "Priya"


def test_deal_ingestion(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Last Activity Date,Close Date,Next step,Deal owner\n"
        "D001,Enterprise,Proposal,25000.50,usd,"
        "2026-11-01,2026-12-31,Send proposal,Alex\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    deal = result.records[0]

    assert isinstance(deal, DealRecord)
    assert deal.status == DealStatus.OPEN
    assert deal.amount == Decimal("25000.50")
    assert deal.currency == "USD"
    assert deal.last_activity_date == date(2026, 11, 1)
    assert deal.close_date == date(2026, 12, 31)
    assert deal.next_step == "Send proposal"
    assert result.issues == []


def test_missing_owner_column(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\nC001,Acme\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert "owner" in result.unavailable_fields
    assert "owner" not in result.available_fields
    assert result.records[0].owner is None


def test_empty_owner_value(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name,Company owner\n"
        "C001,Acme,\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert "owner" in result.available_fields
    assert result.records[0].owner is None


def test_missing_record_id_header(tmp_path, mapping, config):
    path = write_csv(tmp_path, "Company name\nAcme\n")

    with pytest.raises(IngestionError, match="record ID"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_missing_record_id_value(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        ",Acme\n"
        "C002,Beta\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.total_rows == 2
    assert len(result.records) == 1
    assert result.issues[0].field_name == "record_id"
    assert result.issues[0].source_row == 2


def test_duplicate_ids_preserved(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        "C001,Acme\n"
        "C001,Acme Duplicate\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert len(result.records) == 2
    assert len(result.issues) == 1
    assert result.issues[0].message == "Duplicate record ID"
    assert result.issues[0].source_row == 3


def test_duplicate_headers(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name,Company name\n"
        "C001,Acme,Beta\n",
    )

    with pytest.raises(IngestionError, match="duplicate headers"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_empty_header(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,\nC001,Acme\n",
    )

    with pytest.raises(IngestionError, match="empty header"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_empty_csv(tmp_path, mapping, config):
    path = write_csv(tmp_path, "")

    with pytest.raises(IngestionError, match="no headers"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_header_only_csv(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.total_rows == 0
    assert result.records == []
    assert result.issues == []


@pytest.mark.parametrize(
    "row",
    ["C001,Acme,Extra\n", "C001\n"],
)
def test_incorrect_column_count(
    tmp_path, mapping, config, row
):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n" + row,
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert len(result.records) == 0
    assert result.issues[0].field_name == "row"


def test_invalid_deal_values(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Amount,Currency,Last Activity Date\n"
        "D001,NaN,INVALID,2026-99-99\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert len(result.records) == 1
    assert len(result.issues) == 3

    deal = result.records[0]

    assert deal.amount is None
    assert deal.currency is None
    assert deal.last_activity_date is None


def test_mixed_currency_ingestion(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Amount,Currency\n"
        "D001,1000,USD\n"
        "D002,2000,EUR\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records[0].currency == "USD"
    assert result.records[1].currency == "EUR"


def test_unknown_deal_stage(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Deal Stage\nD001,Custom Stage\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records[0].status == DealStatus.UNKNOWN


def test_utf8_bom_and_unicode(tmp_path, mapping, config):
    path = tmp_path / "unicode.csv"

    path.write_text(
        "Record ID,Company name\nC001,Café Analytics\n",
        encoding="utf-8-sig",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.records[0].company_name == "Café Analytics"


def test_whitespace_normalisation(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        " Record ID , Company name \n C001 , Acme \n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.records[0].record_id == "C001"
    assert result.records[0].company_name == "Acme"


def test_missing_csv_file(tmp_path, mapping, config):
    with pytest.raises(IngestionError, match="Unable to read"):
        ingest_csv(
            tmp_path / "missing.csv",
            RecordType.COMPANY,
            mapping,
            config,
        )


def test_invalid_csv_encoding(tmp_path, mapping, config):
    path = tmp_path / "invalid.csv"
    path.write_bytes(b"\xff\xfe\xfa")

    with pytest.raises(IngestionError, match="Unable to read"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_malformed_csv(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        'Record ID,Company name\nC001,"Unclosed\n',
    )

    with pytest.raises(IngestionError, match="Unable to read"):
        ingest_csv(
            path, RecordType.COMPANY, mapping, config
        )


def test_source_file_remains_unchanged(
    tmp_path, mapping, config
):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\nC001,Acme\n",
    )

    before = path.read_bytes()

    ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert path.read_bytes() == before

def test_physical_source_rows(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        "C001,Acme\n"
        "\n"
        "C002,Beta\n"
        'C003,"Multiline\nCompany"\n'
        "C004,Delta\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    actual = {
        record.record_id: record.source_row
        for record in result.records
    }

    assert actual == {
        "C001": 2,
        "C002": 4,
        "C003": 5,
        "C004": 7,
    }

    assert result.total_rows == 4
    assert result.issues == []


def test_multiple_blank_rows(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        "\n"
        "\n"
        "C001,Acme\n"
        "\n"
        "C002,Beta\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.records[0].source_row == 4
    assert result.records[1].source_row == 6
    assert result.total_rows == 2


def test_malformed_row_after_blank_line(
    tmp_path, mapping, config
):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        "\n"
        "C001,Acme,Extra\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.records == []
    assert result.total_rows == 1
    assert result.issues[0].source_row == 3


def test_multiline_company_value(tmp_path, mapping, config):
    path = write_csv(
        tmp_path,
        "Record ID,Company name\n"
        'C001,"Acme\nTechnologies"\n'
        "C002,Beta\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.records[0].company_name == "Acme\nTechnologies"
    assert result.records[0].source_row == 2
    assert result.records[1].source_row == 4

@pytest.mark.parametrize(
    "currency",
    ["USD", "EUR", "INR"],
)
def test_default_currency_missing_column(
    tmp_path, mapping, config, currency
):
    from dataclasses import replace

    config = replace(config, default_currency=currency)

    path = write_csv(
        tmp_path,
        "Record ID,Amount\n"
        "D001,1000\n"
        "D002,2000\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert all(
        record.currency == currency
        for record in result.records
    )
    assert result.default_currency_applied == currency
    assert result.default_currency_record_count == 2
    assert "currency" in result.unavailable_fields
    assert "currency" not in result.available_fields


@pytest.mark.parametrize(
    "raw_currency, expected, issue_count",
    [
        ("EUR", "EUR", 0),
        ("", None, 0),
        ("INVALID", None, 1),
    ],
)
def test_default_currency_never_overrides_column(
    tmp_path, mapping, config,
    raw_currency, expected, issue_count
):
    from dataclasses import replace

    config = replace(config, default_currency="USD")

    path = write_csv(
        tmp_path,
        "Record ID,Amount,Currency\n"
        f"D001,1000,{raw_currency}\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records[0].currency == expected
    assert len(result.issues) == issue_count
    assert result.default_currency_applied is None
    assert result.default_currency_record_count == 0


def test_missing_currency_without_default(
    tmp_path, mapping, config
):
    path = write_csv(
        tmp_path,
        "Record ID,Amount\nD001,1000\n",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records[0].currency is None
    assert result.default_currency_applied is None
    assert result.default_currency_record_count == 0


def test_default_currency_not_applied_to_companies(
    tmp_path, mapping, config
):
    from dataclasses import replace

    config = replace(config, default_currency="USD")

    path = write_csv(
        tmp_path,
        "Record ID,Company name\nC001,Acme\n",
    )

    result = ingest_csv(
        path, RecordType.COMPANY, mapping, config
    )

    assert result.default_currency_applied is None
    assert result.default_currency_record_count == 0
