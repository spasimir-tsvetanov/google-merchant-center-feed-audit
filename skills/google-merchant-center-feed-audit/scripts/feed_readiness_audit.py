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
    "availability_date": ["availability_date", "g:availability_date"],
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
    "identifier_exists": ["identifier_exists", "g:identifier_exists"],
    "clicks": ["all_clicks", "clicks"],
}

GENERIC_BRANDS = {"clearance", "sale", "default", "n/a", "na", "none", "unknown", "generic", "test", "outlet",
                  "new", "other", "no brand", "nobrand", "brand", "unbranded", "-", "null"}
PATTERN_WORDS = {"floral", "geometric", "print", "printed", "stripe", "stripes", "striped", "plaid", "paisley", "camo",
                 "camouflage", "abstract", "tropical", "pattern", "patterned", "assorted", "various", "check", "checked"}
FEMALE_RE = re.compile(r"\b(women(?:['’]?s)?|womens|ladies|lady|female|girls?(?:['’])?)\b", re.I)
MALE_RE = re.compile(r"\b(men(?:['’]?s)?|mens|male|boys?(?:['’])?)\b", re.I)
KIDS_RE = re.compile(r"\b(kids?|girls?|boys?|toddlers?|youth|baby|infants?)\b", re.I)
GIFT_CARD_RE = re.compile(r"\b(e-?gift ?cards?|gift ?cards?|gift ?certificates?|gift ?vouchers?)\b", re.I)
PRODUCT_NOUN_RE = re.compile(
    r"\b(t-?shirts?|tees?|shirts?|polos?|tops?|dress(?:es)?|hoodies?|quarter zip|pullovers?|shorts?|trunks?|"
    r"boardshorts?|pants?|jackets?|hats?|caps?|bags?|totes?|flasks?|briefs?|boxers?|skirts?|rompers?|onesies?|"
    r"sweaters?|sweatshirts?|blouses?|tanks?|vests?|socks?|masks?|bottles?|tumblers?|towels?|button front|"
    r"button down|swimsuits?|bikinis?|leggings?|jeans|shoes?|sneakers?|sandals?|boots?)\b", re.I)
AUDIENCE_WORD_RE = re.compile(r"\b(men['’]?s|mens|women['’]?s|womens|ladies|girls['’]?|boys['’]?|kids['’]?|"
                              r"toddlers?|youth|unisex|baby|infants?)(?=\s|$)", re.I)
ACCESSORY_RE = re.compile(r"\b(hats?|caps?|bags?|totes?|flasks?|bottles?|tumblers?|towels?|masks?|wallets?|keychains?|stickers?|mugs?)\b", re.I)
SIZE_RE = re.compile(r"^(?:\d?X{0,4}[SL]|XXS|XS|M|S|L|\d{1,3}(?:\.\d)?|\d+[-/]\d+|\d+T|\d+X|ONE SIZE|OS|OSFA|[SML]/[SML]|(?:SMALL|MEDIUM|LARGE)|\d{2}W? ?X? ?\d{0,2}L?)$", re.I)
KEEP_UPPER = {"NFL", "MLB", "NCAA", "NBA", "NHL", "MLS", "USA", "UK", "EU", "XS", "XXS", "S", "M", "L", "XL", "XXL",
              "XXXL", "UV", "UPF", "LED", "USB", "TV", "DIY", "II", "III", "IV"}


def norm_header(value: str) -> str:
    value = (value or "").strip().lower()
    # Merchant Center exports describe sub-attributes in brackets, e.g. "shipping(country:price:...)"
    value = re.sub(r"\(.*?\)", "", value).strip()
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


