#!/usr/bin/env python3
"""Structural checks for the public glossary repository.

Standard library only, no network.  The checks are intentionally about shape and
safety, not spelling: a wiki check belongs in DubTitlerr, not in this repository.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

MAX_SHAREABLE_BYTES = 64 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 2000
MAX_PROMPT = 512
MAX_WIKI = 300
MAX_NESTING_DEPTH = 16
TERM_LIMITS = {"names": 80, "phrases": 120, "hard_fixes": 120}

SHAREABLE_KEYS = (
    "show",
    "names",
    "phrases",
    "exact_only",
    "hard_fixes",
    "wiki",
    "wiki_scope",
    "arc_aliases",
    "arc_waived",
    "initial_prompt",
)

KNOWN_KEYS = {
    "show",
    "wiki",
    "initial_prompt",
    "unanchored_repair",
    "names",
    "phrases",
    "exact_only",
    "hard_fixes",
    "verified",
    "flagged",
    "known",
    "acquired",
    "arc_titles",
    "arc_coverage",
    "arc_titles_missing",
    "arc_tags",
    "episode_tags",
    "arc_aliases",
    "arc_waived",
    "wiki_scope",
    "_curated",
}

WIKI_SCOPE_TYPES = {
    "rung": str,
    "wiki": str,
    "deny": list,
    "index_page": str,
    "part": str,
    "season_parts": dict,
    "season_offsets": dict,
    "arc_column": str,
    "episode_column": str,
    "uncovered_ok": list,
    "season_page": str,
    "episode_list_page": str,
}
WIKI_SCOPE_RUNGS = {"arc_index", "season_page", "whole_wiki"}

BAD_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Zl", "Zp"))
SIDECAR_RE = re.compile(
    r"(?:\.(?:acquire-cache|lastrun|journal)\.json|\.acquire\.journal\.jsonl)$"
    r"|\.bak-|\.lock$|\.review-pending"
)
IPV4_LEGACY_RE = re.compile(r"(0x[0-9a-f]*|[0-9]+)(\.(0x[0-9a-f]*|[0-9]+))*")
HOST_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\Z")
TVDB_SUFFIX_RE = re.compile(r" \{tvdb-(\d+)\}$")
YEAR_SUFFIX_RE = re.compile(r" \((19\d{2}|20\d{2})\)$")
SLUG_SEPARATORS_RE = re.compile(r"[^a-z0-9]+")
WIKI_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".lan",
    ".home",
    ".arpa",
    ".test",
    ".example",
    ".invalid",
)


def has_bad_text(value: str) -> bool:
    """True when a string carries a control, format/bidi, surrogate, private-use or line/paragraph char."""
    return any(unicodedata.category(ch) in BAD_CATEGORIES for ch in value)


def is_sidecar(name: str) -> bool:
    return bool(SIDECAR_RE.search(name))


def _reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _reject_constant(token: str):
    raise ValueError(f"invalid JSON constant {token!r}")


def _nesting_error(value) -> str | None:
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_NESTING_DEPTH:
            return f"JSON nesting is deeper than {MAX_NESTING_DEPTH} levels"
        if isinstance(current, dict):
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            stack.extend((child, depth + 1) for child in current)
    return None


def _filename_error(name: str) -> str:
    if name.startswith((".", "-")):
        return "glossary filename must not start with '.' or '-'"
    if has_bad_text(name):
        return "glossary filename contains control or invisible characters"
    return ""


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("'", "").replace("\u2019", "")
    return SLUG_SEPARATORS_RE.sub("-", text).strip("-")


def glossary_identity(filename: str) -> dict:
    """Parse ``<Show> [(YYYY)] [{tvdb-N}].json`` like build_index.py does."""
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
    return {
        "id": f"tvdb:{tvdb}" if tvdb is not None else f"repo:{slug}",
        "slug": slug,
        "title": title,
        "year": year,
        "tvdb": tvdb,
    }


def wiki_url_error(url: str) -> str:
    """Return why ``url`` is not a public https wiki URL, or "" when it is valid."""
    if not url or not url.strip():
        return "must not be empty"
    if url != url.strip() or any(ch.isspace() for ch in url):
        return "must not contain whitespace"
    try:
        parts = urlsplit(url)
    except ValueError:
        return "unparseable URL"
    if parts.scheme.lower() != "https":
        return "must use https"
    if "@" in parts.netloc:
        return "must not contain credentials"
    try:
        port = parts.port
    except ValueError:
        return "invalid port"
    if port not in (None, 443):
        return "must not use a port other than 443"
    if not parts.netloc.startswith("[") and ":" in parts.netloc:
        _, port_text = parts.netloc.rsplit(":", 1)
        if port_text == "":
            return "invalid port"
        if len(port_text) > 1 and port_text.startswith("0"):
            return "invalid port"
    raw_host = parts.hostname or ""
    if not raw_host:
        return "missing host name"
    if parts.netloc.startswith("["):
        return "IP-literal host is not allowed"
    try:
        ipaddress.ip_address(raw_host)
    except ValueError:
        pass
    else:
        return "IP-literal host is not allowed"
    if raw_host.endswith("."):
        return "must not end with a dot"
    host = raw_host.lower()
    if IPV4_LEGACY_RE.fullmatch(host):
        return "IP-literal host is not allowed"
    if not host or "." not in host or len(host) > 253:
        return "must be a public host name"
    if host == "localhost" or host.endswith(WIKI_BLOCKED_SUFFIXES):
        return "must be a public host name"
    for label in host.split("."):
        if not label or len(label) > 63 or not HOST_LABEL_RE.fullmatch(label):
            return "must be a public host name"
    tld = host.rsplit(".", 1)[1]
    if len(tld) < 2 or tld.isdigit():
        return "must be a public host name"
    return ""


def _check_string(
    value,
    label: str,
    errors: list[str],
    *,
    limit: int | None = None,
    allow_empty: bool = False,
) -> bool:
    if not isinstance(value, str):
        errors.append(f"{label}: expected a string")
        return False
    if not allow_empty and not value.strip():
        errors.append(f"{label}: must not be empty")
        return False
    if limit is not None and len(value) > limit:
        errors.append(f"{label}: must be at most {limit} characters")
        return False
    if has_bad_text(value):
        errors.append(f"{label}: contains control or invisible characters")
        return False
    return True


def _check_string_list(
    value,
    label: str,
    errors: list[str],
    *,
    limit: int | None = None,
    max_items: int | None = None,
) -> None:
    if not isinstance(value, list):
        errors.append(f"{label}: expected a list")
        return
    if max_items is not None and len(value) > max_items:
        errors.append(f"{label}: more than {max_items} entries (got {len(value)})")
    for index, item in enumerate(value):
        _check_string(item, f"{label}[{index}]", errors, limit=limit)


def _scan_free_strings(value, label: str, errors: list[str], *, depth: int = 1) -> None:
    """Recursively check string keys/values for control/invisible characters in machine bookkeeping."""
    if depth > MAX_NESTING_DEPTH:
        errors.append(f"{label}: nested deeper than {MAX_NESTING_DEPTH} levels")
        return
    if isinstance(value, str):
        if has_bad_text(value):
            errors.append(f"{label}: contains control or invisible characters")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_free_strings(item, f"{label}[{index}]", errors, depth=depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or has_bad_text(key):
                errors.append(f"{label}: key contains control or invisible characters")
            _scan_free_strings(item, f"{label}[{key!r}]", errors, depth=depth + 1)


def _check_string_map(
    value, label: str, errors: list[str], *, values: str = "str"
) -> None:
    if not isinstance(value, dict):
        errors.append(f"{label}: expected an object")
        return
    for key, item in value.items():
        _check_string(key, f"{label} key {key!r}", errors)
        if values == "str":
            _check_string(item, f"{label}[{key!r}]", errors)
        elif values == "dict":
            if not isinstance(item, dict):
                errors.append(f"{label}[{key!r}]: expected an object")
            else:
                _scan_free_strings(item, f"{label}[{key!r}]", errors)
        elif values == "list":
            if not isinstance(item, list):
                errors.append(f"{label}[{key!r}]: expected a list")
            else:
                for index, entry in enumerate(item):
                    _check_string(entry, f"{label}[{key!r}][{index}]", errors)


def _check_wiki_scope(value, errors: list[str]) -> None:
    if not isinstance(value, dict):
        errors.append("wiki_scope: expected an object")
        return
    for key, item in value.items():
        if key not in WIKI_SCOPE_TYPES:
            errors.append(f"wiki_scope: unknown key {key!r}")
            continue
        expected = WIKI_SCOPE_TYPES[key]
        if not isinstance(item, expected):
            errors.append(f"wiki_scope.{key}: expected a {expected.__name__}")
            continue
        if key == "rung":
            if item not in WIKI_SCOPE_RUNGS:
                errors.append(
                    f"wiki_scope.rung: must be one of {sorted(WIKI_SCOPE_RUNGS)}"
                )
        elif key == "wiki":
            _check_string(
                item, "wiki_scope.wiki", errors, limit=MAX_WIKI, allow_empty=False
            )
            if isinstance(item, str) and item:
                problem = wiki_url_error(item)
                if problem:
                    errors.append(f"wiki_scope.wiki: {problem}")
        elif key == "deny":
            _check_string_list(item, "wiki_scope.deny", errors)
        elif key == "season_parts":
            _check_string_map(item, "wiki_scope.season_parts", errors)
        elif key == "season_offsets":
            for season, offset in item.items():
                _check_string(
                    season, f"wiki_scope.season_offsets key {season!r}", errors
                )
                if isinstance(offset, bool) or not isinstance(offset, int):
                    errors.append(
                        f"wiki_scope.season_offsets[{season!r}]: expected an integer"
                    )
        elif key == "uncovered_ok":
            for index, entry in enumerate(item):
                if isinstance(entry, bool) or not isinstance(entry, (str, int)):
                    errors.append(
                        f"wiki_scope.uncovered_ok[{index}]: expected a string or integer"
                    )
                elif isinstance(entry, str) and has_bad_text(entry):
                    errors.append(
                        f"wiki_scope.uncovered_ok[{index}]: contains control or invisible characters"
                    )
        else:
            _check_string(item, f"wiki_scope.{key}", errors)


def _fold(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def _check_exact_only(doc: dict, errors: list[str]) -> None:
    """Marks on names and phrases: each takes its shape's length limit and must also be listed."""
    marks = doc["exact_only"]
    if not isinstance(marks, list):
        errors.append("exact_only: expected a list")
        return
    if len(marks) > MAX_ENTRIES:
        errors.append(f"exact_only: more than {MAX_ENTRIES} entries (got {len(marks)})")
    listed = {
        _fold(term)
        for key in ("names", "phrases")
        if isinstance(doc.get(key), list)
        for term in doc[key]
        if isinstance(term, str)
    }
    for index, item in enumerate(marks):
        label = f"exact_only[{index}]"
        phrase = isinstance(item, str) and " " in item.strip()
        limit = TERM_LIMITS["phrases" if phrase else "names"]
        if _check_string(item, label, errors, limit=limit) and _fold(item) not in listed:
            errors.append(f"{label}: {item!r} is not in names or phrases")


