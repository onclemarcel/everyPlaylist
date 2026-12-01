# everyPlaylist

Python CLI (stdlib only, Python 3.12) that walks the everynoise.com genre map, picks artists,
finds them on Deezer and writes a playlist CSV to `playlists/`. The user imports the CSV with
the Deezer Windows app. Run from the repo root: `python -m everyplaylist --help`.

## Layout
- `everyplaylist/net.py`: per-host throttle, retries, disk cache (`cache/`, gitignored).
- `everyplaylist/everynoise.py`: scraper. Home page = 6,291 genres with map positions; genre page =
  `item` (artists, ordered by popularity, title `e.g. Artist "Track"`), `nearbyitem` (similar
  genres), `mirroritem` (opposite genres).
- `everyplaylist/deezer.py`: public read-only Deezer API (no auth). Artist resolution matches the
  everynoise sample track first ("track match"), then falls back to exact name with most fans.
- `everyplaylist/aifilter.py`: heuristic AI / content-farm filter, plus `ai_blocklist.txt`.
- `everyplaylist/wander.py`: genre walk + track collection. `cli.py`: options and CSV/JSON output.

## Facts learned (Dec 2026)
- everynoise is frozen (late 2023 snapshot). It blocks some fetchers (403), but plain urllib with
  UA `everyPlaylist/0.1 (personal playlist script)` gets 200. Keep >= 3 s between requests; pages
  are cached forever.
- Map axes: up = mechanical/electric, down = organic, left = dense/atmospheric, right = spiky/bouncy.
- Deezer advanced search (`artist:"X" track:"Y"`) is unreliable (returns 0 even for Mazzy Star);
  use a plain `"X Y"` query and verify artist + title.
- Deezer public API has no AI flag on album/track/artist objects (AI tags exist only in the apps).
  Quota: 50 requests / 5 s, error code 4. Some titles contain stray C1 control chars (e.g. `\u0081`).
- Writing playlists via the API needs an OAuth app; the user chose CSV import instead.

## Conventions
- Each run writes `playlists/<name>.csv` (import) and `<name>.json` (params, seed, genre path,
  per-track provenance, rejected artists with reasons). Use the JSON to tune options.
- The user wants to keep iterating on the generation options.
