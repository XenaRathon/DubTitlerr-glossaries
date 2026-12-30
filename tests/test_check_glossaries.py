"""Tests for the glossaries repository structural check and index builder."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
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


def test_current_files_pass():
    assert check.glossary_files(ROOT)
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
        ("exact_only", "Alice"),
        ("exact_only", None),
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


@pytest.mark.parametrize(
    "overrides",
    [
        {"exact_only": []},
        {"exact_only": ["Alice"]},
        {"exact_only": ["Grand Line"]},
        {"exact_only": ["aLICE"]},
        {"names": ["Pok\u00e9mon"], "exact_only": ["Poke\u0301mon"]},
        {"phrases": ["a " + "b" * 110], "exact_only": ["a " + "b" * 110]},
    ],
    ids=["empty", "name", "phrase", "case", "nfd", "long-phrase"],
)
def test_exact_only_accepted(tmp_path, overrides):
    path = write_doc(tmp_path, valid_doc(**overrides))
    assert check.check_file(path) == []


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"exact_only": ["Bob"]}, "exact_only[0]: 'Bob' is not in names or phrases"),
        ({"exact_only": ["Alice", 2]}, "exact_only[1]: expected a string"),
        ({"exact_only": [{}]}, "exact_only[0]: expected a string"),
        ({"exact_only": [""]}, "exact_only[0]: must not be empty"),
        ({"exact_only": ["Alice\x00"]}, "exact_only[0]: contains control"),
        ({"names": ["a" * 81], "exact_only": ["a" * 81]}, "exact_only[0]: must be at most 80"),
        ({"exact_only": ["Alice"] * 2001}, "exact_only: more than 2000"),
        ({"names": "Alice", "phrases": None, "exact_only": ["Alice"]}, "exact_only[0]: 'Alice' is not in"),
        ({"names": [["x"], 1], "phrases": [{}], "exact_only": ["Alice"]}, "exact_only[0]: 'Alice' is not in"),
    ],
)
def test_bad_exact_only_rejected(tmp_path, overrides, needle):
    path = write_doc(tmp_path, valid_doc(**overrides))
    errors = check.check_file(path)
    assert any(needle in e for e in errors), errors


def test_exact_only_without_names_or_phrases_rejected(tmp_path):
    path = write_doc(tmp_path, {"show": "X", "exact_only": ["Alice"]})
    errors = check.check_file(path)
    assert any("not in names or phrases" in e for e in errors), errors


def test_exact_only_counts_toward_shareable_size(tmp_path):
    names = [f"N{i:04d}" + "a" * 65 for i in range(600)]  # ~44 KiB once, ~88 KiB twice
    assert check.check_file(write_doc(tmp_path, valid_doc(names=names))) == []
    path = write_doc(tmp_path, valid_doc(names=names, exact_only=names))
    errors = check.check_file(path)
    assert any("64 KiB" in e for e in errors), errors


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
        "https://example.com../api.php",
        "https://example.com./api.php",
        "https://foo.home.arpa/api.php",
        "https://foo.localdomain/api.php",
        "https://foo.123/api.php",
        "https://foo.test/api.php",
        "https://foo.example/api.php",
        "https://test.fandom.com:0443/api.php",
        "https://test.fandom.com:/api.php",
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


def test_committed_index_covers_every_file():
    index_path = ROOT / "index.json"
    assert index_path.exists()
    doc = json.loads(index_path.read_text(encoding="utf-8"))
    assert doc["schema"] == 1
    entries = doc["entries"]
    files = check.glossary_files(ROOT)
    assert files
    assert len(entries) == len(files)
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


# --- Round 2 review fixes -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        '{"show":"X","wiki":"http://127.0.0.1/api.php","wiki":"https://ok.fandom.com/api.php"}',
        '{"show":"X","hard_fixes":{"a":"A","a":"B"}}',
        '{"show":"X","acquired":{"k":{"a":"A","a":"B"}}}',
    ],
    ids=["top-level", "hard-fixes", "nested"],
)
def test_duplicate_json_keys_rejected(tmp_path, raw):
    path = tmp_path / "Dup.json"
    path.write_text(raw, encoding="utf-8")
    errors = check.check_file(path)
    assert any("duplicate" in e.lower() or "json" in e.lower() for e in errors), errors


def test_deeply_nested_json_rejected_without_crashing(tmp_path):
    depth = 1200
    raw = '{"show":"X","acquired":' + '{"a":' * depth + "{}" + "}" * depth + "}"
    path = tmp_path / "Deep.json"
    path.write_text(raw, encoding="utf-8")
    errors = check.check_file(path)
    assert any(
        "json" in e.lower() or "nest" in e.lower() or "deep" in e.lower()
        for e in errors
    ), errors


def test_json_nesting_beyond_limit_rejected(tmp_path):
    value = {}
    node = value
    for _ in range(20):
        node["n"] = {}
        node = node["n"]
    path = write_doc(tmp_path, valid_doc(acquired={"a": value}))
    errors = check.check_file(path)
    assert any("nest" in e.lower() or "deep" in e.lower() for e in errors), errors


def test_symlinks_rejected_by_check_and_index(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    external = tmp_path / "outside.json"
    external.write_text(json.dumps(valid_doc(show="Outside")), encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (repo / "Linked.json").symlink_to(external)
    (repo / "Broken.json").symlink_to(tmp_path / "missing.json")
    (repo / "Broken.acquire-cache.json").symlink_to(tmp_path / "missing-sidecar.json")
    (repo / "LinkedDir").symlink_to(outside_dir, target_is_directory=True)

    errors = check.check_repository(repo)
    assert len([e for e in errors if "symlink" in e.lower()]) >= 4, errors
    assert any("symlink" in e.lower() for e in check.check_file(repo / "Linked.json"))
    with pytest.raises(ValueError, match="symlink"):
        build.build_index(repo, today="2026-12-22")


@pytest.mark.parametrize(
    "names",
    [
        ("Show A {tvdb-123}.json", "Show B {tvdb-123}.json"),
        ("Show {tvdb-001}.json", "Show {tvdb-1}.json"),
        ("Foo Bar.json", "Foo-Bar.json"),
        ("Show.json", "show.json"),
    ],
    ids=[
        "duplicate-tvdb-id",
        "tvdb-leading-zero",
        "duplicate-slug",
        "casefold-filename",
    ],
)
def test_duplicate_index_identity_rejected(tmp_path, names):
    for name in names:
        write_doc(tmp_path, valid_doc(show="Show"), name=name)
    with pytest.raises(ValueError, match="duplicate"):
        build.build_index(tmp_path, today="2026-12-22")
    errors = check.check_repository(tmp_path)
    assert any("duplicate" in e.lower() for e in errors), errors


def test_oversized_raw_file_rejected(tmp_path):
    path = tmp_path / "Huge.json"
    path.write_text(
        '{"show":"X","known":["' + "a" * (5 * 1024 * 1024) + '"]}', encoding="utf-8"
    )
    errors = check.check_file(path)
    assert any(
        "byte" in e.lower() or "large" in e.lower() or "mib" in e.lower()
        for e in errors
    ), errors


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nonstandard_json_constants_rejected(tmp_path, constant):
    path = tmp_path / "Constant.json"
    path.write_text(
        '{"show":"X","acquired":{"a":{"v":' + constant + "}}}", encoding="utf-8"
    )
    errors = check.check_file(path)
    assert any(
        "json" in e.lower() or "constant" in e.lower() or "nan" in e.lower()
        for e in errors
    ), errors


@pytest.mark.parametrize(
    "name", ["Show\u202ename.json", "Show\nname.json", ".Hidden.json", "-dash.json"]
)
def test_bad_glossary_filename_rejected(tmp_path, name):
    write_doc(tmp_path, valid_doc(), name=name)
    errors = check.check_repository(tmp_path)
    assert any("filename" in e.lower() for e in errors), errors


def test_json_file_in_subdirectory_rejected(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "Evil.json").write_text(
        json.dumps(valid_doc(wiki="http://127.0.0.1/api.php")), encoding="utf-8"
    )
    errors = check.check_repository(tmp_path)
    assert any(
        "root" in e.lower() or "subdirectory" in e.lower() or "sub/" in e
        for e in errors
    ), errors


@pytest.mark.parametrize("bad_date", ["9999-99-99", "2026-02-30", "2026-13-01"])
def test_invalid_previous_updated_date_not_preserved(tmp_path, bad_date):
    path = tmp_path / "Example (2024) {tvdb-654}.json"
    raw = json.dumps(valid_doc(show="Example"), ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    (tmp_path / "index.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "entries": [
                    {
                        "file": path.name,
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "updated": bad_date,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    doc = build.build_index(tmp_path, today="2026-12-22")
    assert doc["entries"][0]["updated"] == "2026-12-22"
    assert doc["generated"] == "2026-12-22"


def test_ci_workflow_pins_actions_and_hardens_checkout():
    workflow = (ROOT / ".github" / "workflows" / "glossary-check.yml").read_text(encoding="utf-8")
    assert re.search(r"actions/checkout@[0-9a-f]{40}\b", workflow), workflow
    assert re.search(r"actions/setup-python@[0-9a-f]{40}\b", workflow), workflow
    assert "persist-credentials: false" in workflow
    assert re.search(r"timeout-minutes:\s*5\b", workflow), workflow
