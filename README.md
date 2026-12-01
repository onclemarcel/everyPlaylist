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
| `--steer` | none | Drift on the map: `organic` (down), `electric` (up), `atmospheric` (left), `bouncy` (right) |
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
