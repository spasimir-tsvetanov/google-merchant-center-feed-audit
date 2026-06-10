#!/usr/bin/env python3
"""
Google Merchant Center Feed Audit
Standard-library only feed audit for CSV, TSV, XML and ZIP exports.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import os
import re
import statistics
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
import xml.etree.ElementTree as ET

VALID_AVAILABILITY = {"in stock", "out of stock", "preorder", "backorder", "limited availability"}
PROMO_TERMS = ["free", "discount", "sale", "cheap", "best price", "promo", "deal", "limited offer"]
CLAIM_RISK_TERMS = ["cure", "treat", "treatment", "guaranteed", "miracle", "100% guaranteed", "heal", "diagnose"]
PLACEHOLDER_IMAGE_PATTERNS = ["placeholder", "no-image", "noimage", "coming-soon", "default", "dummy"]

FIELD_ALIASES = {
    "id": ["id", "item_id", "offer_id", "sku", "product_id", "g:id"],
    "title": ["title", "product_title", "name", "g:title"],
    "description": ["description", "product_description", "body_html", "body", "g:description"],
    "link": ["link", "product_url", "url", "handle", "g:link"],
    "image_link": ["image_link", "image", "main_image", "image_url", "featured_image", "g:image_link"],
    "additional_image_link": ["additional_image_link", "additional_images", "additional_image", "extra_image", "g:additional_image_link"],
    "price": ["price", "regular_price", "g:price"],
    "sale_price": ["sale_price", "compare_at_price", "discounted_price", "g:sale_price"],
    "availability": ["availability", "stock_status", "inventory_status", "g:availability"],
    "brand": ["brand", "vendor", "manufacturer", "g:brand"],
    "gtin": ["gtin", "barcode", "ean", "upc", "isbn", "g:gtin"],
    "mpn": ["mpn", "manufacturer_part_number", "g:mpn"],
    "condition": ["condition", "g:condition"],
    "google_product_category": ["google_product_category", "gpc", "google_category", "g:google_product_category"],
    "product_type": ["product_type", "category_path", "taxonomy", "product_category", "g:product_type"],
    "item_group_id": ["item_group_id", "group_id", "parent_id", "g:item_group_id"],
    "color": ["color", "colour", "g:color"],
    "size": ["size", "g:size"],
    "gender": ["gender", "g:gender"],
    "age_group": ["age_group", "g:age_group"],
    "material": ["material", "g:material"],
    "pattern": ["pattern", "g:pattern"],
    "shipping": ["shipping", "shipping_price", "g:shipping"],
    "shipping_label": ["shipping_label", "g:shipping_label"],
    "product_highlight": ["product_highlight", "product_highlights", "g:product_highlight"],
}


def norm_header(value: str) -> str:
    value = (value or "").strip().lower()
    value = value.replace(" ", "_").replace("-", "_")
    value = re.sub(r"[^a-z0-9_:]+", "", value)
    return value


def first_nonempty(row: Dict[str, str], keys: Iterable[str]) -> str:
    for key in keys:
        v = row.get(key)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return ""


def canonicalize_row(row: Dict[str, str]) -> Dict[str, str]:
    normalized = {norm_header(k): (v if v is not None else "") for k, v in row.items()}
    out: Dict[str, str] = {}
    for canonical, aliases in FIELD_ALIASES.items():
        out[canonical] = first_nonempty(normalized, [norm_header(a) for a in aliases])
    # Custom labels
    for i in range(5):
        out[f"custom_label_{i}"] = first_nonempty(normalized, [f"custom_label_{i}", f"g:custom_label_{i}"])
    out["_raw"] = json.dumps(normalized, ensure_ascii=False)
    return out


def detect_delimiter(sample: str, suffix: str) -> str:
    if suffix.lower() in [".tsv", ".txt"] and sample.count("\t") >= sample.count(","):
        return "\t"
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        return dialect.delimiter
    except Exception:
        return "\t" if sample.count("\t") > sample.count(",") else ","


def read_csv_like(path: Path) -> List[Dict[str, str]]:
    raw = path.read_bytes()
    for enc in ["utf-8-sig", "utf-8", "latin-1"]:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    sample = text[:5000]
    delim = detect_delimiter(sample, path.suffix)
    rows: List[Dict[str, str]] = []
    reader = csv.DictReader(text.splitlines(), delimiter=delim)
    for r in reader:
        rows.append(canonicalize_row(r))
    return rows


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def read_xml(path: Path) -> List[Dict[str, str]]:
    tree = ET.parse(path)
    root = tree.getroot()
    items = []
    for el in root.iter():
        if strip_ns(el.tag) in {"item", "entry", "product"}:
            items.append(el)
    if not items:
        # Try direct children as products
        items = list(root)
    rows = []
    for item in items:
        raw: Dict[str, str] = {}
        for child in item.iter():
            if child is item:
                continue
            tag = strip_ns(child.tag)
            text = (child.text or "").strip()
            if text and tag not in raw:
                raw[tag] = text
        if raw:
            rows.append(canonicalize_row(raw))
    return rows


def extract_feed_from_zip(path: Path) -> Path:
    tempdir = Path(tempfile.mkdtemp(prefix="feed_audit_zip_"))
    with zipfile.ZipFile(path, "r") as zf:
        zf.extractall(tempdir)
    candidates = []
    for p in tempdir.rglob("*"):
        if p.is_file() and p.suffix.lower() in [".csv", ".tsv", ".txt", ".xml"]:
            candidates.append(p)
    if not candidates:
        raise ValueError("ZIP file does not contain a supported feed file: CSV, TSV, TXT or XML.")
    candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
    return candidates[0]


def load_feed(path: Path) -> Tuple[List[Dict[str, str]], Path]:
    if path.suffix.lower() == ".zip":
        path = extract_feed_from_zip(path)
    if path.suffix.lower() == ".xml":
        return read_xml(path), path
    return read_csv_like(path), path


def pct(n: int, d: int) -> float:
    return round((n / d) * 100, 1) if d else 0.0


def has_value(row: Dict[str, str], field: str) -> bool:
    return bool((row.get(field) or "").strip())


def len_clean(value: str) -> int:
    return len(re.sub(r"\s+", " ", value or "").strip())


def parse_price(value: str) -> Optional[float]:
    if not value:
        return None
    m = re.search(r"[-+]?[0-9]+(?:[\.,][0-9]+)?", value.replace(" ", ""))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", "."))
    except Exception:
        return None


CURRENCY_RE = re.compile(r"(?<![A-Za-z])(?:[A-Z]{3})(?![A-Za-z])|[$\u20ac\u00a3\u00a5\u20bd\u0644\u0432]", re.UNICODE)


def has_currency(value: str) -> bool:
    """Google requires price to carry a currency (ISO 4217 code or symbol)."""
    if not value:
        return False
    return bool(CURRENCY_RE.search(value))


def is_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def contains_any(text: str, terms: List[str]) -> List[str]:
    t = (text or "").lower()
    return [term for term in terms if term in t]


def add_issue(issues: List[Dict[str, Any]], code: str, title: str, severity: str, impact: str, effort: str,
              count: int, total: int, recommendation: str, owner: str, sample_rows: List[Dict[str, str]]) -> None:
    if count <= 0:
        return
    issues.append({
        "code": code,
        "title": title,
        "severity": severity,
        "impact": impact,
        "effort": effort,
        "count": count,
        "affected_percent": pct(count, total),
        "recommendation": recommendation,
        "owner": owner,
        "samples": [sample_summary(r) for r in sample_rows[:25]],
    })


def sample_summary(row: Dict[str, str]) -> Dict[str, str]:
    return {
        "id": row.get("id", ""),
        "title": row.get("title", "")[:160],
        "product_type": row.get("product_type", "")[:120],
        "availability": row.get("availability", ""),
        "brand": row.get("brand", ""),
    }


def score_ratio(ratio: float, points: float) -> float:
    return max(0.0, min(points, ratio * points))


def title_quality(row: Dict[str, str]) -> Dict[str, Any]:
    title = row.get("title", "").strip()
    brand = row.get("brand", "").strip()
    product_type = row.get("product_type", "").strip()
    words = re.findall(r"[\w+]+", title.lower())
    problems = []
    if not title:
        problems.append("missing")
    if title and len_clean(title) < 30:
        problems.append("too_short")
    if len_clean(title) > 150:
        problems.append("too_long")
    if title and title.upper() == title and len(title) > 10:
        problems.append("all_caps")
    if title and contains_any(title, PROMO_TERMS):
        problems.append("promo_terms")
    if brand and title and brand.lower() not in title.lower():
        problems.append("brand_missing_from_title")
    if product_type and title:
        pt_tokens = [t for t in re.findall(r"[\w+]+", product_type.lower()) if len(t) > 3]
        if pt_tokens and not any(t in words for t in pt_tokens[-3:]):
            problems.append("product_type_not_reflected")
    if len(set(words)) < max(1, len(words) * 0.55) and len(words) > 6:
        problems.append("repetitive")
    return {"problems": problems, "length": len_clean(title)}


def description_quality(row: Dict[str, str]) -> Dict[str, Any]:
    desc = re.sub(r"<[^>]+>", " ", row.get("description", "") or "")
    desc = re.sub(r"\s+", " ", desc).strip()
    problems = []
    if not desc:
        problems.append("missing")
    if desc and len(desc) < 150:
        problems.append("thin")
    if desc and len(desc) < 300:
        problems.append("could_be_richer")
    if contains_any(desc, CLAIM_RISK_TERMS):
        problems.append("claim_risk_terms")
    if desc and len(set(desc.lower().split())) < 15 and len(desc.split()) > 30:
        problems.append("repetitive")
    specifics = bool(re.search(r"\d", desc)) or any(row.get(f) for f in ["size", "color", "material", "product_highlight"])
    if desc and not specifics:
        problems.append("lacks_specifics")
    return {"problems": problems, "length": len(desc)}


def improved_title(row: Dict[str, str]) -> str:
    """Build a stronger, Shopping-optimized title from the product's own data.

    Order follows Google Shopping best practice: Brand -> core product name ->
    key attributes (color, size, material) -> capacity/spec hints pulled from the
    description. Front-loads the most searched terms, stays under 150 chars, and
    never invents facts not present in the feed.
    """
    brand = (row.get("brand") or "").strip()
    # Strip trailing flags/emoji noise from brand (e.g. country flags)
    brand = re.sub(r"\s*[\U0001F1E6-\U0001F1FF]{2}\s*$", "", brand).strip()

    raw_title = (row.get("title") or "").strip()
    # A title of just "1" or empty is a placeholder; fall back to product type leaf
    core = raw_title if raw_title and raw_title != "1" else ""
    if not core:
        pt = (row.get("product_type") or "").strip()
        core = pt.split(">")[-1].strip() if pt else ""

    # Clean the core: drop the pipe-spam patterns brands often stuff in
    core = re.sub(r"\s*\|\s*", " ", core).strip()
    # Collapse repeated brand mentions inside the core
    if brand and brand.lower() in core.lower():
        core = re.sub(re.escape(brand), "", core, flags=re.IGNORECASE).strip(" |-")

    attrs = []
    for f in ["color", "size", "material", "pattern", "age_group", "gender"]:
        v = (row.get(f) or "").strip()
        if v and v.lower() not in core.lower():
            attrs.append(v)

    # Pull a capacity / weight / count hint from the description if present
    desc = (row.get("description") or "").strip()
    spec = ""
    if desc and desc != "1":
        m = re.search(r"\b\d+\s?(?:мл|ml|гр|г|g|kg|кг|л|l|бр|pcs|порции|дни|дневна)\b", desc, re.IGNORECASE)
        if m and m.group(0).lower() not in core.lower():
            spec = m.group(0)

    parts = []
    for p in [brand, core] + attrs + ([spec] if spec else []):
        p = (p or "").strip()
        if p and p.lower() not in " ".join(parts).lower():
            parts.append(p)

    title = " ".join(parts).strip()
    title = re.sub(r"\s{2,}", " ", title)
    return title[:150] if title else (raw_title[:150] or core[:150])


def analyze(rows: List[Dict[str, str]], focus: str = "overall Google Shopping readiness") -> Dict[str, Any]:
    total = len(rows)
    if total == 0:
        raise ValueError("No product rows found in the feed.")

    issues: List[Dict[str, Any]] = []

    # Coverage metrics
    coverage = {}
    for field in ["id", "title", "description", "link", "image_link", "price", "availability", "brand", "gtin", "mpn", "condition", "google_product_category", "product_type", "item_group_id", "additional_image_link", "sale_price", "shipping", "shipping_label"]:
        coverage[field] = pct(sum(1 for r in rows if has_value(r, field)), total)

    # Identifiers
    brand_rows = [r for r in rows if has_value(r, "brand")]
    gtin_rows = [r for r in rows if has_value(r, "gtin")]
    mpn_rows = [r for r in rows if has_value(r, "mpn")]
    cond_rows = [r for r in rows if has_value(r, "condition")]
    id_rows = [r for r in rows if has_value(r, "id")]

    identifiers_score = 0
    identifiers_score += score_ratio(len(id_rows) / total, 3)
    identifiers_score += score_ratio(len(brand_rows) / total, 5)
    identifiers_score += score_ratio(len(gtin_rows) / total, 8)
    identifiers_score += score_ratio(max(len(gtin_rows), len(mpn_rows)) / total, 2)
    identifiers_score += score_ratio(len(cond_rows) / total, 2)

    add_issue(issues, "missing_brand", "Missing brand values", "high", "high", "low", total - len(brand_rows), total,
              "Populate brand where it exists. Brand is a core product identity signal and helps comparison, filtering and matching.", "Marketing / Feed owner", [r for r in rows if not has_value(r, "brand")])
    add_issue(issues, "missing_gtin", "Missing GTIN values", "high", "high", "medium", total - len(gtin_rows), total,
              "Add GTIN/EAN/UPC for products that have official identifiers. If a product genuinely has no GTIN, make sure MPN and brand are populated.", "Feed owner / Operations", [r for r in rows if not has_value(r, "gtin")])
    add_issue(issues, "missing_id", "Missing product IDs", "critical", "high", "low", total - len(id_rows), total,
              "Every product needs a stable unique ID. Do not change IDs between feed updates unless the product is genuinely new.", "Feed owner / Developer", [r for r in rows if not has_value(r, "id")])

    # Duplicate IDs
    id_counts = Counter(r.get("id", "") for r in rows if has_value(r, "id"))
    dup_ids = {k for k, v in id_counts.items() if v > 1}
    add_issue(issues, "duplicate_ids", "Duplicate product IDs", "critical", "high", "medium", sum(1 for r in rows if r.get("id") in dup_ids), total,
              "Fix duplicate IDs. Product IDs should be stable and unique. Duplicate IDs can corrupt reporting and updates.", "Developer / Feed owner", [r for r in rows if r.get("id") in dup_ids])

    # Titles
    title_results = [(r, title_quality(r)) for r in rows]
    missing_title = [r for r, q in title_results if "missing" in q["problems"]]
    short_title = [r for r, q in title_results if "too_short" in q["problems"]]
    spam_title = [r for r, q in title_results if any(p in q["problems"] for p in ["all_caps", "promo_terms", "repetitive"])]
    brand_missing_title = [r for r, q in title_results if "brand_missing_from_title" in q["problems"]]
    pt_missing_title = [r for r, q in title_results if "product_type_not_reflected" in q["problems"]]

    title_score = 0
    title_score += score_ratio((total - len(missing_title)) / total, 4)
    title_score += score_ratio((total - len(short_title)) / total, 5)
    title_score += score_ratio((total - len(spam_title)) / total, 4)
    title_score += score_ratio((total - len(brand_missing_title)) / total, 3)
    title_score += score_ratio((total - len(pt_missing_title)) / total, 4)

    add_issue(issues, "thin_titles", "Product titles are too short or vague", "high", "high", "low", len(short_title), total,
              "Rewrite weak titles using brand + product type + product name + key attributes. Start with priority products.", "Marketing / Feed owner", short_title)
    add_issue(issues, "title_spam_risk", "Title spam or promotional wording", "medium", "medium", "low", len(spam_title), total,
              "Remove all-caps, repetitive wording and promotional claims from titles. Keep titles descriptive and shopper-friendly.", "Marketing / Copywriter", spam_title)
    add_issue(issues, "product_type_not_in_title", "Product type not reflected in title", "medium", "medium", "low", len(pt_missing_title), total,
              "Reflect the product type or core category in the title where it helps shoppers understand the product.", "Marketing / Feed owner", pt_missing_title)

    # Descriptions
    desc_results = [(r, description_quality(r)) for r in rows]
    missing_desc = [r for r, q in desc_results if "missing" in q["problems"]]
    thin_desc = [r for r, q in desc_results if "thin" in q["problems"]]
    weak_desc = [r for r, q in desc_results if any(p in q["problems"] for p in ["could_be_richer", "lacks_specifics"])]
    claim_risk_desc = [r for r, q in desc_results if "claim_risk_terms" in q["problems"]]

    desc_score = 0
    desc_score += score_ratio((total - len(missing_desc)) / total, 4)
    desc_score += score_ratio((total - len(thin_desc)) / total, 5)
    desc_score += score_ratio((total - len(weak_desc)) / total, 4)
    desc_score += score_ratio((total - len(claim_risk_desc)) / total, 2)

    add_issue(issues, "thin_descriptions", "Thin or missing descriptions", "high", "high", "medium", len(set(id(r) for r in missing_desc + thin_desc)), total,
              "Expand descriptions with product type, use case, key attributes, specifications and differentiators. Do not invent unsupported claims.", "Copywriter / Feed owner", missing_desc + thin_desc)
    add_issue(issues, "description_claim_risk", "Potentially risky claim language in descriptions", "medium", "medium", "medium", len(claim_risk_desc), total,
              "Review claim language against policy and landing page proof. Remove unsupported medical, guaranteed or exaggerated claims.", "Compliance / Copywriter", claim_risk_desc)

    # Taxonomy
    pt_rows = [r for r in rows if has_value(r, "product_type")]
    gpc_rows = [r for r in rows if has_value(r, "google_product_category")]
    deep_pt_rows = [r for r in pt_rows if ">" in r.get("product_type", "") or "/" in r.get("product_type", "")]
    custom_label_rows = [r for r in rows if any(has_value(r, f"custom_label_{i}") for i in range(5))]

    taxonomy_score = 0
    taxonomy_score += score_ratio(len(pt_rows) / total, 6)
    taxonomy_score += score_ratio(len(deep_pt_rows) / total, 4)
    taxonomy_score += score_ratio(len(gpc_rows) / total, 3)
    taxonomy_score += score_ratio(len(custom_label_rows) / total, 2)

    add_issue(issues, "missing_product_type", "Missing product type taxonomy", "high", "high", "medium", total - len(pt_rows), total,
              "Add product_type using your own business taxonomy. This helps reporting, segmentation and product-level strategy.", "Feed owner / Marketing", [r for r in rows if not has_value(r, "product_type")])
    add_issue(issues, "flat_product_type", "Product type is too flat", "medium", "medium", "medium", len(pt_rows) - len(deep_pt_rows), total,
              "Use a hierarchy such as Main Category > Subcategory > Product Line > Product Type instead of one-word categories.", "Feed owner", [r for r in pt_rows if r not in deep_pt_rows])
    add_issue(issues, "missing_google_product_category", "Missing Google product category", "medium", "medium", "medium", total - len(gpc_rows), total,
              "Map products to the most accurate Google product category. Numeric category IDs are acceptable if they are accurate.", "Feed owner", [r for r in rows if not has_value(r, "google_product_category")])

    # Images
    image_rows = [r for r in rows if has_value(r, "image_link")]
    image_url_rows = [r for r in image_rows if is_url(r.get("image_link", ""))]
    image_https_rows = [r for r in image_rows if r.get("image_link", "").startswith("https://")]
    add_image_rows = [r for r in rows if has_value(r, "additional_image_link")]
    placeholder_rows = [r for r in image_rows if contains_any(r.get("image_link", ""), PLACEHOLDER_IMAGE_PATTERNS)]

    image_score = 0
    image_score += score_ratio(len(image_rows) / total, 4)
    image_score += score_ratio(len(image_url_rows) / total, 3)
    image_score += score_ratio(len(image_https_rows) / total, 2)
    image_score += score_ratio(len(add_image_rows) / total, 4)
    image_score += score_ratio((total - len(placeholder_rows)) / total, 2)

    add_issue(issues, "missing_main_image", "Missing main image links", "critical", "high", "medium", total - len(image_rows), total,
              "Add a valid main image URL for every product. Product discovery and Shopping performance depend heavily on visual quality.", "Feed owner / Designer", [r for r in rows if not has_value(r, "image_link")])
    add_issue(issues, "missing_additional_images", "Missing additional images", "medium", "medium", "medium", total - len(add_image_rows), total,
              "Add additional product images and lifestyle images for priority products. Visual coverage helps shoppers compare products.", "Designer / Feed owner", [r for r in rows if not has_value(r, "additional_image_link")])
    add_issue(issues, "image_url_risk", "Image URL quality issues", "medium", "medium", "low", len(image_rows) - len(image_url_rows) + len(placeholder_rows), total,
              "Check invalid image URLs and placeholder patterns. Replace placeholder or default images with real product visuals.", "Developer / Designer", [r for r in image_rows if r not in image_url_rows or r in placeholder_rows])

    # Commercial data
    price_rows = [r for r in rows if parse_price(r.get("price", "")) is not None]
    currency_rows = [r for r in price_rows if has_currency(r.get("price", ""))]
    availability_rows = [r for r in rows if has_value(r, "availability")]
    valid_avail_rows = [r for r in availability_rows if r.get("availability", "").strip().lower() in VALID_AVAILABILITY]
    sale_rows = [r for r in rows if parse_price(r.get("sale_price", "")) is not None]
    shipping_rows = [r for r in rows if has_value(r, "shipping") or has_value(r, "shipping_label")]
    link_rows = [r for r in rows if is_url(r.get("link", ""))]

    sale_inconsistent = []
    for r in sale_rows:
        p = parse_price(r.get("price", ""))
        sp = parse_price(r.get("sale_price", ""))
        if p is not None and sp is not None and sp >= p:
            sale_inconsistent.append(r)

    commercial_score = 0
    commercial_score += score_ratio(len(price_rows) / total, 2)
    commercial_score += score_ratio(len(currency_rows) / max(1, len(price_rows)), 1) if price_rows else 1
    commercial_score += score_ratio(len(valid_avail_rows) / total, 2)
    commercial_score += score_ratio((len(sale_rows) - len(sale_inconsistent)) / max(1, len(sale_rows)), 2) if sale_rows else 2
    commercial_score += score_ratio(len(shipping_rows) / total, 2)
    commercial_score += score_ratio(len(link_rows) / total, 1)

    add_issue(issues, "missing_price", "Missing or invalid price", "critical", "high", "medium", total - len(price_rows), total,
              "Fix missing or invalid prices before scaling Shopping campaigns. Price quality is basic commercial trust.", "Feed owner / Developer", [r for r in rows if parse_price(r.get("price", "")) is None])
    add_issue(issues, "missing_currency", "Price is missing a currency", "high", "high", "low", len(price_rows) - len(currency_rows), total,
              "Every price must include a currency, either an ISO 4217 code such as EUR or a symbol. Example: 18.60 EUR.", "Feed owner / Developer", [r for r in price_rows if not has_currency(r.get("price", ""))])
    add_issue(issues, "invalid_availability", "Missing or non-standard availability", "high", "high", "medium", total - len(valid_avail_rows), total,
              "Use standard availability values such as in stock, out of stock, preorder or backorder. Keep it synced with the website.", "Feed owner / Operations", [r for r in rows if r not in valid_avail_rows])
    add_issue(issues, "sale_price_inconsistent", "Sale price is not lower than price", "medium", "medium", "low", len(sale_inconsistent), total,
              "Review sale_price values. Sale price should normally be lower than the regular price.", "Feed owner", sale_inconsistent)
    add_issue(issues, "missing_shipping_signal", "Missing shipping signal", "medium", "medium", "medium", total - len(shipping_rows), total,
              "Add shipping rules in Merchant Center or shipping labels in the feed where useful for segmentation and transparency.", "Feed owner / Operations", [r for r in rows if r not in shipping_rows])

    # Policy/consistency risk
    claim_rows = [r for r in rows if contains_any((r.get("title", "") + " " + r.get("description", "")), CLAIM_RISK_TERMS)]
    missing_critical = [r for r in rows if not all(has_value(r, f) for f in ["id", "title", "link", "image_link", "price", "availability"])]
    policy_score = 0
    policy_score += score_ratio((total - len(claim_rows)) / total, 2)
    policy_score += score_ratio((total - len(missing_critical)) / total, 3)
    add_issue(issues, "critical_field_gaps", "Missing critical Shopping fields", "critical", "high", "medium", len(missing_critical), total,
              "Ensure every product has ID, title, link, image, price and availability. These are baseline feed quality requirements.", "Feed owner / Developer", missing_critical)
    add_issue(issues, "claim_risk", "Potential claim or policy wording risk", "medium", "medium", "medium", len(claim_rows), total,
              "Review exaggerated, medical or guaranteed-result wording. Align feed copy with policy and landing page proof.", "Compliance / Copywriter", claim_rows)

    scores = {
        "product_identifiers": round(identifiers_score, 1),
        "product_titles": round(title_score, 1),
        "product_descriptions": round(desc_score, 1),
        "taxonomy": round(taxonomy_score, 1),
        "images": round(image_score, 1),
        "commercial_attributes": round(commercial_score, 1),
        "policy_and_consistency_risk": round(policy_score, 1),
    }
    max_scores = {
        "product_identifiers": 20,
        "product_titles": 20,
        "product_descriptions": 15,
        "taxonomy": 15,
        "images": 15,
        "commercial_attributes": 10,
        "policy_and_consistency_risk": 5,
    }
    overall = round(sum(scores.values()), 1)

    if overall >= 85:
        verdict = "Strong feed foundation"
    elif overall >= 70:
        verdict = "Good foundation with fixable gaps"
    elif overall >= 55:
        verdict = "Risky feed - improve before scaling"
    else:
        verdict = "Not ready for serious Shopping scale"

    severity_weight = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    impact_weight = {"high": 3, "medium": 2, "low": 1}
    effort_weight = {"low": 3, "medium": 2, "high": 1}
    for issue in issues:
        issue["priority_score"] = round(
            severity_weight.get(issue["severity"], 1) * 3
            + impact_weight.get(issue["impact"], 1) * 2
            + (issue["affected_percent"] / 20)
            + effort_weight.get(issue["effort"], 1),
            2,
        )
    issues.sort(key=lambda x: x["priority_score"], reverse=True)

    quick_wins = [i for i in issues if i["effort"] in {"low", "medium"}]
    quick_wins.sort(key=lambda x: (impact_weight.get(x["impact"], 1), x["affected_percent"], effort_weight.get(x["effort"], 1)), reverse=True)

    # Product type summary
    by_pt: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for r in rows:
        pt = r.get("product_type", "").strip() or "[missing product_type]"
        by_pt[pt].append(r)
    product_type_summary = []
    for pt, items in sorted(by_pt.items(), key=lambda kv: len(kv[1]), reverse=True)[:25]:
        oos = sum(1 for r in items if r.get("availability", "").lower().strip() == "out of stock")
        product_type_summary.append({"product_type": pt, "products": len(items), "out_of_stock": oos, "out_of_stock_percent": pct(oos, len(items))})

    # Title rewrite examples
    weak_title_rows = short_title + pt_missing_title + brand_missing_title
    seen_ids = set()
    title_rewrites = []
    for r in weak_title_rows:
        rid = r.get("id") or r.get("title")
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        title_rewrites.append({
            "id": r.get("id", ""),
            "current_title": r.get("title", ""),
            "suggested_structure": improved_title(r),
        })
        if len(title_rewrites) >= 10:
            break

    roadmap = build_roadmap(issues)

    return {
        "focus": focus,
        "total_products": total,
        "overall_score": overall,
        "verdict": verdict,
        "scores": scores,
        "max_scores": max_scores,
        "coverage": coverage,
        "top_issues": issues[:10],
        "quick_wins": quick_wins[:10],
        "product_type_summary": product_type_summary,
        "title_rewrite_examples": title_rewrites,
        "roadmap": roadmap,
        "all_issues": issues,
    }


def build_roadmap(issues: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    top = issues[:8]
    week1 = "Run baseline audit, review Merchant Center diagnostics, confirm target country, shipping, returns and CSS setup where relevant."
    week2_items = [i["title"] for i in top if i["owner"].lower().find("feed") >= 0 or "identifier" in i["code"] or "taxonomy" in i["code"]]
    week3_items = [i["title"] for i in top if "image" in i["code"] or "description" in i["code"] or "title" in i["code"]]
    week4 = "Re-run audit, compare score, launch controlled Shopping/PMax test, monitor product-level conversion value and search term quality."
    return [
        {"period": "Week 1", "focus": "Baseline and diagnostics", "actions": week1},
        {"period": "Week 2", "focus": "Feed data fixes", "actions": "; ".join(week2_items[:5]) or "Fix missing identifiers, product type and commercial attributes."},
        {"period": "Week 3", "focus": "Content and visual upgrades", "actions": "; ".join(week3_items[:5]) or "Improve titles, descriptions, main images and additional image coverage."},
        {"period": "Week 4", "focus": "Retest and launch", "actions": week4},
    ]


def write_csv(path: Path, rows: List[Dict[str, Any]], fields: List[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fields})


def bar_color(value: float, maximum: float) -> str:
    pct = (value / maximum * 100) if maximum else 0
    if pct >= 70:
        return "bar-green"
    if pct >= 40:
        return "bar-orange"
    return "bar-red"


def render_html(report: Dict[str, Any]) -> str:
    def esc(v: Any) -> str:
        return html.escape(str(v if v is not None else ""))

    score_rows = "".join(
        f"<tr><td>{esc(k.replace('_', ' ').title())}</td><td>{esc(v)} / {esc(report['max_scores'][k])}</td><td><div class='bar'><span class='{bar_color(v, report['max_scores'][k])}' style='width:{min(100, (v/report['max_scores'][k])*100):.0f}%'></span></div></td></tr>"
        for k, v in report["scores"].items()
    )
    issue_rows = "".join(
        f"<tr><td><strong>{esc(i['title'])}</strong><br><small>{esc(i['code'])}</small></td><td>{esc(i['severity'])}</td><td>{esc(i['affected_percent'])}%</td><td>{esc(i['impact'])}</td><td>{esc(i['effort'])}</td><td>{esc(i['recommendation'])}</td></tr>"
        for i in report["top_issues"][:10]
    )
    qw_rows = "".join(
        f"<tr><td>{esc(i['title'])}</td><td>{esc(i['affected_percent'])}%</td><td>{esc(i['recommendation'])}</td><td>{esc(i['owner'])}</td></tr>"
        for i in report["quick_wins"][:10]
    )
    pt_rows = "".join(
        f"<tr><td>{esc(p['product_type'])}</td><td>{esc(p['products'])}</td><td>{esc(p['out_of_stock_percent'])}%</td></tr>"
        for p in report["product_type_summary"][:15]
    )
    rewrite_rows = "".join(
        f"<tr><td>{esc(r['id'])}</td><td>{esc(r['current_title'])}</td><td>{esc(r['suggested_structure'])}</td></tr>"
        for r in report["title_rewrite_examples"][:10]
    )
    roadmap_rows = "".join(
        f"<tr><td>{esc(r['period'])}</td><td>{esc(r['focus'])}</td><td>{esc(r['actions'])}</td></tr>"
        for r in report["roadmap"]
    )

    return f"""<!doctype html>
