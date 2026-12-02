"""Command line entry point: python -m everyplaylist --start shoegaze ..."""
import argparse
import csv
import datetime
import json
import random
import re
import sys
from dataclasses import asdict
from pathlib import Path

from .aifilter import AIFilter
from .deezer import Deezer
from .everynoise import STEER_WORDS, EveryNoise
from .genrecheck import GenreCheck
from .wander import Wanderer, describe, parse_steer

ROOT = Path(__file__).resolve().parent.parent


def steer_spec(s):
    try:
        vec = parse_steer(s)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))
    return {"spec": s, "vector": vec} if vec else None


def show_neighbours(en, name):
    g = en.find_genre(name)
    if g is None:
        print(f"Unknown genre '{name}'.")
        return 2
    print(f"{g.name}: {describe(en.features(g))}\n")
    near5, near2 = en.neighbours(g, 12), en.neighbours(g, 12, space="map")
    print(f"{'closest in 5D':34} closest on screen")
    for a, b in zip(near5, near2):
        print(f"{a.name:34} {b.name}")
    return 0


def depth_range(s):
    try:
        lo, hi = (float(x) for x in s.split("-"))
        assert 0 <= lo < hi <= 1
        return lo, hi
    except Exception:
        raise argparse.ArgumentTypeError("expected LO-HI with 0 <= LO < HI <= 1, e.g. 0.3-1")


def year_range(s):
    try:
        a, b = s.split("-")
        lo, hi = int(a) if a else 0, int(b) if b else 9999
        assert lo <= hi
        return lo, hi
    except Exception:
        raise argparse.ArgumentTypeError("expected FROM-TO years, e.g. 1985-1999, 2000- or -1979")


def build_parser():
    p = argparse.ArgumentParser(
        prog="everyplaylist",
        description="Wander the everynoise.com genre map and build a Deezer playlist CSV.")
    walk = p.add_argument_group("walk")
    walk.add_argument("--start", default="random", help='start genre name (exact, see --list-genres) or "random"')
    walk.add_argument("--hops", type=int, default=5, help="number of genres to visit (default 5)")
    walk.add_argument("--jump", type=float, default=0.1,
                      help="probability of leaving the neighbourhood at each hop (default 0.1)")
    walk.add_argument("--jump-to", choices=["random", "mirror"], default="random",
                      help="where a jump lands: any genre, or one of the opposite genres")
    walk.add_argument("--hop", choices=["nearby", "5d", "map"], default="nearby",
                      help="next-genre candidates: the genre's own nearby list (default), its closest "
                           "genres in the 5D acoustic space, or its on-screen neighbours on the 2D page "
                           "(acoustic coincidences, often very different music)")
    walk.add_argument("--steer", type=steer_spec, default=None, metavar="WORDS",
                      help="drift direction in the 5D space, comma-separated words with optional "
                           "weights, e.g. 'instrumental:2,calm'. Words: " + ", ".join(STEER_WORDS))
    walk.add_argument("--cohesion", type=float, default=0.5,
                      help="when steering, penalty for big jumps: 0 = go as far as possible in the "
                           "direction, 1+ = small cautious steps (default 0.5)")

    pick = p.add_argument_group("artists and tracks")
    pick.add_argument("--artists-per-genre", type=int, default=3)
    pick.add_argument("--depth", type=depth_range, default=(0.0, 1.0),
                      help="slice of each genre's popularity ranking to pick from: "
                           "0-0.2 = best known, 0.5-1 = deep cuts (default 0-1)")
    pick.add_argument("--tracks-per-artist", type=int, default=2)
    pick.add_argument("--track-depth", type=depth_range, default=(0.0, 0.25),
                      help="slice of the artist's songs ranked by Deezer popularity: 0-0.25 = hits "
                           "(default), 0.5-1 = deep cuts")
    pick.add_argument("--track-pick", choices=["top", "random"], default="random",
                      help="take tracks from the --track-depth slice in popularity order, or at random")
    pick.add_argument("--years", type=year_range, default=None, metavar="FROM-TO",
                      help="only tracks released in these years, e.g. 1985-1999, 2000-, -1979 "
                           "(release dates of remasters and compilations count as released)")
    pick.add_argument("--similar", type=int, default=1, help="similar artists added per seed artist")
    pick.add_argument("--similar-source", choices=["consensus", "deezer", "everynoise"], default="consensus",
                      help="consensus (default) = Deezer related artists that everynoise also lists in the "
                           "genre or a nearby one, falling back to everynoise map neighbours; deezer = "
                           "Deezer related artists only; everynoise = nearest artists on the genre map")
    pick.add_argument("--consensus-genres", type=int, default=5,
                      help="nearby genres whose artists count for consensus (default 5; each new genre "
                           "page costs one polite everynoise fetch)")
    pick.add_argument("--no-genre-check", dest="genre_check", action="store_false",
                      help="accept name-only Deezer matches without checking their Deezer album genres")
    pick.add_argument("--similar-tracks", type=int, default=1, help="tracks per similar artist")
    pick.add_argument("--length", type=int, default=50, help="maximum number of tracks (default 50)")

    ai = p.add_argument_group("AI filter")
    ai.add_argument("--ai-filter", choices=["off", "normal", "strict"], default="normal")
    ai.add_argument("--cutoff-year", type=int, default=2023,
                    help="artists whose first release is this year or later are suspicious (default 2023)")

    out = p.add_argument_group("output")
    out.add_argument("--name", help="playlist name (default: start genre + date)")
    out.add_argument("--out-dir", default=str(ROOT / "playlists"))
    out.add_argument("--shuffle", action="store_true", help="shuffle the final track order")
    out.add_argument("--no-isrc", dest="isrc", action="store_false",
                     help="skip the per-track ISRC lookup (faster)")
    out.add_argument("--seed", type=int, help="random seed, to reproduce a run")
    out.add_argument("--list-genres", metavar="TEXT", help="list genres whose name contains TEXT and exit")
    out.add_argument("--neighbours", metavar="GENRE",
                     help="show a genre's 5D profile and its closest genres (5D vs on-screen), then exit")
    out.add_argument("--quiet", action="store_true")
    return p