def validate_document(doc) -> list[str]:
    """Return every structural/safety error in one parsed glossary object."""
    if not isinstance(doc, dict):
        return ["glossary must be a JSON object"]
    errors: list[str] = []
    depth_error = _nesting_error(doc)
    if depth_error:
        errors.append(depth_error)
    for key in doc:
        if not isinstance(key, str) or key not in KNOWN_KEYS:
            errors.append(f"unknown key {key!r}")

    if "show" in doc:
        _check_string(doc["show"], "show", errors)

    if "wiki" in doc:
        wiki = doc["wiki"]
        if (
            _check_string(wiki, "wiki", errors, limit=MAX_WIKI, allow_empty=True)
            and wiki
            and (problem := wiki_url_error(wiki))
        ):
            errors.append(f"wiki: {problem}")

    if "initial_prompt" in doc:
        prompt = doc["initial_prompt"]
        if _check_string(
            prompt, "initial_prompt", errors, limit=MAX_PROMPT, allow_empty=True
        ) and (
            "\n" in prompt
            or "\r" in prompt
            or any(unicodedata.category(ch) in ("Zl", "Zp") for ch in prompt)
        ):
            errors.append("initial_prompt: must be one line")

    if "unanchored_repair" in doc and not isinstance(doc["unanchored_repair"], bool):
        errors.append("unanchored_repair: expected a boolean")
    if "_curated" in doc and not isinstance(doc["_curated"], bool):
        errors.append("_curated: expected a boolean")

    if "names" in doc:
        _check_string_list(
            doc["names"],
            "names",
            errors,
            limit=TERM_LIMITS["names"],
            max_items=MAX_ENTRIES,
        )
    if "phrases" in doc:
        _check_string_list(
            doc["phrases"],
            "phrases",
            errors,
            limit=TERM_LIMITS["phrases"],
            max_items=MAX_ENTRIES,
        )

    if "exact_only" in doc:
        _check_exact_only(doc, errors)

    if "hard_fixes" in doc:
        fixes = doc["hard_fixes"]
        if not isinstance(fixes, dict):
            errors.append("hard_fixes: expected an object")
        else:
            if len(fixes) > MAX_ENTRIES:
                errors.append(
                    f"hard_fixes: more than {MAX_ENTRIES} entries (got {len(fixes)})"
                )
            seen: dict[str, str] = {}
            for key, value in fixes.items():
                _check_string(
                    key,
                    f"hard_fixes key {key!r}",
                    errors,
                    limit=TERM_LIMITS["hard_fixes"],
                )
                _check_string(
                    value,
                    f"hard_fixes[{key!r}]",
                    errors,
                    limit=TERM_LIMITS["hard_fixes"],
                )
                if not isinstance(key, str):
                    continue
                folded = unicodedata.normalize("NFC", key).casefold()
                if folded in seen:
                    errors.append(
                        f"hard_fixes: duplicate key {key!r} (conflicts with {seen[folded]!r})"
                    )
                else:
                    seen[folded] = key
                if isinstance(value, str) and unicodedata.normalize(
                    "NFC", key
                ) == unicodedata.normalize("NFC", value):
                    errors.append(f"hard_fixes[{key!r}]: self-mapping fix")

    for key in ("verified", "known", "arc_titles_missing", "arc_waived"):
        if key in doc:
            _check_string_list(doc[key], key, errors)

    for key in ("arc_tags", "episode_tags", "arc_titles"):
        if key in doc:
            _check_string_map(doc[key], key, errors, values="list")

    if "arc_aliases" in doc:
        _check_string_map(doc["arc_aliases"], "arc_aliases", errors, values="str")

    if "arc_coverage" in doc:
        _check_string_map(doc["arc_coverage"], "arc_coverage", errors, values="dict")

    if "acquired" in doc:
        _check_string_map(doc["acquired"], "acquired", errors, values="dict")

    if "flagged" in doc:
        flagged = doc["flagged"]
        if not isinstance(flagged, dict):
            errors.append("flagged: expected an object")
        else:
            for key, item in flagged.items():
                _check_string(key, f"flagged key {key!r}", errors)
                if not isinstance(item, (str, dict)):
                    errors.append(f"flagged[{key!r}]: expected a string or object")
                else:
                    _scan_free_strings(item, f"flagged[{key!r}]", errors)

    if "wiki_scope" in doc:
        _check_wiki_scope(doc["wiki_scope"], errors)

    shareable = {key: doc[key] for key in SHAREABLE_KEYS if key in doc}
    try:
        payload = json.dumps(shareable, ensure_ascii=False).encode("utf-8")
    except (TypeError, UnicodeEncodeError) as exc:
        errors.append(f"shareable content cannot be encoded: {exc}")
    else:
        if len(payload) > MAX_SHAREABLE_BYTES:
            errors.append(
                f"shareable content is {len(payload)} bytes, over 64 KiB ({MAX_SHAREABLE_BYTES})"
            )

    return errors


