#!/usr/bin/env python3
"""Build the Claude chat (claude.ai) upload ZIP from the single skill folder.

The same folder serves both installs:
  - Claude Code / plugin catalog: .claude-plugin/plugin.json + skills/<name>/
  - Claude chat: upload dist/<name>.zip (Settings > Capabilities > Skills)

Run from anywhere:  python tools/build_skill_zip.py
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "google-merchant-center-feed-audit"
SKILL = ROOT / "skills" / NAME
OUT = ROOT / "dist" / f"{NAME}.zip"
SKIP_PARTS = {"__pycache__", ".DS_Store"}


def check_frontmatter() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        sys.exit("SKILL.md has no YAML frontmatter")
    fm = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M))
    if fm.get("name") != NAME:
        sys.exit(f"frontmatter name must be '{NAME}', found '{fm.get('name')}'")
    if len(fm.get("description", "")) > 1024:
        sys.exit(f"description is {len(fm['description'])} characters; claude.ai allows 1024")


def main() -> int:
    check_frontmatter()
    for needed in ("SKILL.md", "scripts/feed_readiness_audit.py", "scripts/artifact_template.html"):
        if not (SKILL / needed).is_file():
            sys.exit(f"missing {needed} in {SKILL}")
    OUT.parent.mkdir(exist_ok=True)
    files = sorted(p for p in SKILL.rglob("*") if p.is_file() and not SKIP_PARTS & set(p.parts) and p.suffix != ".pyc")
    # Fixed timestamps so the ZIP only changes when the content does
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            info = zipfile.ZipInfo(f"{NAME}/{p.relative_to(SKILL).as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, p.read_bytes())
    print(f"Wrote {OUT.relative_to(ROOT)} ({len(files)} files):")
    for p in files:
        print("  " + f"{NAME}/{p.relative_to(SKILL).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