def clean_text(s):
    """Drop control characters (some Deezer titles carry stray C1 bytes)."""
    return "".join(c for c in s or "" if c.isprintable())


def slugify(s):
    return re.sub(r"[^0-9A-Za-z]+", "-", s).strip("-").lower() or "playlist"


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    o = build_parser().parse_args(argv)
    log = (lambda *a: None) if o.quiet else print

    en = EveryNoise(verbose=not o.quiet)
    if o.list_genres is not None:
        for g in en.search_genres(o.list_genres):
            print(g.name)
        return 0
    if o.neighbours is not None:
        return show_neighbours(en, o.neighbours)
    steer = o.steer
    o.steer = steer["vector"] if steer else None

    seed = o.seed if o.seed is not None else random.randrange(1_000_000)
    rng = random.Random(seed)
    if o.start == "random":
        start = rng.choice(list(en.genres().values()))
    else:
        start = en.find_genre(o.start)
        if start is None:
            close = [g.name for g in en.search_genres(o.start)][:15]
            print(f"Unknown genre '{o.start}'." + (f" Did you mean: {', '.join(close)}" if close else ""))
            return 2

    dz = Deezer(verbose=not o.quiet)
    ai = AIFilter(dz, o.ai_filter, o.cutoff_year)
    log(f"Start: {start.name}  (seed {seed})")
    gc = GenreCheck(dz) if o.genre_check else None
    report = Wanderer(en, dz, ai, o, rng, log, genre_check=gc).run(start)

    picks = report.picks
    if o.shuffle:
        rng.shuffle(picks)
    name = o.name or f"{start.name} {datetime.date.today().isoformat()}"
    out_dir = Path(o.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / slugify(name)

    with open(base.with_suffix(".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Title", "Artist", "Album", "ISRC", "Deezer URL", "Genre", "Role"])
        for p in picks:
            w.writerow([clean_text(x) for x in (p.title, p.artist, p.album, p.isrc, p.link, p.genre, p.role)])

    params = {k: v for k, v in vars(o).items() if k not in ("list_genres", "neighbours", "quiet")}
    params["seed"] = seed
    params["steer"] = steer["spec"] if steer else None
    base.with_suffix(".json").write_text(json.dumps({
        "name": name,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "params": params,
        "genres": report.genres,
        "tracks": [asdict(p) for p in picks],
        "rejected": [{"artist": a, "genre": g, "reason": r} for a, g, r in report.rejected],
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n{len(picks)} tracks from {len(report.genres)} genres "
          f"({len(report.rejected)} artists rejected) -> {base.with_suffix('.csv')}")
    return 0