def check_file(path: Path) -> list[str]:
    """Validate one glossary file, returning prefixed error lines."""
    if path.is_symlink():
        return [f"{path.name}: symlink is not allowed"]
    if is_sidecar(path.name):
        return [f"{path.name}: sidecar file is not allowed"]
    name_problem = _filename_error(path.name)
    if name_problem:
        return [f"{path.name!r}: {name_problem}"]
    try:
        size = path.stat().st_size
    except OSError as exc:
        return [f"{path.name}: unreadable glossary ({exc})"]
    if size > MAX_FILE_BYTES:
        return [
            (
                f"{path.name}: file is {size} bytes, over the "
                f"{MAX_FILE_BYTES // (1024 * 1024)} MiB raw file cap ({MAX_FILE_BYTES} bytes)"
            )
        ]
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path.name}: unreadable glossary ({exc})"]
    except UnicodeDecodeError:
        return [f"{path.name}: glossary is not valid UTF-8"]
    try:
        doc = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError) as exc:
        return [f"{path.name}: invalid JSON ({exc})"]
    try:
        errors = validate_document(doc)
    except RecursionError:
        return [f"{path.name}: JSON nesting is too deep"]
    return [f"{path.name}: {error}" for error in errors]


def glossary_files(root: Path) -> list[Path]:
    """The glossary JSON files directly under ``root``, excluding index.json and sidecars."""
    if not root.is_dir():
        return []
    return sorted(
        (
            path
            for path in root.iterdir()
            if path.is_file()
            and not path.is_symlink()
            and path.name.endswith(".json")
            and path.name != "index.json"
            and not is_sidecar(path.name)
        ),
        key=lambda path: (path.name.casefold(), path.name),
    )


