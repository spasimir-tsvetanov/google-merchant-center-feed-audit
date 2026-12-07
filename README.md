# Google Merchant Center Feed Audit

Audit your Google Merchant Center feed and get an actionable, step-by-step guide to fix it. Improve your titles, GTINs, descriptions and taxonomy, then re-run the audit to track progress. A repeatable routine for feed hygiene and continuous Google Shopping optimization.

This is a custom Claude Skill. It runs a first-pass Google Merchant Center product feed audit and produces a practical readiness report for Google Shopping.

## What it checks

- Product identifiers: ID, brand (including a domain or generic word used as brand), GTIN validity and duplicates, MPN, item group ID and condition
- Product titles: clarity, product type, attributes and length
- Product descriptions: thin content, duplication, specs and use case
- Product type and taxonomy: hierarchy and category signals
- Images: main image, additional images, HTTPS and placeholder risk
- Commercial attributes: price, currency, sale price, availability, shipping and labels
- Policy and consistency risk: claim wording, gender/age contradicting the title, pattern names in colour, missing apparel attributes and material, gift cards in the feed
- Stock: out-of-stock share by product type, and the clicks spent on out-of-stock items when the export has a clicks column

## Supported files

- CSV
- TSV
- TXT with delimited product data
- XML or RSS-style product feeds
- ZIP files containing one of the formats above

## Install

One skill folder serves every Claude surface. Nothing is duplicated:

```
.claude-plugin/plugin.json                     plugin manifest (Claude Code, plugin catalogs)
skills/google-merchant-center-feed-audit/      the skill itself
  SKILL.md
  prompts.md
  scripts/feed_readiness_audit.py
  scripts/artifact_template.html
dist/google-merchant-center-feed-audit.zip     the same folder, zipped for Claude chat
tools/build_skill_zip.py                       rebuilds the ZIP
```

- **Claude chat (claude.ai, desktop, mobile):** download `dist/google-merchant-center-feed-audit.zip` and upload it under Settings > Capabilities > Skills. Code execution must be on.
- **Claude Code / plugin catalog:** add this repository as a plugin. The manifest points the catalog at `skills/`, so the script travels with `SKILL.md`.
- **Claude Code, skill only:** copy `skills/google-merchant-center-feed-audit/` into `~/.claude/skills/`.

After changing anything in the skill folder, run `python tools/build_skill_zip.py` and commit the new ZIP with it.

## Main output

The skill creates a folder with:

- feed_audit_artifact.html (a self-contained page Claude publishes or shows as an artifact)
- feed_readiness_report.html
- feed_readiness_report.json
- issue_samples.csv
- quick_wins.csv

By default Claude delivers the audit as an artifact page: the score ledger, top issues, quick wins, stock by product type, title rewrites and roadmap, with copy buttons and a filterable list of affected items. Re-running after fixes republishes the same page, so its version history shows the progress.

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