def without(a: List[Dict[str, str]], b: List[Dict[str, str]]) -> List[Dict[str, str]]:
    ids = {id(x) for x in b}
    return [r for r in a if id(r) not in ids]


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
    """Whole-word match, so 'sale' does not hit 'wholesale' and 'free' does not hit 'freedom'."""
    t = (text or "").lower()
    return [term for term in terms if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", t)]


def brand_key(brand: str) -> str:
    b = (brand or "").strip().lower()
    b = re.sub(r"^(https?://)?(www\.)?", "", b)
    b = re.sub(r"\.(com|net|org|co|eu|bg|de|uk|shop|store|online|us|ca|au|fr|it|es|nl|ro|gr)(\.[a-z]{2})?/?$", "", b)
    return re.sub(r"[^a-z0-9]", "", b)


def is_invalid_brand(brand: str) -> bool:
    b = (brand or "").strip().lower()
    if not b:
        return False
    if b in GENERIC_BRANDS:
        return True
    return bool(re.match(r"^(https?://|www\.)", b) or re.search(r"\.[a-z]{2,6}/?$", b))


def gtin_valid(g: str) -> bool:
    g = (g or "").strip()
    if not g.isdigit() or len(g) not in (8, 12, 13, 14):
        return False
    d = [int(c) for c in g.zfill(14)]
    s = sum(x * (3 if i % 2 == 0 else 1) for i, x in enumerate(d[:-1]))
    return (10 - s % 10) % 10 == d[-1]


def smart_case(text: str) -> str:
    """Turn ALL CAPS into Title Case, keeping league names, sizes and codes upper-case."""
    small = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}

    def fix(m: "re.Match[str]") -> str:
        w = m.group(0)
        bare = re.sub(r"['’]S$", "", w)
        if re.fullmatch(r"\d+[A-Z]{2,}", w) and not re.fullmatch(r"\d*X+[SL]", w):
            return re.sub(r"[A-Z]+", lambda m: m.group(0).lower(), w)  # 49ERS -> 49ers, 50TH -> 50th; 2XL stays
        if bare in KEEP_UPPER or any(c.isdigit() for c in w):
            return w
        if w.lower() in small and m.start() > 0:
            return w.lower()
        return w[0] + w[1:].lower()

    return re.sub(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?", fix, text)


def display_brand(rows: List[Dict[str, str]]) -> Dict[str, str]:
    """Map raw brand values to the spelling the feed itself uses in titles (e.g. reynspooner.com -> Reyn Spooner).
    Never invents a name: if no title spells it out, the raw value is kept."""
    out: Dict[str, str] = {}
    for raw in Counter(r.get("brand", "") for r in rows):
        key = brand_key(raw)
        out[raw] = raw
        if not key or not is_invalid_brand(raw):
            continue
        spellings: Counter = Counter()
        for r in rows:
            t = r.get("title", "")
            words = re.findall(r"[A-Za-z0-9]+", t)
            for i in range(len(words)):
                acc = ""
                for j in range(i, min(i + 4, len(words))):
                    acc += words[j].lower()
                    if acc == key:
                        spellings[" ".join(words[i:j + 1])] += 1
                    if len(acc) >= len(key):
                        break
            if sum(spellings.values()) > 200:
                break
        if spellings:
            out[raw] = spellings.most_common(1)[0][0]
    return out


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
        # Every affected row (index into the feed), for the full item lists; not written to the JSON report
        "item_index": list(dict.fromkeys(r["_i"] for r in sample_rows if "_i" in r)),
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
    bk = brand_key(brand)
    if bk and title and bk not in re.sub(r"[^a-z0-9]", "", title.lower()):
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


def improved_title(row: Dict[str, str], brand_display: Optional[Dict[str, str]] = None) -> str:
    """Build a stronger, Shopping-optimized title from the product's own data.

    Order follows Google Shopping best practice: Brand -> gender -> core product name ->
    key attributes (color, size, material) -> capacity/spec hints pulled from the
    description. Front-loads the most searched terms, stays under 150 chars, and
    never invents facts not present in the feed.
    """
    raw_brand = (row.get("brand") or "").strip()
    brand = (brand_display or {}).get(raw_brand, raw_brand)
    if is_invalid_brand(brand):
        brand = ""  # a domain or 'clearance' is not a brand; leave it out rather than guess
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
    core = re.sub(r"\s*/\s*", " - ", core).strip(" -")
    core = re.sub(r"\s{2,}", " ", core)
    if core.upper() == core:
        core = smart_case(core)

    # Gender as a shopper word at the front ("Men's"), only when the title has none
    gender_word = ""
    g = (row.get("gender") or "").strip().lower()
    age = (row.get("age_group") or "").strip().lower()
    has_audience = FEMALE_RE.search(core) or MALE_RE.search(core) or KIDS_RE.search(core) or "unisex" in core.lower()
    if not has_audience:
        if age in {"kids", "toddler", "infant", "newborn"}:
            gender_word = {"male": "Boys'", "female": "Girls'"}.get(g, "Kids'")
        elif g in {"male", "female"}:
            gender_word = {"male": "Men's", "female": "Women's"}[g]

    attrs = []
    for f in ["color", "size", "material", "pattern"]:
        v = (row.get(f) or "").strip()
        if v and v.lower() not in core.lower():
            attrs.append(smart_case(v) if v.isupper() else v)

    # Pull a capacity / weight / count hint from the description if present
    desc = (row.get("description") or "").strip()
    spec = ""
    if desc and desc != "1":
        m = re.search(r"\b\d+\s?(?:мл|ml|гр|г|g|kg|кг|л|l|бр|pcs|порции|дни|дневна)\b", desc, re.IGNORECASE)
        if m and m.group(0).lower() not in core.lower():
            spec = m.group(0)

    parts = []
    for p in [brand, gender_word, core] + attrs + ([spec] if spec else []):
        p = (p or "").strip()
        if p and p.lower() not in " ".join(parts).lower():
            parts.append(p)

    title = " ".join(parts).strip()
    title = re.sub(r"\s{2,}", " ", title)
    return title[:150] if title else (raw_title[:150] or core[:150])


def detect_title_style(rows: List[Dict[str, str]], brand_display: Dict[str, str]) -> Dict[str, Any]:
    """Read the feed's own title convention so rewrites look like the rest of the shop's titles.

    case        'upper' when most titles are written in capitals (ignoring the brand), else 'mixed'
    brand_mode  'pipe' when titles put the brand after the product name ('NAME | Brand COLOUR / SIZE'), else 'prefix'
    brand_text  brand spelling exactly as the titles write it, per brand key
    variant_sep ' / ' when titles join colour and size with a slash
    """
    spellings = {brand_key(v): v for v in brand_display.values() if v and not is_invalid_brand(v)}
    titles = [r.get("title", "").strip() for r in rows if r.get("title", "").strip()]
    n = max(1, len(titles))
    after_pipe: Dict[str, Counter] = defaultdict(Counter)
    upper = slash = 0
    for t in titles:
        bare = t
        if "|" in t:
            seg = t.split("|", 1)[1].strip()
            for key, sp in spellings.items():
                if seg.lower().startswith(sp.lower()):
                    after_pipe[key][seg[:len(sp)]] += 1
                    bare = t.replace(seg[:len(sp)], " ")
                    break
        letters = [c for c in bare if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) >= 0.85:
            upper += 1
        if " / " in t:
            slash += 1
    piped = sum(sum(c.values()) for c in after_pipe.values())
    brand_text = dict(spellings)
    for key, c in after_pipe.items():
        brand_text[key] = c.most_common(1)[0][0]
    return {
        "case": "upper" if upper / n >= 0.6 else "mixed",
        "brand_mode": "pipe" if piped / n >= 0.3 else "prefix",
        "brand_text": brand_text,
        "variant_sep": " / " if slash / n >= 0.3 else " ",
        "upper_share": pct(upper, n),
        "pipe_share": pct(piped, n),
    }


def house_title(row: Dict[str, str], style: Dict[str, Any], brand_display: Dict[str, str], case_override: str = "keep") -> str:
    """Rewrite a title in the feed's own convention, adding only what the item's data supports:
    the brand (as the titles spell it), a gender word, a product noun from product_type, colour and size.

    For a pipe-style feed:  NAME | Brand COLOUR / SIZE  (keeps any fit segment such as TAILORED / RED / S)."""
    raw = re.sub(r"\s+", " ", (row.get("title") or "").strip())
    if not raw or GIFT_CARD_RE.search(raw):
        return raw
    upper = style.get("case") == "upper" and case_override != "title"
    rb = (row.get("brand") or "").strip()
    brand = style.get("brand_text", {}).get(brand_key(rb)) or brand_display.get(rb, rb)
    if is_invalid_brand(brand):
        # brand field says 'clearance' or a domain: use a feed brand only if this title already names it
        brand = next((sp for sp in style.get("brand_text", {}).values()
                      if re.search(r"(?<![A-Za-z])" + re.escape(sp) + r"(?![A-Za-z])", raw, re.I)), "")

    def finish(text: str) -> str:
        text = re.sub(r"\s{2,}", " ", text).strip()
        if upper:
            return text.upper().replace("’", "'")
        return smart_case(text) if case_override == "title" or text.upper() == text else text

    if style.get("brand_mode") != "pipe":
        t = improved_title(row, brand_display)
        if upper:
            t = t.upper()
            if brand:
                t = re.sub(re.escape(brand.upper()), brand, t, count=1)
        return t

    name, right = (raw.split("|", 1) + [""])[:2] if "|" in raw else (raw, "")
    name, right = name.strip(), right.strip()
    variant: List[str] = []
    descriptors: List[str] = []
    size = (row.get("size") or "").strip()
    color = (row.get("color") or "").strip()
    if right:
        if brand and right.lower().startswith(brand.lower()):
            right = right[len(brand):].strip()
        segs = [s.strip() for s in right.split(" / ") if s.strip()]
        if segs:
            # Mixed-case words right after the brand ("Men's Aloha Shirt BUTTON FRONT") are product words, not a variant
            words = segs[0].split()
            k = 0
            while k < len(words) and re.search(r"[a-z]", words[k]):
                k += 1
            descriptors, segs[0] = words[:k], " ".join(words[k:])
            variant = [s for s in segs if s]
    else:
        rest = name
        if size and rest.lower().endswith(" / " + size.lower()):
            rest, variant = rest[: -len(size) - 3].strip(), [size]
            if color and rest.lower().endswith(" " + color.lower()):
                rest, variant = rest[: -len(color)].strip(), [color, size]
        elif color and rest.lower().endswith(" " + color.lower()) and len(rest) > len(color) + 6:
            rest, variant = rest[: -len(color)].strip(), [color]
        name = rest.rstrip(" /")  # "... CLASSIC PULLOVER / WHITE / L": the fit word stays in the name

    if brand:
        name = re.sub(r"(?<![A-Za-z])" + re.escape(brand) + r"(?![A-Za-z])", " ", name, flags=re.I).strip(" -|")
    if descriptors and " ".join(descriptors).lower() not in name.lower():
        name = name + " " + " ".join(descriptors)

    # Product noun from the item's own product_type when the name has none ("KOI STREAM" -> "KOI STREAM ... SHIRT")
    added_noun = ""
    if not PRODUCT_NOUN_RE.search(name):
        pt = AUDIENCE_WORD_RE.sub(" ", (row.get("product_type") or "").split(">")[-1])
        m = None
        for m in PRODUCT_NOUN_RE.finditer(pt):
            pass
        if m:
            have = set(re.findall(r"[a-z0-9']+", name.lower()))
            words = [w for w in pt[: m.end()].split() if w.lower() not in have][-3:]
            added_noun = " ".join(words)
            name = (name + " " + added_noun).strip()

    # Gender word in front, only when the title names no audience
    g, age = (row.get("gender") or "").strip().lower(), (row.get("age_group") or "").strip().lower()
    accessory = ACCESSORY_RE.search(name) and not re.search(r"\b(shirt|polo|tee|dress|top|short|hoodie)", name, re.I)
    if not accessory and not re.match(r"the\s", name, re.I) and not AUDIENCE_WORD_RE.search(name) \
            and not FEMALE_RE.search(name) and not MALE_RE.search(name) and not KIDS_RE.search(name):
        word = ""
        if age in {"kids", "toddler", "infant", "newborn"}:
            word = {"male": "Boys'", "female": "Girls'"}.get(g, "Kids'")
        elif g in {"male", "female"}:
            word = {"male": "Men's", "female": "Women's"}[g]
        if word:
            name = word + " " + name

    # Colour and size from the attributes when the title has none (never a second colour, never a pattern name)
    low = [v.lower() for v in variant]
    if color and color.lower() not in low and not (set(re.findall(r"[a-z]+", color.lower())) & PATTERN_WORDS) \
            and len([v for v in low if v != size.lower()]) == 0 and color.lower() not in name.lower():
        variant.insert(len(variant) - (1 if size and size.lower() in low else 0), color)
    if size and size.lower() not in [v.lower() for v in variant] and not any(SIZE_RE.match(v) for v in variant):
        variant.append(size)  # never a second size: a title/attribute size conflict is reported separately

    def build(nm: str) -> str:
        return finish(nm) + (" | " + brand if brand else "") + (" " + finish(" / ".join(variant)) if variant else "")

    title = build(name)
    if len(title) > 150 and added_noun:
        title = build(name[: -len(added_noun)].strip())
    if len(title) > 150:
        tail = len(title) - len(finish(name))
        title = build(finish(name)[: max(20, 150 - tail)].rsplit(" ", 1)[0])
    return title


def analyze(rows: List[Dict[str, str]], focus: str = "overall Google Shopping readiness", title_case: str = "keep") -> Dict[str, Any]:
    total = len(rows)
    if total == 0:
        raise ValueError("No product rows found in the feed.")
    for i, r in enumerate(rows):
        r["_i"] = i  # row position, so every issue can list all of its items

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

    gift_rows = [r for r in rows if GIFT_CARD_RE.search(r.get("title", "") + " " + r.get("product_type", ""))]
    gift_ids = {id(r) for r in gift_rows}
    invalid_brand_rows = [r for r in brand_rows if is_invalid_brand(r.get("brand", "")) and id(r) not in gift_ids]
    bad_gtin_rows = [r for r in gtin_rows if not gtin_valid(r.get("gtin", ""))]
    gtin_counts = Counter(r.get("gtin", "").strip() for r in gtin_rows)
    dup_gtin_rows = [r for r in gtin_rows if gtin_counts[r.get("gtin", "").strip()] > 1]
    brand_display = display_brand(rows)

    identifiers_score = 0
    identifiers_score += score_ratio(len(id_rows) / total, 3)
    identifiers_score += score_ratio((len(brand_rows) - len(invalid_brand_rows)) / total, 5)
    identifiers_score += score_ratio(len(gtin_rows) / total, 6)
    identifiers_score += score_ratio((len(gtin_rows) - len(bad_gtin_rows) - len(dup_gtin_rows)) / max(1, len(gtin_rows)), 2) if gtin_rows else 0
    identifiers_score += score_ratio(max(len(gtin_rows), len(mpn_rows)) / total, 2)
    identifiers_score += score_ratio(len(cond_rows) / total, 2)

    top_invalid = Counter(r.get("brand", "") for r in invalid_brand_rows).most_common(3)
    fix_to = ""
    for raw, _ in top_invalid:
        if brand_display.get(raw, raw) != raw:
            fix_to = brand_display[raw]
            break
    add_issue(issues, "invalid_brand_value", "Brand holds a domain or generic word, not the brand name", "critical", "high", "low", len(invalid_brand_rows), total,
              "Values found: " + ", ".join(f"'{b}' ({n})" for b, n in top_invalid) + ". "
              + (f"Set brand to '{fix_to}' (the spelling your own titles use) with a Merchant Center feed rule or in the shop's vendor field. " if fix_to else "Replace them with the real brand name, in the shop's vendor field or with a Merchant Center feed rule. ")
              + "Google matches brand against GTIN prefixes and brand searches; a domain or 'clearance' breaks both.",
              "Feed owner", invalid_brand_rows)
    add_issue(issues, "invalid_gtin", "GTIN fails length or check-digit validation", "high", "high", "medium", len(bad_gtin_rows), total,
              "Correct GTINs at the source. Invalid GTINs trigger item warnings and lose product matching. Valid lengths are 8, 12, 13 or 14 digits with a correct check digit.", "Feed owner / Operations", bad_gtin_rows)
    add_issue(issues, "duplicate_gtin", "Same GTIN used on more than one item", "high", "high", "medium", len(dup_gtin_rows), total,
              "Each variant (colour/size) needs its own GTIN. Duplicates usually mean a copied barcode or an old and a new listing of the same item; fix or retire one.", "Operations / Feed owner", dup_gtin_rows)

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
    caps_title = [r for r, q in title_results if "all_caps" in q["problems"]]
    spam_title = [r for r, q in title_results if any(p in q["problems"] for p in ["promo_terms", "repetitive"])]
    brand_missing_title = [r for r, q in title_results if "brand_missing_from_title" in q["problems"] and id(r) not in gift_ids]
    pt_missing_title = [r for r, q in title_results if "product_type_not_reflected" in q["problems"]]
    # Same title on different items (not variants of one group sharing a name by design)
    title_ids: Dict[str, set] = defaultdict(set)
    for r in rows:
        if has_value(r, "title"):
            title_ids[r["title"].strip().lower()].add(r.get("id", ""))
    dup_title_rows = [r for r in rows if len(title_ids.get(r.get("title", "").strip().lower(), ())) > 1]

    style = detect_title_style(rows, brand_display)
    house_caps = style["case"] == "upper" and title_case != "title"

    title_score = 0
    title_score += score_ratio((total - len(missing_title)) / total, 3)
    title_score += score_ratio((total - len(short_title)) / total, 4)
    # Capitals that are the shop's deliberate house style are reported, not scored
    title_score += score_ratio((total - (0 if house_caps else len(caps_title)) - len(spam_title)) / total, 3)
    title_score += score_ratio((total - len(brand_missing_title)) / total, 3)
    title_score += score_ratio((total - len(pt_missing_title)) / total, 4)
    title_score += score_ratio((total - len(dup_title_rows)) / total, 3)

    add_issue(issues, "thin_titles", "Product titles are too short or vague", "high", "high", "low", len(short_title), total,
              "Rewrite weak titles using brand + product type + product name + key attributes. Start with priority products.", "Marketing / Feed owner", short_title)
    sample_brand = next(iter(style["brand_text"].values()), "Brand")
    add_issue(issues, "brand_missing_from_title", "Brand name missing from title", "high", "high", "low", len(brand_missing_title), total,
              (f"Add the brand the way the rest of your titles do: NAME | {sample_brand} COLOUR / SIZE. The full list of suggested titles keeps that pattern. "
               if style["brand_mode"] == "pipe" else
               "Put the brand first: Brand + gender + product name + type + colour + size. A feed rule can prepend it in one step. ")
              + "Branded titles match brand searches and read as trustworthy.", "Marketing / Feed owner", brand_missing_title)
    if house_caps:
        add_issue(issues, "title_all_caps", "Titles in ALL CAPS (your house style)", "low", "low", "low", len(caps_title), total,
                  f"{style['upper_share']}% of titles use capitals, so the suggested titles keep them. Note that Google's editorial standards "
                  "discourage excessive capitalisation; if Merchant Center ever flags it, re-run the audit with --title-case title.", "Marketing", caps_title)
    else:
        add_issue(issues, "title_all_caps", "Titles written in ALL CAPS", "medium", "medium", "low", len(caps_title), total,
                  "Convert to Title Case (keep league names, sizes and codes upper-case). All-caps titles read as shouting and Google can flag excessive capitalisation.", "Marketing / Copywriter", caps_title)
    add_issue(issues, "title_spam_risk", "Promotional or repetitive wording in titles", "medium", "medium", "low", len(spam_title), total,
              "Remove promotional claims (sale, free, discount) and repeated words from titles. Promotions belong in sale_price and Promotions, not the title.", "Marketing / Copywriter", spam_title)
    add_issue(issues, "duplicate_titles", "Different items share the exact same title", "medium", "medium", "low", len(dup_title_rows), total,
              "Make each title unique, e.g. add Women's/Men's, the season or the fit that tells the items apart. Identical titles on different items confuse shoppers and Google's matching.", "Marketing / Feed owner", dup_title_rows)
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

    gpc_numeric = [r for r in gpc_rows if r.get("google_product_category", "").strip().isdigit()]
    gpc_text = [r for r in gpc_rows if not r.get("google_product_category", "").strip().isdigit()]
    gpc_mixed = gpc_text if gpc_numeric and gpc_text else []
    gpc_missing_by_pt = Counter((r.get("product_type", "") or "[missing product_type]") for r in rows if not has_value(r, "google_product_category"))

    taxonomy_score = 0
    taxonomy_score += score_ratio(len(pt_rows) / total, 5)
    taxonomy_score += score_ratio(len(deep_pt_rows) / total, 3)
    taxonomy_score += score_ratio(len(gpc_rows) / total, 5)
    taxonomy_score += score_ratio(len(custom_label_rows) / total, 2)
    add_issue(issues, "mixed_gpc_format", "Google product category mixes numeric IDs and text paths", "low", "low", "low", len(gpc_mixed), total,
              "Standardise on numeric category IDs (e.g. 212 = Shirts & Tops, 2271 = Dresses). Text paths must match Google's taxonomy exactly, in English, or they are ignored.", "Feed owner", gpc_mixed)

    add_issue(issues, "missing_product_type", "Missing product type taxonomy", "high", "high", "medium", total - len(pt_rows), total,
              "Add product_type using your own business taxonomy. This helps reporting, segmentation and product-level strategy.", "Feed owner / Marketing", [r for r in rows if not has_value(r, "product_type")])
    add_issue(issues, "flat_product_type", "Product type is too flat", "medium", "medium", "medium", len(pt_rows) - len(deep_pt_rows), total,
              "Use a hierarchy such as Main Category > Subcategory > Product Line > Product Type instead of one-word categories.", "Feed owner", without(pt_rows, deep_pt_rows))
    top_gpc_gaps = ", ".join(f"{pt} ({n})" for pt, n in gpc_missing_by_pt.most_common(4))
    add_issue(issues, "missing_google_product_category", "Missing Google product category", "high", "high", "low", total - len(gpc_rows), total,
              "Map products to the most accurate Google product category ID. Biggest gaps by product type: " + top_gpc_gaps
              + ". One feed rule per product type (contains X -> category ID) fixes these in bulk.", "Feed owner", [r for r in rows if not has_value(r, "google_product_category")])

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
              "Check invalid image URLs and placeholder patterns. Replace placeholder or default images with real product visuals.", "Developer / Designer", without(image_rows, image_url_rows) + placeholder_rows)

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
              "Use standard availability values such as in stock, out of stock, preorder or backorder. Keep it synced with the website.", "Feed owner / Operations", without(rows, valid_avail_rows))
    add_issue(issues, "sale_price_inconsistent", "Sale price is not lower than price", "medium", "medium", "low", len(sale_inconsistent), total,
              "Review sale_price values. Sale price should normally be lower than the regular price.", "Feed owner", sale_inconsistent)
    add_issue(issues, "missing_shipping_signal", "Missing shipping signal", "medium", "medium", "medium", total - len(shipping_rows), total,
              "Add shipping rules in Merchant Center or shipping labels in the feed where useful for segmentation and transparency.", "Feed owner / Operations", without(rows, shipping_rows))

    # Policy/consistency risk
    claim_rows = [r for r in rows if contains_any((r.get("title", "") + " " + r.get("description", "")), CLAIM_RISK_TERMS)]
    missing_critical = [r for r in rows if not all(has_value(r, f) for f in ["id", "title", "link", "image_link", "price", "availability"])]
    # Apparel-style consistency: audience, colour, material
    def audience_text(r: Dict[str, str]) -> str:
        return (r.get("title", "") + " " + r.get("product_type", ""))

    gender_mismatch = []
    for r in rows:
        g = r.get("gender", "").strip().lower()
        t = audience_text(r)
        f_hit, m_hit = bool(FEMALE_RE.search(t)), bool(MALE_RE.search(t))
        if (g == "male" and f_hit and not m_hit) or (g == "female" and m_hit and not f_hit):
            gender_mismatch.append(r)
        elif r.get("age_group", "").strip().lower() == "adult" and KIDS_RE.search(t) and not re.search(r"\b(men|women)", t, re.I):
            gender_mismatch.append(r)
    apparel_rows = [r for r in rows if id(r) not in gift_ids and (has_value(r, "size") or has_value(r, "gender") or has_value(r, "age_group"))]
    pattern_color_rows = [r for r in rows if set(re.findall(r"[a-z]+", r.get("color", "").lower())) & PATTERN_WORDS]
    no_material_rows = [r for r in apparel_rows if not has_value(r, "material")]
    apparel_gap_rows = [r for r in apparel_rows if not all(has_value(r, f) for f in ["color", "size", "gender", "age_group"])]
    sale_label_rows = [r for r in rows if not has_value(r, "sale_price")
                       and any(re.search(r"\bon sale\b|\bsale\b", r.get(f"custom_label_{i}", ""), re.I) for i in range(5))]

    add_issue(issues, "audience_mismatch", "Gender or age group contradicts the title/product type", "high", "high", "low", len(gender_mismatch), total,
              "Examples: gender=male on items whose title or product type says Women's, or age_group=adult on kids' items. A feed rule (product type contains WOMEN -> gender female) fixes most of them; wrong values send ads to the wrong shoppers.", "Feed owner", gender_mismatch)
    size_conflict = []
    for r in rows:
        t, sz = r.get("title", ""), r.get("size", "").strip()
        m = re.search(r"/\s*([^/|]+?)\s*$", t)
        if sz and m and SIZE_RE.match(m.group(1).strip()) and m.group(1).strip().lower() != sz.lower():
            size_conflict.append(r)
    add_issue(issues, "title_size_conflict", "Size in the title differs from the size attribute", "medium", "medium", "low", len(size_conflict), total,
              "The title names one size and the size field another (e.g. title ends in 3XL, size says S). Shoppers filter by the size field and land on the wrong variant. "
              "Check which one is right in the shop; the suggested titles keep the title's size and do not add a second one.", "Feed owner", size_conflict)
    add_issue(issues, "pattern_in_color", "Colour field holds a pattern name (Floral, Geometric...)", "medium", "medium", "low", len(pattern_color_rows), total,
              "Put the dominant colour(s) in color, e.g. 'Navy/White', and move the print name into pattern. Shoppers filter by colour, not by 'Floral'.", "Feed owner / Merchandising", pattern_color_rows)
    if apparel_rows and len(no_material_rows) / len(apparel_rows) > 0.3:
        add_issue(issues, "missing_material", "Material missing on apparel items", "medium", "medium", "medium", len(no_material_rows), total,
                  "Add material (e.g. Cotton, Rayon, Polyester blend) from your product data. It helps filters and matches fabric searches. Only use values your product team confirms.", "Merchandising / Feed owner", no_material_rows)
    add_issue(issues, "apparel_attributes_gap", "Apparel items missing colour, size, gender or age group", "high", "high", "medium", len(apparel_gap_rows), total,
              "Apparel in most countries needs color, size, gender and age_group. Items without them can be limited or disapproved.", "Feed owner", apparel_gap_rows)
    add_issue(issues, "gift_cards_in_feed", "Gift cards in the product feed", "medium", "medium", "low", len(gift_rows), total,
              "Gift cards match no product searches and are commonly limited in Shopping ads. Exclude them from Shopping ads (excluded_destination) unless you have a reason to keep them.", "Feed owner", gift_rows)
    add_issue(issues, "sale_label_without_sale_price", "Custom label says 'sale' but no sale_price is set", "low", "low", "low", len(sale_label_rows), total,
              "Either add the sale_price or correct the label, so campaign segments built on the label match what shoppers see.", "Feed owner", sale_label_rows)

    # Stock and demand
    oos_rows = [r for r in rows if r.get("availability", "").strip().lower() == "out of stock"]

    def clicks_of(r: Dict[str, str]) -> int:
        try:
            return int(float((r.get("clicks") or "0").replace(",", "")))
        except ValueError:
            return 0

    has_clicks = any(has_value(r, "clicks") for r in rows)
    # Availability is today's snapshot; clicks cover a past period when these items may well have been in stock.
    # So out-of-stock is not an error: the question is what can serve right now. Out-of-stock items stay approved
    # but do not serve in Shopping ads until the feed says in stock again.
    groups: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for r in rows:
        groups[r.get("item_group_id") or r.get("id") or str(r["_i"])].append(r)

    def is_oos(r: Dict[str, str]) -> bool:
        return r.get("availability", "").strip().lower() == "out of stock"

    full_oos = {g: items for g, items in groups.items() if all(is_oos(r) for r in items)}
    part_oos = {g: items for g, items in groups.items() if g not in full_oos and any(is_oos(r) for r in items)}

    def product_name(items: List[Dict[str, str]]) -> str:
        """The words all variants' titles share, without the colour/size tail."""
        heads = [r.get("title", "").split("|")[0].split() for r in items]
        common = []
        for ws in zip(*heads):
            if len(set(w.lower() for w in ws)) > 1:
                break
            common.append(ws[0])
        name = " ".join(common)
        size, color = items[0].get("size", "").strip(), items[0].get("color", "").strip()
        for tail in ([" / " + size] if size and len(items) == 1 else []) + ([" /"]) + ([" " + color] if color else []):
            if name.lower().endswith(tail.lower()):
                name = name[: -len(tail)]
        return name.strip() or items[0].get("title", "")

    restock = sorted(full_oos.values(), key=lambda items: -sum(clicks_of(r) for r in items))
    stock = {
        "out_of_stock": len(oos_rows),
        "out_of_stock_percent": pct(len(oos_rows), total),
        "products": len(groups),
        "products_fully_out_of_stock": len(full_oos),
        "products_partly_out_of_stock": len(part_oos),
        "products_serving": len(groups) - len(full_oos),
        "variants_out_of_stock_in_partly": sum(sum(1 for r in items if is_oos(r)) for items in part_oos.values()),
        "clicks_available": has_clicks,
        "restock_first": [{
            "product": product_name(items),
            "item_group_id": items[0].get("item_group_id", ""),
            "variants": len(items),
            "past_clicks": sum(clicks_of(r) for r in items),
        } for items in restock[:12] if not has_clicks or sum(clicks_of(r) for r in items) > 0],
    }
    no_date = [r for r in rows if r.get("availability", "").strip().lower() in {"preorder", "backorder"} and not has_value(r, "availability_date")]
    add_issue(issues, "missing_availability_date", "Preorder or backorder without availability_date", "high", "high", "low", len(no_date), total,
              "Google requires availability_date (the date the item ships) on preorder and backorder items; without it they can be disapproved.", "Feed owner / Operations", no_date)

    policy_score = 0
    policy_score += score_ratio((total - len(claim_rows)) / total, 1)
    policy_score += score_ratio((total - len(missing_critical)) / total, 2)
    policy_score += score_ratio((total - len(gender_mismatch) - len(apparel_gap_rows) - len(gift_rows)) / total, 1)
    policy_score += score_ratio((total - len(pattern_color_rows) - len(sale_label_rows)) / total, 0.5)
    policy_score += score_ratio(1 - (len(no_material_rows) / len(apparel_rows)) if apparel_rows else 1, 0.5)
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
    # Coverage points alone can hide one feed-wide blocker (e.g. a wrong brand on every item).
    # Subtract a visible penalty for critical issues and for high-severity issues on a quarter of the feed or more.
    penalties = []
    for issue in issues:
        if issue["severity"] == "critical" and issue["affected_percent"] >= 1:
            penalties.append({"code": issue["code"], "points": round(min(15.0, issue["affected_percent"] * 0.15), 1)})
        elif issue["severity"] == "high" and issue["affected_percent"] >= 25:
            penalties.append({"code": issue["code"], "points": 5.0})
    base_score = round(sum(scores.values()), 1)
    overall = round(max(0.0, base_score - sum(p["points"] for p in penalties)), 1)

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
        oos_items = [r for r in items if is_oos(r)]
        pt_groups = {r.get("item_group_id") or r.get("id") for r in items}
        entry = {"product_type": pt, "products": len(items), "out_of_stock": len(oos_items), "out_of_stock_percent": pct(len(oos_items), len(items)),
                 "product_groups": len(pt_groups), "groups_not_serving": len(pt_groups & set(full_oos))}
        product_type_summary.append(entry)

    # A suggested title for every item, in the feed's own title style
    suggested = [house_title(r, style, brand_display, title_case) for r in rows]
    changed = [i for i, r in enumerate(rows) if suggested[i] and suggested[i] != re.sub(r"\s+", " ", r.get("title", "").strip())]
    # Examples for the report: one per product group, most-clicked first
    order = sorted(changed, key=lambda i: -clicks_of(rows[i])) if has_clicks else changed
    seen_groups = set()
    title_rewrites = []
    for i in order:
        r = rows[i]
        gid = r.get("item_group_id") or r.get("id") or r.get("title")
        if gid in seen_groups:
            continue
        seen_groups.add(gid)
        title_rewrites.append({"id": r.get("id", ""), "current_title": r.get("title", ""), "suggested_structure": suggested[i]})
        if len(title_rewrites) >= 12:
            break

    # Feed name for the report: the main brand as the feed spells it, else the most common product link domain
    top_brand = Counter(r.get("brand", "").strip() for r in rows if has_value(r, "brand")).most_common(1)
    shown_brand = brand_display.get(top_brand[0][0], top_brand[0][0]) if top_brand else ""
    domains = Counter(re.sub(r"^www\.", "", (re.match(r"https?://([^/?#]+)", r.get("link", "")) or [None, ""])[1]) for r in rows)
    feed_name = (shown_brand if shown_brand and not is_invalid_brand(shown_brand) else "") \
        or (domains.most_common(1)[0][0] if domains else "") or "Product feed"

    roadmap = build_roadmap(issues)

    # Every item with its issues and its suggested title, for the full lists
    codes = [i["code"] for i in issues]
    changed_set = set(changed)
    item_issues: Dict[int, List[int]] = defaultdict(list)
    for n, issue in enumerate(issues):
        for ix in issue["item_index"]:
            item_issues[ix].append(n)
    items = [{
        "id": r.get("id", ""),
        "item_group_id": r.get("item_group_id", ""),
        "title": r.get("title", ""),
        "suggested_title": suggested[i],
        "title_changed": i in changed_set,
        "availability": r.get("availability", ""),
        "issues": [codes[n] for n in item_issues.get(i, [])],
        "brand": r.get("brand", ""),
        "gender": r.get("gender", ""),
        "age_group": r.get("age_group", ""),
        "color": r.get("color", ""),
        "size": r.get("size", ""),
        "product_type": r.get("product_type", ""),
        "google_product_category": r.get("google_product_category", ""),
        "clicks": clicks_of(r) if has_clicks else "",
    } for i, r in enumerate(rows)]

    return {
        "focus": focus,
        "total_products": total,
        "overall_score": overall,
        "base_score": base_score,
        "penalties": penalties,
        "verdict": verdict,
        "scores": scores,
        "max_scores": max_scores,
        "coverage": coverage,
        "top_issues": issues[:10],
        "quick_wins": quick_wins[:10],
        "product_type_summary": product_type_summary,
        "title_rewrite_examples": title_rewrites,
        "roadmap": roadmap,
        "stock": stock,
        "feed_name": feed_name,
        "brand_display": {k: v for k, v in brand_display.items() if k != v},
        "all_issues": issues,
        "title_style": {k: v for k, v in style.items() if k != "brand_text"},
        "titles_changed": len(changed),
        "items": items,
    }