<html lang='en'>
<head>
<meta charset='utf-8'>
<title>Google Merchant Center Feed Audit Report</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Google+Sans:wght@400;500;700&family=Google+Sans+Text:wght@400;500;700&display=swap');
:root {{
  --blue: #1a73e8;
  --blue-dark: #1558b0;
  --blue-soft: #e8f0fe;
  --ink: #202124;
  --muted: #5f6368;
  --line: #e0e3e7;
  --green: #1e8e3e;
  --orange: #f29900;
  --red: #d93025;
}}
body {{ font-family: 'Google Sans Text', 'Google Sans', Roboto, Arial, sans-serif; margin: 40px; color: var(--ink); line-height: 1.5; background: #fff; }}
h1, h2, .score {{ font-family: 'Google Sans', Roboto, Arial, sans-serif; }}
.header {{ border-bottom: 3px solid var(--blue); padding-bottom: 18px; margin-bottom: 26px; }}
h2 {{ color: var(--blue-dark); margin-top: 34px; }}
.score {{ font-size: 64px; font-weight: 700; color: var(--blue); }}
.verdict {{ font-size: 22px; margin-top: 8px; font-weight: 500; }}
.grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin: 20px 0; }}
.card {{ border: 1px solid var(--line); border-radius: 12px; padding: 16px; background: #fafbfc; }}
table {{ width: 100%; border-collapse: collapse; margin: 16px 0 30px; }}
th, td {{ border-bottom: 1px solid var(--line); padding: 10px; text-align: left; vertical-align: top; }}
th {{ background: var(--blue-soft); color: var(--blue-dark); font-weight: 500; }}
.bar {{ width: 100%; height: 10px; background: #eef1f4; border-radius: 999px; overflow: hidden; }}
.bar span {{ display:block; height:100%; background: var(--blue); }}
.bar span.bar-green {{ background: var(--green); }}
.bar span.bar-orange {{ background: var(--orange); }}
.bar span.bar-red {{ background: var(--red); }}
small {{ color: var(--muted); }}
.badge {{ display:inline-block; padding:5px 11px; border-radius: 999px; background: var(--blue); color:#fff; font-size:12px; font-weight: 500; letter-spacing: 0.2px; }}
.footer {{ color: var(--muted); font-size: 12.5px; border-top: 1px solid var(--line); padding-top: 16px; margin-bottom: 0; line-height: 1.6; }}
.branded-footer {{ margin-top: 20px; padding: 18px 22px; background: var(--blue-soft); border: 1px solid #d2e3fc; border-radius: 10px; font-size: 13px; color: var(--ink); line-height: 1.65; }}
.branded-footer a {{ color: var(--blue-dark); font-weight: 500; text-decoration: underline; }}
.branded-footer p {{ margin: 6px 0; }}
.branded-footer p:first-child {{ margin-top: 0; }}
.branded-footer p:last-child {{ margin-bottom: 0; }}
</style>
</head>
<body>
<div class='header'>
<div class='badge'>Google Merchant Center Feed Audit</div>
<h1>Google Merchant Center Feed Audit Report</h1>
<div class='score'>{esc(report['overall_score'])}/100</div>
<div class='verdict'>{esc(report['verdict'])}</div>
<p>Products analyzed: <strong>{esc(report['total_products'])}</strong> · Focus: {esc(report.get('focus','overall'))}</p>
</div>

<h2>Score breakdown</h2>
<table><tr><th>Area</th><th>Score</th><th>Visual</th></tr>{score_rows}</table>

<h2>Top issues</h2>
<table><tr><th>Issue</th><th>Severity</th><th>Affected</th><th>Impact</th><th>Effort</th><th>Recommendation</th></tr>{issue_rows}</table>

<h2>Quick wins</h2>
<table><tr><th>Quick win</th><th>Affected</th><th>Recommendation</th><th>Owner</th></tr>{qw_rows}</table>

<h2>Product type summary</h2>
<table><tr><th>Product type</th><th>Products</th><th>Out of stock</th></tr>{pt_rows}</table>

<h2>Title rewrite examples</h2>
<table><tr><th>ID</th><th>Current title</th><th>Suggested structure</th></tr>{rewrite_rows}</table>

<h2>30-day roadmap</h2>
<table><tr><th>Period</th><th>Focus</th><th>Actions</th></tr>{roadmap_rows}</table>

<div class='footer'>
<p>This report is a first-pass diagnostic. It does not replace Merchant Center diagnostics, policy review or expert feed management.</p>
</div>

<div class='branded-footer'>
<p>Generated with the <strong>Google Merchant Center Feed Audit</strong> by Spasimir Tsvetanov, PhD, DigitalPro.</p>
<p>Full programs and individual courses: <a href='https://digitalpro.bg/?dref=0229356hOungd2K7' target='_blank'>Spasimir Tsvetanov at DigitalPro</a></p>
<p>For feedback, support, or a <strong>personal consulting session</strong>, reach out at <a href='mailto:spasimir.tsvetanov@gmail.com'>spasimir.tsvetanov@gmail.com</a></p>
</div>
</body></html>"""


def save_outputs(report: Dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "feed_readiness_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "feed_readiness_report.html").write_text(render_html(report), encoding="utf-8")

    sample_rows = []
    for issue in report["all_issues"]:
        for s in issue.get("samples", [])[:10]:
            sample_rows.append({
                "issue_code": issue["code"],
                "issue_title": issue["title"],
                "severity": issue["severity"],
                "id": s.get("id", ""),
                "title": s.get("title", ""),
                "product_type": s.get("product_type", ""),
                "recommendation": issue["recommendation"],
            })
    write_csv(out_dir / "issue_samples.csv", sample_rows, ["issue_code", "issue_title", "severity", "id", "title", "product_type", "recommendation"])

    qw_rows = [{
        "quick_win": i["title"],
        "affected_percent": i["affected_percent"],
        "impact": i["impact"],
        "effort": i["effort"],
        "owner": i["owner"],
        "recommendation": i["recommendation"],
    } for i in report["quick_wins"]]
    write_csv(out_dir / "quick_wins.csv", qw_rows, ["quick_win", "affected_percent", "impact", "effort", "owner", "recommendation"])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit a Merchant Center product feed for Google Shopping readiness.")
    parser.add_argument("feed", help="Path to CSV, TSV, TXT, XML or ZIP feed export")
    parser.add_argument("--out", default="feed_audit_output", help="Output folder")
    parser.add_argument("--focus", default="overall Google Shopping readiness", help="Audit focus")
    args = parser.parse_args(argv)

    feed_path = Path(args.feed).expanduser().resolve()
    if not feed_path.exists():
        print(f"Feed file not found: {feed_path}", file=sys.stderr)
        return 2
    try:
        rows, actual_path = load_feed(feed_path)
        report = analyze(rows, args.focus)
        report["input_file"] = str(feed_path)
        report["parsed_file"] = str(actual_path)
        save_outputs(report, Path(args.out).expanduser().resolve())
        print(f"Feed readiness score: {report['overall_score']}/100 - {report['verdict']}")
        print(f"Products analyzed: {report['total_products']}")
        print(f"Report written to: {Path(args.out).expanduser().resolve() / 'feed_readiness_report.html'}")
        print("Top issues:")
        for issue in report["top_issues"][:5]:
            print(f"- {issue['title']} ({issue['affected_percent']}% affected) - {issue['recommendation']}")
        return 0
    except Exception as e:
        print(f"Audit failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
