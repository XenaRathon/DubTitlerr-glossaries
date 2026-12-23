#!/usr/bin/env python3
"""Build or verify the glossaries repository index deterministically.

The index has schema 1: one entry per show glossary with a stable id, slug,
display title, TVDB/year metadata, filename, raw-byte sha256, scope, aliases and
an update date.  ``--check`` compares the committed bytes with a freshly built
index and exits non-zero when the index is missing, corrupt or stale.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

SCHEMA_VERSION = 1
INDEX_NAME = "index.json"
TVDB_SUFFIX_RE = re.compile(r" \{tvdb-(\d+)\}$")
YEAR_SUFFIX_RE = re.compile(r" \((19\d{2}|20\d{2})\)$")
SLUG_SEPARATORS_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("'", "").replace("\u2019", "")
    return SLUG_SEPARATORS_RE.sub("-", text).strip("-")


def parse_filename(filename: str) -> dict:
    """Parse ``<Show> [(YYYY)] [{tvdb-N}].json`` into index identity fields."""
    if not filename.endswith(".json"):
        raise ValueError(f"{filename!r} is not a .json file")
    stem = filename[: -len(".json")]
    tvdb = None
    year = None
    match = TVDB_SUFFIX_RE.search(stem)
    if match:
        tvdb = int(match.group(1))
        stem = stem[: match.start()]
    match = YEAR_SUFFIX_RE.search(stem)
    if match:
        year = int(match.group(1))
        stem = stem[: match.start()]
    title = stem.strip()
    if not title:
        raise ValueError(f"{filename!r} has no show title")
    slug = _slugify(title)
    if year is not None:
        slug = f"{slug}-{year}" if slug else str(year)
    if not slug:
        raise ValueError(f"{filename!r} has no usable slug")
    show_id = f"tvdb:{tvdb}" if tvdb is not None else f"repo:{slug}"
    return {
        "id": show_id,
        "slug": slug,
        "title": title,
        "year": year,
        "tvdb": tvdb,
        "aliases": [filename[: -len(".json")]],
    }


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def _read_existing(index_path: Path) -> dict[str, dict]:
    try:
        doc = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA_VERSION:
        return {}
    entries = doc.get("entries")
    if not isinstance(entries, list):
        return {}
    by_file: dict[str, dict] = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str):
            by_file[entry["file"]] = entry
    return by_file


def _is_canonical_date(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def build_index(root: Path, today: str | None = None) -> dict:
    """Build the deterministic schema-1 index document for ``root``.

    ``updated`` is preserved for unchanged files from an existing index; a new or
    changed file gets ``today`` (UTC date by default).  That keeps a committed
    index current on later days without depending on file mtimes.
    """
    root = Path(root)
    if root.is_symlink():
        raise ValueError(f"{root}: symlink is not allowed")
    date = today or _today()
    all_paths = list(root.iterdir())
    symlinks = sorted(path.name for path in all_paths if path.is_symlink())
    if symlinks:
        raise ValueError(
            f"symlink is not allowed in glossary root: {', '.join(symlinks)}"
        )
    existing = _read_existing(root / INDEX_NAME)
    files = sorted(
        (
            path
            for path in all_paths
            if path.is_file()
            and path.name.endswith(".json")
            and path.name != INDEX_NAME
        ),
        key=lambda path: (path.name.casefold(), path.name),
    )
    problems: list[str] = []
    seen_filenames: dict[str, str] = {}
    seen_ids: dict[str, str] = {}
    seen_slugs: dict[str, str] = {}
    parsed: list[tuple[Path, dict]] = []
    for path in files:
        folded = path.name.casefold()
        if folded in seen_filenames:
            problems.append(
                f"duplicate case-folded filename {path.name!r} "
                f"(conflicts with {seen_filenames[folded]!r})"
            )
        else:
            seen_filenames[folded] = path.name
        try:
            meta = parse_filename(path.name)
        except ValueError as exc:
            problems.append(f"{path.name!r}: {exc}")
            continue
        show_id = meta["id"]
        if show_id in seen_ids:
            problems.append(
                f"duplicate id {show_id!r}: {path.name!r} conflicts with {seen_ids[show_id]!r}"
            )
        else:
            seen_ids[show_id] = path.name
        slug = meta["slug"]
        if slug in seen_slugs:
            problems.append(
                f"duplicate slug {slug!r}: {path.name!r} conflicts with {seen_slugs[slug]!r}"
            )
        else:
            seen_slugs[slug] = path.name
        parsed.append((path, meta))
    if problems:
        raise ValueError("; ".join(problems))

    entries = []
    for path, meta in parsed:
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        previous = existing.get(path.name)
        if (
            isinstance(previous, dict)
            and previous.get("sha256") == digest
            and _is_canonical_date(previous.get("updated"))
        ):
            updated = previous["updated"]
        else:
            updated = date
        entries.append(
            {
                "id": meta["id"],
                "slug": meta["slug"],
                "title": meta["title"],
                "year": meta["year"],
                "tvdb": meta["tvdb"],
                "file": path.name,
                "sha256": digest,
                "scope": {"kind": "show"},
                "aliases": meta["aliases"],
                "updated": updated,
            }
        )
    generated = max((entry["updated"] for entry in entries), default=date)
    return {"schema": SCHEMA_VERSION, "generated": generated, "entries": entries}


def render_index(document: dict) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def write_index(root: Path, today: str | None = None) -> Path:
    root = Path(root)
    path = root / INDEX_NAME
    path.write_text(render_index(build_index(root, today=today)), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="repository root",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when index.json is stale or missing",
    )
    args = parser.parse_args(argv)
    root = args.root
    index_path = root / INDEX_NAME
    try:
        expected = render_index(build_index(root))
    except (OSError, ValueError) as exc:
        label = "index check" if args.check else "index build"
        print(f"{label}: {exc}", file=sys.stderr)
        return 1
    if args.check:
        try:
            actual = index_path.read_text(encoding="utf-8")
        except OSError:
            print(
                f"index check: {index_path} is missing or unreadable", file=sys.stderr
            )
            return 1
        if actual != expected:
            print(
                f"index check: {index_path} is stale; run scripts/build_index.py",
                file=sys.stderr,
            )
            return 1
        print(f"index check: ok ({len(json.loads(expected)['entries'])} entries)")
        return 0
    index_path.write_text(expected, encoding="utf-8")
    print(f"wrote {index_path} ({len(json.loads(expected)['entries'])} entries)")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI in tests
    raise SystemExit(main())
