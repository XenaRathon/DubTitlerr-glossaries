# Contributing

Thanks for improving a glossary. This repository holds one JSON file per show;
most contributions are one of two shapes. By opening a pull request you agree to
dedicate your contribution under **CC0-1.0** (CC0 1.0 Universal, inbound = outbound),
the same public-domain licence as the repository's glossary data. Names and short
terms only — never transcribed dialogue.

## Fixing a wrong or missing name

1. Open the show's file (or create one if it doesn't exist yet — copy the shape of
   an existing file, filling in `show`, `wiki`, and an initial `names` list).
2. Add the correct spelling to `names` (or `hard_fixes` for a specific
   wrong-spelling → right-spelling pair you've actually seen ASR produce).
3. In the PR description, say where the spelling comes from — the show's own wiki,
   official subtitles, or another primary source. "I'm sure this is right" isn't
   enough on its own; a link is.
4. Run `python3 scripts/build_index.py` so `index.json` is current, and
   `python3 scripts/check_glossaries.py` before opening the PR.

## Adding a new show

Name the file `<Show> (<Year>) {tvdb-<id>}.json`, matching the show's TVDB entry
(look up the ID at [thetvdb.com](https://thetvdb.com) if you don't have it handy).
Start with `show`, `wiki` (the show's MediaWiki API endpoint, usually
`https://<show>.fandom.com/api.php`), and a `names` list of the recurring
proper nouns you already know matter. Run `python3 scripts/build_index.py` so the
new show is listed in `index.json`.

## Review

Once the owner copies `ci/glossary-check.yml` to `.github/workflows/glossary-check.yml`,
pushes and pull requests get a structural check: `scripts/check_glossaries.py` and
`scripts/build_index.py --check`. It never queries a wiki; someone still reads every
PR by hand for spelling and sources, which is also why there's no fixed turnaround
time. A PR that names its source is much faster to review than one that doesn't.

## What doesn't belong here

- Transcribed dialogue, translated lines, or anything that isn't a name, place, or
  short recurring term. Names and short terms only — never dialogue.
- Anything from a source you don't have the right to redistribute — public wikis
  and official subtitles are fine; someone else's fansub script pasted wholesale is
  not.
