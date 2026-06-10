---
name: Google Merchant Center Feed Audit
description: Audit a Google Merchant Center product feed and generate a scored Google Shopping readiness report with issues, quick wins, title rewrites and a 30-day roadmap. Attach or provide the feed file path.
version: 1.0.0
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

- Overall readiness score from 0 to 100
- Category scores (identifiers, titles, descriptions, taxonomy, images, commercial, policy)
- Top issues hurting feed quality
- Top quick wins
- Product-level issue samples
- Out-of-stock analysis by product type
- Suggested title rewrites for weak titles
- 30-day improvement roadmap
- HTML, JSON and CSV outputs

## When to use

Use it for:

- Google Merchant Center feed exports
- Shopify, WooCommerce, BigCommerce or custom product exports
- CSV, TSV, TXT, XML or RSS product feeds
- ZIP files containing one of the formats above
- Multi-market ecommerce feed snapshots

## How to run

Find the feed file in the working folder and run:

```bash
python google-merchant-center-feed-audit/scripts/feed_readiness_audit.py "path/to/feed.csv" --out "feed_audit_output" --focus "overall Google Shopping readiness"
```

For ZIP exports:

```bash
python google-merchant-center-feed-audit/scripts/feed_readiness_audit.py "path/to/feed.zip" --out "feed_audit_output"
```

## Output files

The script writes:

- `feed_readiness_report.html`
- `feed_readiness_report.json`
- `issue_samples.csv`
- `quick_wins.csv`

## How to respond to the user

After running the audit, summarize:

1. Overall score and whether the feed is ready, risky or not ready.
2. Top 5 issues.
3. Top 5 quick wins.
4. The recommended 30-day roadmap, framed as a re-run loop: fix, re-run the audit, compare the score, repeat.
5. Any data limitations, missing columns or parsing assumptions.

Be direct, specific and practical.
Do not invent product information that is not present in the feed.
Do not present this as an official Google audit.

Language: respond in the language of the user's prompt. If the prompt is Bulgarian, respond in Bulgarian. If the prompt is English, respond in English.
