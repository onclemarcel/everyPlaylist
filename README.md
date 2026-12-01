# everyPlaylist

Wander the [Every Noise at Once](https://everynoise.com) genre map, pick artists on the way,
find them on Deezer and write a playlist CSV you can import into Deezer.

Pure Python 3 standard library: nothing to install.

## Quick start

```
python -m everyplaylist --start shoegaze
python -m everyplaylist --list-genres gaze          # find genre names
python -m everyplaylist --start random --hops 8 --steer organic --depth 0.5-1
```

Each run writes two files to `playlists/`:
- `<name>.csv`: Title, Artist, Album, ISRC, Deezer URL, Genre, Role. Import this one.
- `<name>.json`: the parameters (including the random seed), the genre path, where each track
  came from, and which artists were rejected and why.

## Options

| Option | Default | Effect |
|---|---|---|
| `--start` | random | Start genre (exact name) or `random` |
| `--hops` | 5 | Number of genres visited |
| `--jump` | 0.1 | Chance per hop of leaving the neighbourhood |
| `--jump-to` | random | Where a jump lands: `random` genre or a `mirror` (opposite) genre |
| `--hop` | nearby | Next-genre candidates: the genre's own `nearby` list, its closest genres in the `5d` space, or its on-screen `map` neighbours (acoustic coincidences) |
| `--steer` | none | Drift direction in the 5D space, e.g. `instrumental:2,calm` (see below) |
| `--cohesion` | 0.5 | When steering: 0 = largest possible steps in the direction, 1+ = small cautious steps |
| `--artists-per-genre` | 3 | Seed artists taken from each genre |
| `--depth` | 0-1 | Slice of the genre's popularity ranking: `0-0.2` best known, `0.5-1` deep cuts |
| `--tracks-per-artist` | 2 | Tracks per seed artist |
| `--track-pick` | random | `top` = most popular first, `random` = random among the top 10 |
| `--similar` | 1 | Similar artists added after each seed |
| `--similar-source` | deezer | `deezer` related artists, or `everynoise` nearest artists on the genre map |
| `--similar-tracks` | 1 | Tracks per similar artist |
| `--length` | 50 | Maximum tracks |
| `--ai-filter` | normal | `off`, `normal`, `strict` |
| `--cutoff-year` | 2023 | First release this year or later counts as suspicious |
| `--name`, `--out-dir`, `--shuffle`, `--no-isrc`, `--seed`, `--quiet` | | Output control |
| `--list-genres TEXT`, `--neighbours GENRE` | | Explore genre names, or a genre's 5D profile and neighbours |

## The 5D genre space

On everynoise, on-screen closeness is misleading: the page is 22,648 px tall and only 1,500 px
wide, and the colour of each genre carries three more acoustic dimensions. The generator places
each genre in a 5D space, each axis rescaled so 0 = average genre:

| Axis | + steer word | - steer word | Source |
|---|---|---|---|
| electric | `electric` | `organic` | vertical position (documented) |
| bouncy | `bouncy` | `atmospheric` | horizontal position (documented) |
| energy | `energetic` | `calm` | red channel (inferred) |
| melodic | `melodic` | `noisy` | green channel (inferred) |
| instrumental | `instrumental` | `vocal` | blue channel (inferred) |

Measured on 47 genres, the 5D neighbours recover 47% of each genre's own `nearby` list, against
13% for on-screen distance (`python tools/map_vs_nearby.py` reproduces the measurement). Steering keeps the walk close to the current genre while favouring
steps in the requested direction, and each hop's profile is printed and saved in the JSON report.
The progression is acoustic, not cultural: blues steered towards `electric,energetic` passes
through Afro-Cuban music, French bawdy songs, Angolan semba and kuduro before reaching soca.

## The AI filter

Deezer tags AI-generated albums in its apps but not in its public API, so the filter works from
catalogue patterns and from trust:

- **Trusted:** everynoise artists matched on Deezer through their everynoise sample track. They were
  on the map before it froze in late 2023, ahead of the AI-music surge.
- **Scored:** everything else (Deezer related artists, name-only matches). Points for a first release
  at or after the cutoff year, extreme release rates, many releases with almost no fans, recent
  singles-only catalogues. `strict` rejects at a lower score and rejects every artist whose first
  release falls at or after the cutoff year.
- **Blocklist:** `ai_blocklist.txt`, one artist name or Deezer ID per line, always rejected.

It catches content-farm artists in general, not only AI ones, and it can miss AI acts that look
like ordinary artists. Check the `rejected` list in the JSON report and use the blocklist for misses.
For the safest playlists use `--similar-source everynoise --ai-filter strict`.

## Notes

- everynoise.com is a frozen snapshot. Pages are cached in `cache/` forever and fetched at most
  one every 3 seconds. Deezer answers are cached for 14 days.
