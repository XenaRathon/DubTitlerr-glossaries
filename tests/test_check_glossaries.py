"""Tests for the glossaries repository structural check and index builder."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load("check_glossaries")
build = _load("build_index")


def valid_doc(**overrides):
    doc = {
        "show": "Test Show",
        "wiki": "https://test.fandom.com/api.php",
        "initial_prompt": "This is Test Show. Spell names correctly: Alice.",
        "unanchored_repair": False,
        "names": ["Alice"],
        "phrases": ["Grand Line"],
        "hard_fixes": {"alce": "Alice"},
        "verified": ["Alice"],
        "flagged": {},
        "known": [],
        "acquired": {},
        "arc_titles": {},
        "arc_coverage": {},
        "arc_titles_missing": [],
        "arc_tags": {},
        "episode_tags": {},
        "arc_aliases": {},
        "arc_waived": [],
        "wiki_scope": {"rung": "whole_wiki", "wiki": "https://test.fandom.com/api.php"},
        "_curated": False,
    }
    doc.update(overrides)
    return doc


def write_doc(
    tmp_path: Path, doc: dict, name: str = "Test Show (2024) {tvdb-123}.json"
) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def test_current_15_files_pass_and_count_is_15():
    files = check.glossary_files(ROOT)
    assert len(files) == 15
    assert check.check_repository(ROOT) == []


def test_valid_fixture_passes(tmp_path):
    path = write_doc(tmp_path, valid_doc())
    assert check.check_file(path) == []


def test_cli_accepts_current_repository():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_glossaries.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_invalid_json_rejected(tmp_path):
    path = tmp_path / "Broken.json"
    path.write_text("{not json", encoding="utf-8")
    errors = check.check_file(path)
    assert errors and "JSON" in errors[0]


def test_top_level_non_object_rejected(tmp_path):
    path = tmp_path / "List.json"
    path.write_text("[]", encoding="utf-8")
    errors = check.check_file(path)
    assert errors and "object" in errors[0]


@pytest.mark.parametrize(
    "key,bad_value",
    [
        ("show", 1),
        ("wiki", 1),
        ("initial_prompt", []),
        ("unanchored_repair", "yes"),
        ("names", "Alice"),
        ("phrases", {}),
        ("hard_fixes", []),
        ("verified", "Alice"),
        ("flagged", []),
        ("known", {}),
        ("acquired", []),
        ("arc_titles", []),
        ("arc_coverage", []),
        ("arc_titles_missing", {}),
        ("arc_tags", []),
        ("episode_tags", []),
        ("arc_aliases", []),
        ("arc_waived", {}),
        ("wiki_scope", []),
        ("_curated", "yes"),
    ],
)
def test_wrong_types_rejected(tmp_path, key, bad_value):
    path = write_doc(tmp_path, valid_doc(**{key: bad_value}))
    errors = check.check_file(path)
    assert errors, f"{key} should have been rejected"


@pytest.mark.parametrize(
    "doc,needle",
    [
        (valid_doc(names=["Alice", 2]), "names"),
        (valid_doc(phrases=["Grand Line", None]), "phrases"),
        (valid_doc(hard_fixes={"a": 2}), "hard_fixes"),
        (valid_doc(verified=["Alice", 2]), "verified"),
        (valid_doc(known=[{}]), "known"),
        (valid_doc(acquired={"a": "not-a-dict"}), "acquired"),
        (valid_doc(arc_tags={"Alice": "Water 7"}), "arc_tags"),
        (valid_doc(episode_tags={"Alice": [1]}), "episode_tags"),
        (valid_doc(arc_titles={"Water 7": "not-list"}), "arc_titles"),
        (valid_doc(arc_aliases={"Water 7": 2}), "arc_aliases"),
        (valid_doc(flagged={"Alice": 2}), "flagged"),
    ],
)
def test_wrong_nested_types_rejected(tmp_path, doc, needle):
    path = write_doc(tmp_path, doc)
    errors = check.check_file(path)
    assert any(needle in e for e in errors), errors


def test_unknown_key_rejected(tmp_path):
    path = write_doc(tmp_path, valid_doc(mystery="nope"))
    errors = check.check_file(path)
    assert any("unknown key" in e and "mystery" in e for e in errors), errors


def test_shareable_content_over_64_kib_rejected(tmp_path):
    names = [
        f"N{i:04d}" + "a" * 65 for i in range(1200)
    ]  # 70 chars each, under 2000 count
    path = write_doc(tmp_path, valid_doc(names=names))
    errors = check.check_file(path)
    assert any("64 KiB" in e or "shareable" in e for e in errors), errors


def test_exactly_2000_names_accepted(tmp_path):
    path = write_doc(tmp_path, valid_doc(names=[f"N{i}" for i in range(2000)]))
    assert check.check_file(path) == []


@pytest.mark.parametrize("field", ["names", "phrases", "hard_fixes"])
def test_over_2000_entries_rejected(tmp_path, field):
    if field == "hard_fixes":
        doc = valid_doc(hard_fixes={f"k{i}": f"v{i}" for i in range(2001)})
    else:
        doc = valid_doc(**{field: [f"e{i}" for i in range(2001)]})
    path = write_doc(tmp_path, doc)
    errors = check.check_file(path)
    assert any("2000" in e for e in errors), errors


@pytest.mark.parametrize(
    "doc,needle",
    [
        (valid_doc(names=["a" * 81]), "names"),
        (valid_doc(phrases=["a" * 121]), "phrases"),
        (valid_doc(hard_fixes={"k" * 121: "ok"}), "hard_fixes"),
        (valid_doc(hard_fixes={"ok": "v" * 121}), "hard_fixes"),
        (valid_doc(initial_prompt="x" * 513), "initial_prompt"),
        (valid_doc(wiki="https://test.fandom.com/" + "a" * 300), "wiki"),
    ],
)
def test_length_limits_rejected(tmp_path, doc, needle):
    path = write_doc(tmp_path, doc)
    errors = check.check_file(path)
    assert any(needle in e for e in errors), errors


def test_prompt_must_be_one_line(tmp_path):
    path = write_doc(tmp_path, valid_doc(initial_prompt="line one\nline two"))
    errors = check.check_file(path)
    assert any(
        "initial_prompt" in e and ("line" in e or "control" in e) for e in errors
    ), errors


@pytest.mark.parametrize("bad", ["\x00", "\x07", "\u200b", "\u2028", "\u2060"])
def test_control_and_invisible_characters_rejected(tmp_path, bad):
    path = write_doc(tmp_path, valid_doc(names=["Alice" + bad]))
    errors = check.check_file(path)
    assert any("control" in e or "invisible" in e for e in errors), errors


def test_self_mapping_fix_rejected(tmp_path):
    path = write_doc(tmp_path, valid_doc(hard_fixes={"Alice": "Alice"}))
    errors = check.check_file(path)
    assert any("self" in e for e in errors), errors


def test_case_changing_fix_is_not_a_self_mapping(tmp_path):
    path = write_doc(tmp_path, valid_doc(hard_fixes={"alice": "Alice"}))
    assert check.check_file(path) == []


def test_duplicate_case_variant_fix_keys_rejected(tmp_path):
    path = write_doc(tmp_path, valid_doc(hard_fixes={"Zoro": "Luffy", "zoro": "Luffy"}))
    errors = check.check_file(path)
    assert any("duplicate" in e.lower() for e in errors), errors


@pytest.mark.parametrize(
    "url",
    [
        "http://test.fandom.com/api.php",
        "ftp://test.fandom.com/api.php",
        "https://127.0.0.1/api.php",
        "https://[::1]/api.php",
        "https://user:pass@test.fandom.com/api.php",
        "https://test.fandom.com:8443/api.php",
        "https://localhost/api.php",
        "https://test.local/api.php",
        "https://test/api.php",
        "https://-bad.example.com/api.php",
        "https://bad_host.example.com/api.php",
        "https:///api.php",
    ],
)
def test_unsafe_wiki_urls_rejected(tmp_path, url):
    path = write_doc(tmp_path, valid_doc(wiki=url))
    errors = check.check_file(path)
    assert any("wiki" in e.lower() for e in errors), (url, errors)


@pytest.mark.parametrize(
    "url",
    [
        "https://test.fandom.com/api.php",
        "https://bulbapedia.bulbagarden.net/w/api.php",
        "https://test.example.com:443/api.php",
    ],
)
def test_valid_wiki_urls_accepted(tmp_path, url):
    path = write_doc(tmp_path, valid_doc(wiki=url))
    assert check.check_file(path) == []


def test_wiki_scope_bad_url_rejected(tmp_path):
    path = write_doc(
        tmp_path,
        valid_doc(
            wiki_scope={"rung": "whole_wiki", "wiki": "http://127.0.0.1/api.php"}
        ),
    )
    errors = check.check_file(path)
    assert any("wiki_scope" in e for e in errors), errors


def test_wiki_scope_bad_rung_rejected(tmp_path):
    path = write_doc(
        tmp_path,
        valid_doc(
            wiki_scope={"rung": "bad", "wiki": "https://test.fandom.com/api.php"}
        ),
    )
    errors = check.check_file(path)
    assert any("wiki_scope" in e for e in errors), errors


@pytest.mark.parametrize(
    "sidecar",
    [
        "Show.lastrun.json",
        "Show.acquire-cache.json",
        "Show.acquire.journal.jsonl",
        "Show.json.bak-20261222",
        "Show.json.lock",
        "Show.review-pending",
    ],
)
def test_sidecar_files_rejected(tmp_path, sidecar):
    write_doc(tmp_path, valid_doc())
    (tmp_path / sidecar).write_text("{}", encoding="utf-8")
    errors = check.check_repository(tmp_path)
    assert any("sidecar" in e for e in errors), errors


def test_build_index_fields_hashes_and_identity(tmp_path):
    raw = json.dumps(valid_doc(), ensure_ascii=False).encode("utf-8")
    (tmp_path / "Sample Show (2024) {tvdb-123}.json").write_bytes(raw)
    (tmp_path / "One Pace.json").write_text(
        json.dumps(valid_doc(show="One Pace")), encoding="utf-8"
    )
    doc = build.build_index(tmp_path, today="2026-12-22")
    assert doc["schema"] == 1
    entries = {e["file"]: e for e in doc["entries"]}
    assert set(entries) == {"Sample Show (2024) {tvdb-123}.json", "One Pace.json"}
    entry = entries["Sample Show (2024) {tvdb-123}.json"]
    assert entry["id"] == "tvdb:123"
    assert entry["slug"] == "sample-show-2024"
    assert entry["title"] == "Sample Show"
    assert entry["year"] == 2024
    assert entry["tvdb"] == 123
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert entry["scope"] == {"kind": "show"}
    assert entry["aliases"] == ["Sample Show (2024) {tvdb-123}"]
    assert entry["updated"] == "2026-12-22"
    assert "/" not in entry["file"] and "\\" not in entry["file"]
    one = entries["One Pace.json"]
    assert one["id"] == "repo:one-pace"
    assert one["slug"] == "one-pace"
    assert one["title"] == "One Pace"
    assert one["year"] is None
    assert one["tvdb"] is None
    assert one["scope"] == {"kind": "show"}
    assert one["aliases"] == ["One Pace"]


def test_build_index_is_deterministic_and_later_day_check_passes(tmp_path):
    (tmp_path / "Example (2024) {tvdb-654}.json").write_text(
        json.dumps(valid_doc(show="Example")), encoding="utf-8"
    )
    rc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rc.returncode == 0, rc.stderr
    first = (tmp_path / "index.json").read_text(encoding="utf-8")

    # A later day (and a later file mtime) must not make the committed index stale.
    (tmp_path / "Example (2024) {tvdb-654}.json").touch()
    later = build.build_index(tmp_path, today="2027-01-01")
    assert build.render_index(later) == first

    rc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
            "--check",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rc.returncode == 0, rc.stderr


def test_build_index_check_fails_when_a_file_changes_without_rebuild(tmp_path):
    path = tmp_path / "Example (2024) {tvdb-654}.json"
    path.write_text(json.dumps(valid_doc(show="Example")), encoding="utf-8")
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
        ],
        check=True,
    )
    path.write_text(
        json.dumps(valid_doc(show="Example", names=["Changed"])), encoding="utf-8"
    )
    rc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
            "--check",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rc.returncode != 0
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
        ],
        check=True,
    )
    rc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_index.py"),
            "--root",
            str(tmp_path),
            "--check",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rc.returncode == 0, rc.stderr


def test_committed_index_covers_all_15_files():
    index_path = ROOT / "index.json"
    assert index_path.exists()
    doc = json.loads(index_path.read_text(encoding="utf-8"))
    assert doc["schema"] == 1
    entries = doc["entries"]
    files = check.glossary_files(ROOT)
    assert len(entries) == len(files) == 15
    by_file = {e["file"]: e for e in entries}
    assert set(by_file) == {p.name for p in files}
    assert by_file["One Pace.json"]["id"] == "repo:one-pace"
    for path in files:
        entry = by_file[path.name]
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert entry["scope"] == {"kind": "show"}
        assert isinstance(entry["updated"], str) and len(entry["updated"]) == 10
        assert "/" not in entry["file"]


def test_committed_index_is_current():
    rc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_index.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rc.returncode == 0, rc.stderr
