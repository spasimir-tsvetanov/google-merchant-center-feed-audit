---
name: google-merchant-center-feed-audit
description: Audit a Google Merchant Center product feed and generate a scored Google Shopping readiness report with issues, quick wins, title rewrites and a 30-day roadmap, delivered as a shareable artifact page plus HTML, JSON and CSV files. Use whenever the user uploads or points to a product feed (CSV, TSV, TXT, XML, RSS or ZIP) and wants it audited, checked, scored, fixed or improved - including "audit my feed", "why are my products getting disapproved", "is my feed ready for Google Shopping", "feed quality check", "title audit", "GTIN audit", "прегледай ми фийда", "одит на фийда", "защо ми отхвърля продуктите".
version: 1.2.0
author: Spasimir Tsvetanov, PhD
---

# Google Merchant Center Feed Audit

Use this skill when the user provides a product feed and wants it audited, checked, scored or improved for Google Shopping. This includes any request to analyze, review, audit, fix, optimize or check the health of a Merchant Center feed, a product feed export, a Shopping feed or a product catalog file.

Trigger on phrasing such as: "audit my feed", "check my Merchant Center feed", "is my feed ready for Google Shopping", "why are my products getting disapproved", "review my product feed", "feed quality check", "feed score", "title audit", "image audit", "GTIN audit", "taxonomy audit", "прегледай ми фийда", "одит на фийда", "защо ми отхвърля продуктите", or when the user uploads any CSV, TSV, TXT, XML or ZIP product feed and asks what is wrong with it or how to improve it.

## Goal

Produce a practical, first-pass Google Shopping readiness audit from a product feed export, then hand the user an actionable, step-by-step guide to fix it.

The skill answers:

- Is my product feed ready for Google Shopping?
- Which issues should I fix first?
- Which problems are quick wins?
- Which issues need a feed owner, developer, copywriter or performance specialist?
- After I fix things, did my score actually improve?

## What the skill produces

- Overall readiness score from 0 to 100: coverage points by area, minus visible penalty points for feed-wide blockers (a critical issue, or a high-severity issue on 25%+ of items)
- Category scores (identifiers, titles, descriptions, taxonomy, images, commercial, policy and consistency)
- Top issues and quick wins, each with affected count, owner and fix
- Checks that catch real-world feed problems: brand set to a domain or a generic word, invalid or duplicate GTINs, missing or mixed-format Google product category, brand missing from titles, ALL CAPS titles, duplicate titles, gender/age contradicting the title, pattern names in the colour field, missing apparel attributes and material, gift cards in the feed
- Stock now: how many products can serve right now. Out-of-stock items stay approved but do not serve in Shopping ads; the report counts products with no variant in stock (not showing at all) versus products still showing through other sizes. Out of stock is a snapshot of the export, not of when past clicks happened, so it is never scored as an error
- A suggested title for every item, in the feed's own title convention (for example `NAME | Brand COLOUR / SIZE` in capitals), adding only what the item's data supports: brand, gender word, product noun from product_type, colour, size
- Complete item lists, not samples: every item with its issues and suggested title, every item per issue, and a ready supplemental feed (id, title)
- 30-day roadmap framed as fix, re-run, compare
- An artifact page plus HTML, JSON, CSV and TSV files

## When to use

Use it for:

- Google Merchant Center feed exports (including the long bracketed column headers Merchant Center uses, e.g. `shipping(country:...)`)
- Shopify, WooCommerce, BigCommerce or custom product exports
- CSV, TSV, TXT, XML or RSS product feeds
- ZIP files containing one of the formats above
- Multi-market ecommerce feed snapshots

## How to run

The script is `scripts/feed_readiness_audit.py`, in the same folder as this SKILL.md. Run it with that folder's absolute path (the skill's base directory), not a path relative to the user's working folder. It needs only the Python standard library.

```bash
python "<skill base dir>/scripts/feed_readiness_audit.py" "path/to/feed.csv" --out "feed_audit_output" --focus "overall Google Shopping readiness"
```

ZIP exports work the same way (the largest feed file inside is used):

```bash
python "<skill base dir>/scripts/feed_readiness_audit.py" "path/to/feed.zip" --out "feed_audit_output"
```

Option: `--title-case keep|title` - `keep` (default) makes suggested titles follow the feed's own case, e.g. an ALL CAPS house style; `title` gives Title Case.

If the script is missing, say so plainly, point the user to the repository (https://github.com/spasimir-tsvetanov/google-merchant-center-feed-audit) to reinstall the skill, and do not present a hand-made audit as the skill's output.

## Output files

The script writes into `--out`:

- `feed_audit_artifact.html` - self-contained page for a Claude artifact (every item embedded, light and dark themes, no local paths)
- `feed_readiness_report.html` - the classic standalone HTML report
- `feed_readiness_report.json` - the scored summary, for technical workflows and before/after comparisons
- `all_items.csv` - every item: issues, current and suggested title, whether it can serve now
- `affected_items_by_issue.csv` - one row per issue and item, to filter by issue
- `title_rewrites.csv` - every item whose title gets a suggestion
- `title_supplemental_feed.tsv` - `id` + `title`, ready to upload as a Merchant Center supplemental data source
- `quick_wins.csv`

The CSV files are UTF-8 with a BOM, so Excel opens them correctly.

## Artifact version (default delivery)

Always deliver the audit as an artifact page as well as the files, unless the user asks for files only.

- **Claude Code / Cowork with an artifacts publishing tool** (for example `publish_files` from the claude-artifacts server): read that server's guide once per session, then publish `feed_audit_artifact.html` as the artifact's `index.html` with the title `<feed name> feed audit` and icon `chart`. Give the user the link. If the client refuses to attach the file (it can refuse files in a git-ignored folder such as `feed_audit_output/`), copy it to a non-ignored path in the working folder, publish that copy and delete it afterwards. When the user re-runs the audit after fixes, republish to the same artifact (same slug) so the link keeps working and the version history shows the progress.
- **Claude chat (claude.ai, desktop or mobile app)**: create an HTML artifact whose content is the full text of `feed_audit_artifact.html`, unchanged. Do not retype or summarise the data; the page renders everything from the embedded JSON.
- **No artifact support**: send `feed_audit_artifact.html` as a file; it opens in any browser.

The page has the score ledger, top issues, quick wins (with a copy-as-checklist button), what is out of stock and not showing now, suggested title examples (copy all as a supplemental feed), the roadmap and the complete item list: every item with its issues and suggested title, filterable by issue, searchable, paged, with a button that copies the filtered rows for a spreadsheet. The artifact viewer blocks downloads, so point the user to the CSV files for the same lists as files.

## How to respond to the user

After running the audit, give the artifact link (or show the artifact), then summarize:

1. Overall score and whether the feed is ready, risky or not ready. Mention any penalty points and why.
2. Top 5 issues.
3. Top 5 quick wins.
4. The recommended 30-day roadmap, framed as a re-run loop: fix, re-run the audit, compare the score, repeat.
5. Any data limitations, missing columns or parsing assumptions.

On stock, answer the question that matters: what can serve now (products with no variant in stock are not showing), not how many past clicks went to items that are out of stock today.

Be direct, specific and practical.
If the user also runs Google Ads (Shopping or PMax), suggest the google-ads-analysis skill after the feed is fixed - feed quality is upstream of campaign performance.
Do not invent product information that is not present in the feed (for example material values or GTINs).
Do not present this as an official Google audit.

Language: respond in the language of the user's prompt. If the prompt is Bulgarian, respond in Bulgarian. If the prompt is English, respond in English. The artifact page itself is in English.