def build_roadmap(issues: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Fix -> re-run -> compare. Week 1 takes the cheap, high-impact data fixes; later weeks the content work."""
    used: set = set()

    def pick(pred, n=5) -> List[str]:
        out = []
        for i in issues:
            if i["code"] not in used and pred(i):
                used.add(i["code"])
                out.append(i["title"])
            if len(out) >= n:
                break
        return out

    content = ("title", "description", "image")
    w1 = pick(lambda i: i["effort"] == "low" and i["severity"] in {"critical", "high"} and not any(c in i["code"] for c in content))
    w2 = pick(lambda i: not any(c in i["code"] for c in content))
    w3 = pick(lambda i: any(c in i["code"] for c in content))
    w4 = pick(lambda i: True, 3)
    return [
        {"period": "Week 1", "focus": "Quick data fixes (feed rules)", "actions": ("; ".join(w1) or "Fix the critical identifier and category gaps")
         + ". Then re-run the audit and note the new score."},
        {"period": "Week 2", "focus": "Remaining feed data", "actions": "; ".join(w2) or "Fix remaining identifiers, product type and commercial attributes."},
        {"period": "Week 3", "focus": "Titles, descriptions, images", "actions": "; ".join(w3) or "Improve titles, descriptions, main images and additional image coverage."},
        {"period": "Week 4", "focus": "Retest and compare", "actions": ("; ".join(w4) + ". " if w4 else "")
         + "Check Merchant Center diagnostics, restock the most-clicked products that are fully out of stock, re-run the audit, compare the score with week 1 and repeat the loop."},
    ]


def write_csv(path: Path, rows: List[Dict[str, Any]], fields: List[str]) -> None:
    # utf-8-sig so Excel opens accents and apostrophes correctly
    with path.open("w", newline="", encoding="utf-8-sig") as f:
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
{"<p><small>Coverage score " + esc(report.get('base_score')) + " minus " + esc(round(sum(p['points'] for p in report.get('penalties', [])), 1)) + " penalty points for feed-wide blockers: " + esc(', '.join(p['code'] for p in report.get('penalties', []))) + "</small></p>" if report.get('penalties') else ""}
</div>

<h2>Score breakdown</h2>
<table><tr><th>Area</th><th>Score</th><th>Visual</th></tr>{score_rows}</table>

<h2>Top issues</h2>
<table><tr><th>Issue</th><th>Severity</th><th>Affected</th><th>Impact</th><th>Effort</th><th>Recommendation</th></tr>{issue_rows}</table>

<h2>Quick wins</h2>
<table><tr><th>Quick win</th><th>Affected</th><th>Recommendation</th><th>Owner</th></tr>{qw_rows}</table>

<h2>Stock now</h2>
<p>Out-of-stock is today's status. Out-of-stock items stay approved but do not serve in Shopping ads until they are back in stock. {esc(report['stock']['products_fully_out_of_stock'])} of {esc(report['stock']['products'])} products have no variant in stock and are not showing now.</p>
<table><tr><th>Product type</th><th>Items</th><th>Out of stock now</th></tr>{pt_rows}</table>

<h2>Title rewrite examples</h2>
<table><tr><th>ID</th><th>Current title</th><th>Suggested structure</th></tr>{rewrite_rows}</table>

<h2>30-day roadmap</h2>
<table><tr><th>Period</th><th>Focus</th><th>Actions</th></tr>{roadmap_rows}</table>

<div class='footer'>
<p>This report is a first-pass diagnostic of the exported feed, not an official Google audit. It does not replace Merchant Center diagnostics, policy review or expert feed management. The complete item lists are in all_items.csv and affected_items_by_issue.csv.</p>
</div>

<div class='branded-footer'>
<p>Generated with the <strong>Google Merchant Center Feed Audit</strong> by Spasimir Tsvetanov, PhD, DigitalPro.</p>
<p>Full programs and individual courses: <a href='https://digitalpro.bg/?dref=0229356hOungd2K7' target='_blank'>Spasimir Tsvetanov at DigitalPro</a></p>
<p>For feedback, support, or a <strong>personal consulting session</strong>, reach out at <a href='mailto:spasimir.tsvetanov@gmail.com'>spasimir.tsvetanov@gmail.com</a></p>
</div>
</body></html>"""


def render_artifact(report: Dict[str, Any]) -> str:
    """Self-contained page for a Claude artifact (claude.ai chat or the artifacts publish tool).
    One HTML file, data embedded as JSON, only Google Fonts loaded from outside, light and dark themes.
    Carries every item with its issues and suggested title, so the page holds the full lists, not samples."""
    template = (Path(__file__).resolve().parent / "artifact_template.html").read_text(encoding="utf-8")
    page = {k: v for k, v in report.items() if k not in ("items", "all_issues", "top_issues", "quick_wins")}
    # A shared page must not leak local paths (user folders, temp dirs): keep file names only
    for k in ("input_file", "parsed_file"):
        if page.get(k):
            page[k] = Path(page[k]).name
    strip = lambda i: {k: v for k, v in i.items() if k not in ("samples", "item_index")}
    page["all_issues"] = [strip(i) for i in report.get("all_issues", [])]
    page["top_issues"] = [strip(i) for i in report.get("top_issues", [])]
    page["quick_wins"] = [strip(i) for i in report.get("quick_wins", [])]
    # Items as compact rows: [id, title, suggested title or "" when unchanged, availability, [issue numbers]]
    codes = {i["code"]: n for n, i in enumerate(report.get("all_issues", []))}
    page["items"] = [[it["id"], it["title"], it["suggested_title"] if it["title_changed"] else "", it["availability"],
                      [codes[c] for c in it["issues"]]] for it in report.get("items", [])]
    data = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
    # Keep the JSON inert inside <script>: no closing tag, no HTML comment openers
    data = data.replace("</", "<\\/").replace("<!--", "<\\!--")
    title = f"{report.get('feed_name') or 'Product'} feed audit"
    return template.replace("__TITLE__", html.escape(title)).replace("__DATA__", data)


def save_outputs(report: Dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    # The JSON keeps the summary; the per-item lists go to the CSV files below
    summary = {k: v for k, v in report.items() if k != "items"}
    summary["all_issues"] = [{k: v for k, v in i.items() if k != "item_index"} for i in report["all_issues"]]
    summary["top_issues"] = [{k: v for k, v in i.items() if k != "item_index"} for i in report["top_issues"]]
    summary["quick_wins"] = [{k: v for k, v in i.items() if k != "item_index"} for i in report["quick_wins"]]
    (out_dir / "feed_readiness_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "feed_readiness_report.html").write_text(render_html(report), encoding="utf-8")
    (out_dir / "feed_audit_artifact.html").write_text(render_artifact(report), encoding="utf-8")
    old = out_dir / "issue_samples.csv"
    if old.exists():
        old.unlink()  # replaced by the complete lists

    titles = {i["code"]: i["title"] for i in report["all_issues"]}
    severity = {i["code"]: i["severity"] for i in report["all_issues"]}
    items = report["items"]

    # 1. Every item: its issues and its suggested title
    write_csv(out_dir / "all_items.csv", [dict(it,
              issue_count=len(it["issues"]),
              issues="; ".join(titles[c] for c in it["issues"]),
              title_changed="yes" if it["title_changed"] else "no",
              serving_in_shopping_ads_now="no - out of stock" if it["availability"].strip().lower() == "out of stock" else "yes")
              for it in items],
              ["id", "item_group_id", "title", "suggested_title", "title_changed", "issue_count", "issues", "availability",
               "serving_in_shopping_ads_now", "brand", "gender", "age_group", "color", "size", "product_type", "google_product_category", "clicks"])

    # 2. One row per issue and item, to filter by issue
    long_rows = []
    for issue in report["all_issues"]:
        for ix in issue["item_index"]:
            it = items[ix]
            long_rows.append({"issue_code": issue["code"], "issue": issue["title"], "severity": issue["severity"],
                              "id": it["id"], "item_group_id": it["item_group_id"], "title": it["title"],
                              "suggested_title": it["suggested_title"], "product_type": it["product_type"], "availability": it["availability"]})
    write_csv(out_dir / "affected_items_by_issue.csv", long_rows,
              ["issue_code", "issue", "severity", "id", "item_group_id", "title", "suggested_title", "product_type", "availability"])

    # 3. Title changes, plus a ready supplemental feed (id + title) for Merchant Center
    changed = [it for it in items if it["title_changed"]]
    write_csv(out_dir / "title_rewrites.csv", changed, ["id", "item_group_id", "title", "suggested_title", "availability"])
    with (out_dir / "title_supplemental_feed.tsv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["id", "title"])
        for it in changed:
            w.writerow([it["id"], it["suggested_title"]])

    qw_rows = [{
        "quick_win": i["title"],
        "severity": severity[i["code"]],
        "items": i["count"],
        "affected_percent": i["affected_percent"],
        "impact": i["impact"],
        "effort": i["effort"],
        "owner": i["owner"],
        "recommendation": i["recommendation"],
    } for i in report["quick_wins"]]
    write_csv(out_dir / "quick_wins.csv", qw_rows, ["quick_win", "severity", "items", "affected_percent", "impact", "effort", "owner", "recommendation"])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audit a Merchant Center product feed for Google Shopping readiness.")
    parser.add_argument("feed", help="Path to CSV, TSV, TXT, XML or ZIP feed export")
    parser.add_argument("--out", default="feed_audit_output", help="Output folder")
    parser.add_argument("--focus", default="overall Google Shopping readiness", help="Audit focus")
    parser.add_argument("--title-case", choices=["keep", "title"], default="keep",
                        help="keep: suggested titles follow the feed's own case (e.g. ALL CAPS house style); title: Title Case")
    args = parser.parse_args(argv)

    feed_path = Path(args.feed).expanduser().resolve()
    if not feed_path.exists():
        print(f"Feed file not found: {feed_path}", file=sys.stderr)
        return 2
    try:
        rows, actual_path = load_feed(feed_path)
        report = analyze(rows, args.focus, args.title_case)
        report["input_file"] = str(feed_path)
        report["parsed_file"] = str(actual_path)
        out = Path(args.out).expanduser().resolve()
        save_outputs(report, out)
        st = report["stock"]
        print(f"Feed readiness score: {report['overall_score']}/100 - {report['verdict']}")
        print(f"Products analyzed: {report['total_products']} items in {st['products']} products")
        print(f"Not serving now (fully out of stock): {st['products_fully_out_of_stock']} products; {st['out_of_stock']} items out of stock")
        print(f"Suggested titles: {report['titles_changed']} changed, style {report['title_style']['case']}/{report['title_style']['brand_mode']}")
        print(f"Report written to: {out}")
        print("Top issues:")
        for issue in report["top_issues"][:5]:
            print(f"- {issue['title']} ({issue['affected_percent']}% affected) - {issue['recommendation']}")
        return 0
    except Exception as e:
        print(f"Audit failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
