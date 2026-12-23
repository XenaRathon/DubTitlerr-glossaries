# DubTitlerr glossaries

Per-show name/spelling glossaries used by [DubTitlerr](https://github.com/XenaRathon/DubTitlerr)
to correct proper nouns in transcribed dub captions — character names, places, and
recurring terms that ASR routinely mangles (`Dothamingo` → `Doflamingo`,
`spondum` → `Spandam`).

## What's in a glossary file

One JSON file per show, named `<Show> (<Year>) {tvdb-<id>}.json` to match the show's
TVDB identity (a bare `<Show>.json` for shows without one, e.g. `One Pace.json`).
Fields vary a little by show, but the ones that matter to a contributor are:

- `show` — the display name used in prompts.
- `wiki` — the MediaWiki API endpoint DubTitlerr's glossary-verifier queries for
  canonical spellings.
- `names` — the proper-noun list the repair/name-correction stage guards against
  false positives with.
- `hard_fixes` — exact known-wrong → known-right pairs, applied unconditionally.
- `phrases` — multi-word terms treated as a unit rather than word-by-word.
- `unanchored_repair` — set `true` only for a show whose copies carry no
  Japanese-audio subtitles for the LLM repair stage to anchor on; see the note in
  DubTitlerr's own README before setting it.

Everything here is facts and short phrases — names, places, terms — mined from
public wikis and fansub tracks and verified against those same wikis, not
transcribed dialogue. Names and short terms only; never dialogue.

`index.json` is the generated catalogue used by DubTitlerr's glossary downloader
(schema 1: id, slug, title, year, tvdb, file, raw-byte sha256, scope, aliases, updated).
Run `python3 scripts/build_index.py` after changing any glossary file; CI checks that it is
current.

## Using a glossary

DubTitlerr reads whatever is mounted at `GLOSSARY_DIR`, never a copy bundled in its
own source tree. Point `GLOSSARY_DIR` at a clone of this repository, and a
`git pull` on the host is what keeps it current:

```sh
git clone https://github.com/XenaRathon/DubTitlerr-glossaries.git /path/to/glossaries
docker run ... -v /path/to/glossaries:/config/glossaries -e GLOSSARY_DIR=/config/glossaries ...
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Short version: open a PR against the show's
JSON file (or add a new one), name where the correction came from, and keep it to names
and short terms, never dialogue. Contributions are accepted under CC0 1.0 Universal.

A structural check runs on pushes and pull requests once the owner copies
[`ci/glossary-check.yml`](ci/glossary-check.yml) to `.github/workflows/glossary-check.yml`:
`scripts/check_glossaries.py` validates every glossary's shape, limits and wiki URLs, and
`scripts/build_index.py --check` verifies that `index.json` matches the glossary files. It
never queries a wiki — spelling verification is semantic and reviewed by hand, so a flaky
wiki check cannot turn away a first contribution.

## License

The glossary data in this repository is dedicated to the public domain under
[CC0 1.0 Universal](LICENSE). You can copy, modify, distribute and use it, including for
commercial purposes, all without asking permission.

Contributions are accepted under CC0 1.0 Universal (inbound = outbound): by opening a pull
request you dedicate your contribution under CC0-1.0 too. Keep contributions to names and
short terms only, never transcribed dialogue.