def _tree_entries(root: Path) -> list[Path]:
    entries: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for path in children:
            if path.name == ".git":
                continue
            entries.append(path)
            if path.is_dir() and not path.is_symlink():
                stack.append(path)
    entries.sort(
        key=lambda path: (
            path.relative_to(root).as_posix().casefold(),
            path.relative_to(root).as_posix(),
        )
    )
    return entries


def check_repository(root: Path) -> list[str]:
    """Validate every glossary and reject sidecar files, symlinks and stray JSON in a repository root."""
    root = Path(root)
    if not root.is_dir():
        return [f"{root}: not a directory"]
    errors: list[str] = []
    if root.is_symlink():
        errors.append(f"{root}: symlink is not allowed")
    for path in _tree_entries(root):
        rel = path.relative_to(root)
        if path.is_symlink():
            errors.append(f"{rel}: symlink is not allowed")
            continue
        if path.is_dir():
            continue
        if is_sidecar(path.name):
            errors.append(f"{rel}: sidecar file is not allowed")
            continue
        if path.name.endswith(".json") and len(rel.parts) > 1:
            errors.append(
                f"{rel}: glossary JSON files must live at the repository root"
            )

    seen_names: dict[str, str] = {}
    seen_ids: dict[str, str] = {}
    seen_slugs: dict[str, str] = {}
    for path in glossary_files(root):
        folded = path.name.casefold()
        if folded in seen_names:
            errors.append(
                f"{path.name}: duplicate case-folded filename (conflicts with {seen_names[folded]})"
            )
        else:
            seen_names[folded] = path.name
        try:
            identity = glossary_identity(path.name)
        except ValueError as exc:
            errors.append(f"{path.name}: {exc}")
        else:
            show_id = identity["id"]
            if show_id in seen_ids:
                errors.append(
                    f"{path.name}: duplicate id {show_id!r} (conflicts with {seen_ids[show_id]})"
                )
            else:
                seen_ids[show_id] = path.name
            slug = identity["slug"]
            if slug in seen_slugs:
                errors.append(
                    f"{path.name}: duplicate slug {slug!r} (conflicts with {seen_slugs[slug]})"
                )
            else:
                seen_slugs[slug] = path.name
        errors.extend(check_file(path))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="glossary files or directories (default: repository root)",
    )
    args = parser.parse_args(argv)
    if not args.paths:
        root = Path(__file__).resolve().parent.parent
        errors = check_repository(root)
        count = len(glossary_files(root))
    else:
        errors = []
        count = 0
        for item in args.paths:
            if item.is_dir():
                errors.extend(check_repository(item))
                count += len(glossary_files(item))
            else:
                errors.extend(check_file(item))
                count += 1
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(f"glossary check: FAILED ({len(errors)} error(s))", file=sys.stderr)
        return 1
    print(f"glossary check: ok ({count} file(s))")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI in tests
    raise SystemExit(main())
