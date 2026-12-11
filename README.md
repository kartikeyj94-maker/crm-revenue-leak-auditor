# CRM Revenue Leak Auditor

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![License](https://img.shields.io/badge/License-MIT-green)
![Tests](https://img.shields.io/badge/Local_tests-664_passed-green)
![Coverage](https://img.shields.io/badge/Statement_coverage-99.90%25-green)

A configurable, read-only CRM auditing engine that identifies
data-quality problems, pipeline execution risks and flagged
opportunity value from CRM exports.

Built for Revenue Operations, GTM Engineering, Sales Operations
and commercial teams that need actionable CRM diagnostics
without expensive software or mandatory API integrations.

## Why this exists

CRM problems are rarely just data problems.

Duplicate accounts, missing ownership, incomplete records,
inactive opportunities and missing next steps can undermine
forecasting, customer engagement and commercial execution.

This auditor transforms CRM exports into prioritised,
evidence-backed remediation actions.

## Capabilities

| Audit rule | What it identifies |
|---|---|
| Duplicate companies | Potential matches by company name or domain |
| Duplicate contacts | Potential matches by email address |
| Missing ownership | Records without assigned owners |
| Required fields | Missing configured business-critical fields |
| Invalid domains | Invalid company domain formats |
| Stale opportunities | Open deals with stale or missing activity |
| Missing next steps | Open deals without documented next actions |

Additional capabilities:

- Configurable HubSpot and Salesforce-style CSV mappings.
- Custom deal-stage mappings and audit thresholds.
- ISO date and timestamp parsing.
- Currency-aware opportunity valuation.
- Explicit default-currency assumptions.
- Duplicate record ID safeguards.
- Actionable ingestion-error remediation.
- Source CSV row traceability.
- Missing mapped-column disclosures.
- Bounded executive reporting with complete detailed exports.
- Atomic report publication with concurrent-writer protection.

## Quick start

### Requirements

- Python 3.11 or newer.
- pip and a virtual environment.
- CRM exports in UTF-8 CSV format.

No API keys, LLM subscriptions, database servers or cloud
infrastructure are required for an audit.

### Installation from the customer ZIP

If you downloaded the packaged customer distribution,
follow QUICKSTART.md to install the included wheel.

Use a dedicated virtual environment to avoid conflicts
with other installed Python packages.

### Installation from source

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

Windows PowerShell activation:

```powershell
.venv\Scripts\Activate.ps1
```

### Run the included demonstration

```bash
python -m scripts.cli \
  --companies examples/hubspot_companies.csv \
  --contacts examples/hubspot_contacts.csv \
  --deals examples/hubspot_deals.csv \
  --mapping config/hubspot_mapping.yaml \
  --config config/audit_rules.yaml \
  --audit-date 2026-12-11 \
  --output outputs/demo-audit
```

Choose a new output directory for each audit.
Existing output directories are not overwritten.

You can supply any combination of company, contact and deal
exports. At least one dataset is required.

For all command-line options:

```bash
python -m scripts.cli --help
```

## Demonstration results

The included synthetic HubSpot-style datasets produce the
following results using the supplied configuration and
an audit date of 2026-12-11.

| Metric | Result |
|---|---:|
| CRM records assessed | 30 |
| Business audit findings | 20 |
| Unique flagged records | 17 |
| Quantified opportunities | 4 |
| Flagged USD opportunity value | $37,000 |
| Flagged EUR opportunity value | €15,000 |

These are synthetic demonstration results, not customer
revenue or verified commercial outcomes.

## Generated reports

Each successful audit produces three files.

| File | Purpose |
|---|---|
| audit_report.md | Executive summary and prioritised remediation preview |
| remediation.csv | Complete business and ingestion remediation action list |
| audit_results.json | Structured findings, limitations, metrics and financial exposure |

The Markdown report displays up to:

- 50 business audit findings.
- 50 ingestion corrections.
- 25 assessment limitations.
- 25 financial valuation exclusions.

Truncation notices identify where the remaining details
can be found. Financial totals are not truncated.

The CSV contains an action_type field distinguishing
audit_finding from ingestion_remediation.

Ingestion remediation rows do not necessarily contain
a business audit rule ID.

## Using your own CRM exports

1. Export the relevant CRM objects as CSV files.
2. Select or customise the field mapping.
3. Configure required fields, stages and audit thresholds.
4. Execute the auditor.
5. Review the generated reports.
6. Validate recommendations before changing CRM records.

### Field mappings

Templates are provided in:

- config/hubspot_mapping.yaml
- config/salesforce_mapping.yaml

Mappings translate CRM-specific CSV headers into canonical
company, contact and deal fields.

CSV headers must match the configured mapping after
surrounding whitespace is removed.

A mapped record ID column is mandatory for every supplied
dataset. Missing non-ID columns are disclosed as limitations.

The Salesforce template is provided as a configurable
starting point, not a guarantee of compatibility with
every Salesforce export.

### Audit configuration

Edit config/audit_rules.yaml to configure:

- Enabled audit rules.
- Required fields for each CRM object.
- Stale opportunity thresholds.
- Open, closed-won and closed-lost deal stages.
- Duplicate matching criteria.
- Optional default currency.

Custom pipelines require appropriate stage mappings.

Quote numeric stage identifiers in YAML, for example
"12345678", so they are interpreted as strings.

The default configuration includes common Salesforce
opportunity stage labels. Verify these against your
organisation's actual pipeline configuration.

Unknown stages are not automatically treated as open deals.

### Currency configuration

The optional default_currency setting should only be used
for exports confirmed to contain a single currency.

The currency field must remain configured in the field
mapping for the default-currency setting to take effect.

A configured default applies when the mapped currency
column is absent, not when existing currency values are
blank or invalid.

The reports disclose the currency assumption and the
number of affected records.

Currencies are reported separately without FX conversion.

## Financial exposure methodology

Flagged opportunity value is not confirmed lost,
recoverable or incremental revenue.

Only open opportunities flagged by one or more of the
following rules qualify as financial exposure candidates:

- Missing ownership.
- Stale or missing activity.
- Missing next steps.

A candidate is quantified only if it has:

- An unambiguous source record ID.
- A recognised open-deal stage.
- A valid non-negative monetary amount.
- A valid three-letter currency code.

Each eligible opportunity is counted once per audit,
regardless of the number of qualifying findings.

Amounts use Python Decimal arithmetic to preserve
monetary precision.

CRM hygiene findings alone do not qualify as financial
exposure.

No probability weighting, revenue recovery forecasting
or currency conversion is performed.

## Architecture

```mermaid
flowchart TD
    A[CRM CSV exports] --> B[Validated ingestion]
    C[YAML field mappings] --> B
    D[YAML audit configuration] --> B
    B --> E[Canonical CRM records]
    E --> F[Data-quality rules]
    E --> G[Duplicate detection]
    B --> H[Ingestion remediation]
    F --> I[Audit orchestration]
    G --> I
    H --> I
    I --> J[Currency-aware financial exposure]
    I --> K[Report generation]
    J --> K
    K --> L[Markdown executive report]
    K --> M[CSV remediation actions]
    K --> N[Structured JSON results]
```

### Project structure

```text
crm-revenue-leak-auditor/
├── config/
│   ├── audit_rules.yaml
│   ├── hubspot_mapping.yaml
│   └── salesforce_mapping.yaml
├── examples/
├── references/licenses/
├── scripts/
│   ├── audit_engine.py
│   ├── audit_rules.py
│   ├── cli.py
│   ├── config_loader.py
│   ├── data_mapper.py
│   ├── domain_normalizer.py
│   ├── duplicate_detector.py
│   ├── ingestion_remediation.py
│   ├── models.py
│   ├── report_generator.py
│   └── revenue_risk.py
├── tests/
├── LICENSE
├── README.md
└── pyproject.toml
```

## Performance optimisation

The audit-rule engine was optimised by replacing repeated
linear ingestion-issue lookups with indexed membership checks.

Local synthetic benchmark:

| Records | Before | After | Speedup |
|---:|---:|---:|---:|
| 5,000 | 2.7701 s | 0.0091 s | 303x |
| 10,000 | 11.5400 s | 0.0184 s | 627x |
| 20,000 | 38.8470 s | 0.0486 s | 799x |

The benchmark compared the original implementation at commit
c186f02 with the indexed implementation at commit 78efa53.

Audit results were identical in the benchmark.

Environment: Apple M1 MacBook Air, Python 3.13.

These are single-run synthetic audit-rule processing
measurements, not end-to-end application benchmarks or
production performance guarantees.

## Testing and development

Install development dependencies:

```bash
python -m pip install -e ".[dev]"
```

Run the regression suite:

```bash
python -m pytest -q
```

Measure statement coverage:

```bash
python -m pytest -q --cov=scripts --cov-report=term-missing
```

Run static analysis:

```bash
python -m ruff check scripts tests
```

Verified local development baseline:

- 664 passing automated tests.
- 1,013 of 1,014 executable statements covered.
- Approximately 99.90% statement coverage.
- No Ruff linting errors.

Tests cover ingestion, validation, duplicate detection,
financial safeguards, reporting, malformed data,
timestamp handling and concurrent report publication.

GitHub Actions CI is configured for Python 3.11, 3.12
and 3.13. Hosted execution must be verified separately.

## Privacy and security

The auditor runs locally and does not require external APIs.

Source CRM files are not modified.

Generated reports may contain confidential customer
information and should be handled accordingly.

Report generation includes:

- CSV formula-injection mitigation.
- Markdown escaping for untrusted table content.
- Private report file permissions on POSIX systems.
- Staged report publication.
- Output overwrite protection.
- Cooperative concurrent-writer locking.

Use a trusted, user-controlled output directory.

If an audit is interrupted unexpectedly, a stale lock
or staging directory may remain. Remove these only
after confirming that no audit is using them.

Atomic publication does not guarantee durability
against power loss or arbitrary external filesystem changes.

Do not commit customer exports or generated customer
reports to a public repository.

## Known limitations

- CSV-based auditing only; no live CRM API integration.
- No automated CRM updates, merging or deletion.
- Duplicate candidates require human verification.
- Domain validation does not establish website ownership
  or verify live DNS availability.
- Currency validation checks code format, not membership
  in an authoritative currency registry.
- Missing activity is not proof of inactivity.
- Dates use the source calendar date rather than UTC
  conversion.
- Ambiguous regional date formats are not accepted.
- Duplicate counterpart evidence is sampled to a
  maximum of five references per matching field.
- Assessment limitation counts represent entries,
  not necessarily distinct root causes.
- CSV escaping may prefix formula-like values with
  an apostrophe for spreadsheet safety.
- Compatibility with individual CRM configurations
  depends on export structure and mapping accuracy.
- Real customer dataset validation remains outstanding.

## Technology

Python, PyYAML, dataclasses, Decimal, argparse,
Pytest, Ruff, Git and GitHub Actions.

The audit engine is deterministic and does not require an LLM.

## License

MIT License. See LICENSE.

Selected components were adapted from the author's earlier
Builder Track project. The original MIT notice is preserved
in references/licenses/builder-track-MIT.txt.

## Development approach

This project was developed with AI-assisted coding and
review workflows using ChatGPT and Claude Code, alongside
developer-led requirements, architectural decisions,
regression verification and release testing.

## Author

Kartikey Jain

Commercial Operator Who Builds.

Building practical software at the intersection of
Revenue Operations, GTM Engineering and commercial execution.
