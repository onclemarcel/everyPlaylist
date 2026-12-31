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
  The map is 22,648 x 1,500 px, so raw pixel distance is dominated by the vertical axis.
- Genre colour = 3 more acoustic dimensions (inferred from extremes, undocumented):
  R ~ energy (metal high, piano low), G ~ musical/tonal vs noise (white noise/rain low),
  B ~ instrumentalness (piano/focus high, sertanejo/spoken word low).
- 2D map proximity is a poor similarity measure. Measured on 47 genres, recall@20 of each genre's
  own `nearby` list: 2D pixels 13%, 2D z-scored 18%, RGB only 17%, 5D (z-scored map + RGB) 47%
  (random 0.3%). Example: pune indie is memphis blues' #1 2D neighbour but #1183 in 5D.
  Implemented as `EveryNoise.features()` / `neighbours()`; `--hop nearby|5d|map`, `--steer`, `--cohesion`.
- About 5% of everynoise artists have no sample track ("(no sample available)"); they can only be
  name-matched on Deezer.
- Deezer advanced search (`artist:"X" track:"Y"`) is unreliable (returns 0 even for Mazzy Star);
  use a plain `"X Y"` query and verify artist + title.
- Deezer public API has no AI flag on album/track/artist objects (AI tags exist only in the apps).
  Quota: 50 requests / 5 s, error code 4. Some titles contain stray C1 control chars (e.g. `\u0081`).
- Writing playlists via the API needs an OAuth app; the user chose CSV import (works directly in
  the Deezer Windows app).
- Deezer track metadata is thin: `bpm` filled for ~28% of tracks, `gain` always (mastering
  loudness), `rank` (popularity), no audio features. Album `genre_id` = ~26 broad genres, ~12%
  unknown, and labels are odd (memphis blues albums are mostly "Rock"). `/artist/{id}/top` returns
  the whole catalogue (up to 100), not strictly sorted by `rank`; top-track items have no dates.
- Deezer related artists = listener similarity; only ~15% overlap with the everynoise genre page
  (shoegaze sample). Hence `--similar-source consensus` (default). Duplicate Deezer profiles of one
  act exist (Malory / MALORY): artists are also de-duplicated by normalised name.
- `everyplaylist/genrecheck.py`: per-genre Deezer genre profile from track-matched artists, used to
  reject name-only namesakes.

## Offline mirror (Dec 2026)
- HTTrack project of everynoise at `../EveryNoise/EveryNoise` (sibling of this repo). HTTrack keeps
  page bodies in `hts-cache/new.zip` (~2 GB compressed, unreadable while HTTrack runs: the zip
  directory is written at the end) and writes the mirror folder `everynoise.com/` last;
  `hts-cache/new.txt` is the readable download log (tab-separated, URL in column 8).
- `everynoise1d-<slug>.html` (~3.2 MB each, same slug as `engenremap-<slug>`): every genre ranked
  against the root, row title `overlap: X, acoustic distance: Y`. Sorted by overlap, then by
  acoustic distance. Overlap is sparse (~20 nonzero per genre). Parses in ~17 ms per page.
- `everyplaylist/offline.py`: `PageSource` (zip -> mirror folder -> cache), `build()` ->
  `cache/everynoise.db`, `OfflineDB` queries. `EveryNoise(local=PageSource(...))` reads pages offline.
- Planned next: `--offline`, route planning (`--from`/`--to` genre sets over overlap + acoustic
  distance), artist-driven genre loop (Deezer similar artists -> reverse index -> next genre).

## Conventions
- Each run writes `playlists/<name>.csv` (import) and `<name>.json` (params, seed, genre path,
  per-track provenance, rejected artists with reasons). Use the JSON to tune options.
- The user wants to keep iterating on the generation options.
