# CRM Revenue Leak Auditor — Quick Start

Version 0.1.0
Author: Kartikey Jain
License: MIT

## 1. Requirements

- Python 3.11 or newer.
- Internet access for initial dependency installation.
- Basic familiarity with the command line.

No CRM API keys, paid APIs, AI subscriptions or cloud
infrastructure are required.

## 2. Extract the downloaded ZIP

Open a terminal inside the extracted folder.

## 3. Create a dedicated virtual environment

macOS and Linux:

    python3 -m venv .venv
    source .venv/bin/activate

Windows PowerShell:

    py -3 -m venv .venv
    .venv\Scripts\Activate.ps1

## 4. Install the application

    python -m pip install crm_revenue_leak_auditor-0.1.0-py3-none-any.whl

Verify installation:

    crm-revenue-leak-auditor --version

Expected:

    CRM Revenue Leak Auditor 0.1.0

## 5. Run your first audit

Run the following as a single command:

    crm-revenue-leak-auditor --companies examples/hubspot_companies.csv --contacts examples/hubspot_contacts.csv --deals examples/hubspot_deals.csv --mapping config/hubspot_mapping.yaml --config config/audit_rules.yaml --audit-date 2026-12-11 --output demo-audit

Expected demonstration results:

- 30 CRM records assessed.
- 20 business audit findings.
- 17 unique flagged records.
- 4 quantified opportunities.
- USD 37,000 flagged opportunity value.
- EUR 15,000 flagged opportunity value.

These results use synthetic demonstration data.

## 6. Open your reports

Inside the demo-audit folder:

- audit_report.md: Executive summary.
- remediation.csv: Complete prioritised remediation actions.
- audit_results.json: Detailed structured audit results.

## 7. Audit your own CRM data

Export your companies, contacts or deals as UTF-8 CSV files.

Choose the appropriate mapping template in the config folder.

Ensure the CSV headers match the mapping.

Review audit_rules.yaml to configure:

- Required fields.
- Deal stages.
- Activity thresholds.
- Duplicate detection.
- Optional default currency.

Replace the example paths with your own CSV paths.

Omit --audit-date to audit as of today's date.
The fixed demonstration date is only for reproducing
the supplied example results.

Use a new output directory for each audit.

## 8. Important safeguards

- Your source CRM files are not modified.
- Generated reports may contain confidential information.
- Duplicate findings require human verification.
- Flagged opportunity value is not confirmed lost revenue.
- Currency totals are reported separately.
- Use a dedicated virtual environment.

## 9. Troubleshooting

Command not found:
Activate the virtual environment before running the auditor.

Missing record ID:
Check that your export includes the mapped record ID column.

Missing mapped columns:
Review the assessment limitations and adjust your export
or mapping configuration.

Output directory already exists:
Choose a different output directory.

Unknown deal stages:
Update the deal-stage mapping in audit_rules.yaml.

Installation problems:
Check your Python version and internet connection.

For additional command options:

    crm-revenue-leak-auditor --help

See README.md for technical details, methodology,
security considerations and known limitations.
