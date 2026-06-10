# Google Merchant Center Feed Audit

Audit your Google Merchant Center feed and get an actionable, step-by-step guide to fix it. Improve your titles, GTINs, descriptions and taxonomy, then re-run the audit to track progress. A repeatable routine for feed hygiene and continuous Google Shopping optimization.

This is a custom Claude Skill. It runs a first-pass Google Merchant Center product feed audit and produces a practical readiness report for Google Shopping.

## What it checks

- Product identifiers: ID, brand, GTIN, MPN, item group ID and condition
- Product titles: clarity, product type, attributes and length
- Product descriptions: thin content, duplication, specs and use case
- Product type and taxonomy: hierarchy and category signals
- Images: main image, additional images, HTTPS and placeholder risk
- Commercial attributes: price, currency, sale price, availability, shipping and labels
- Policy and consistency risk: obvious claim, mismatch and landing page risks

## Supported files

- CSV
- TSV
- TXT with delimited product data
- XML or RSS-style product feeds
- ZIP files containing one of the formats above

## Main output

The skill creates a folder with:

- feed_readiness_report.html
- feed_readiness_report.json
- issue_samples.csv
- quick_wins.csv

Use the HTML report for human review.
Use the CSV files for prioritization and delegation.
The JSON file is mainly useful for technical workflows.

## The workflow

1. Export your feed and run the audit.
2. Read the HTML report: score, top issues, quick wins.
3. Work the 30-day roadmap, starting with the quick wins.
4. Re-run the audit and compare the score.
5. Repeat for ongoing feed hygiene.

## Important note

This is a first-pass audit tool. It is not an official Google tool and it does not replace Merchant Center diagnostics, policy review or expert feed QA.

---

Built by Spasimir Tsvetanov, PhD, DigitalPro.
Full programs and individual courses: https://digitalpro.bg/?dref=0229356hOungd2K7
For feedback, support, or a personal consulting session: spasimir.tsvetanov@gmail.com
