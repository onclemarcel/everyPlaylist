"""Offline everynoise: read an HTTrack mirror and build a compact SQLite index.

The mirror holds ~20 GB of HTML (6,291 genre maps + 6,291 similarity pages); the index keeps
what the generator needs in a few tens of MB:

  genres         name, map position, colour, 5D features
  artists        one row per act (Spotify artist id when known, else normalised name)
  artist_genres  which genres list which artists, with the artist's rank in the genre
  genre_nearby   each genre page's 'nearby' and 'mirror' genres
  genre_links    similarity pairs from the everynoise1d pages: every pair with a nonzero
                 `overlap` (shared artists/listeners) plus the K acoustically nearest genres

Usage (from the repo root):
  python -m everyplaylist.offline build [HTTRACK_PROJECT_DIR] [--k 200]
  python -m everyplaylist.offline stats
  python -m everyplaylist.offline artist NAME
  python -m everyplaylist.offline similar GENRE [--by overlap|acoustic] [--n 20]
"""
import argparse
import gzip
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

from .deezer import norm
from .everynoise import EveryNoise, parse_genre_page, parse_similarity
from .net import CACHE_DIR, ROOT, DiskCache

DEFAULT_MIRROR = ROOT.parent / "EveryNoise" / "EveryNoise"
DB_PATH = CACHE_DIR / "everynoise.db"

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE genres (id INTEGER PRIMARY KEY, name TEXT UNIQUE, slug TEXT, top INT, left INT,
                     color TEXT, size INT, electric REAL, bouncy REAL, energy REAL, melodic REAL,
                     instrumental REAL, n_artists INT);
CREATE TABLE artists (id INTEGER PRIMARY KEY, key TEXT UNIQUE, name TEXT, norm TEXT,
                      spotify_id TEXT, example_track TEXT);
CREATE TABLE artist_genres (artist_id INT, genre_id INT, rank INT, top INT, left INT,
                            PRIMARY KEY (artist_id, genre_id));
CREATE TABLE genre_nearby (genre_id INT, other_id INT, kind TEXT, position INT);
CREATE TABLE genre_links (src INT, dst INT, overlap REAL, acoustic REAL, rank INT,
                          PRIMARY KEY (src, dst));
"""
INDEXES = """
CREATE INDEX artists_norm ON artists(norm);
CREATE INDEX ag_genre ON artist_genres(genre_id, rank);
CREATE INDEX links_dst ON genre_links(dst);
CREATE INDEX nearby_genre ON genre_nearby(genre_id);
"""


class PageSource:
    """everynoise pages by file name, from an HTTrack project and/or the generator's cache.

    Order: HTTrack cache zip (original HTML, Spotify artist ids intact), then the mirror
    folder (HTTrack rewrites some links there), then cache/everynoise.
    """

    def __init__(self, project=None, log=print):
        self.zip, self.members, self.folder = None, {}, None
        self.cache = DiskCache("everynoise")
        if project:
            project = Path(project)
            zpath = project / "hts-cache" / "new.zip"
            if zpath.exists():
                try:
                    self.zip = zipfile.ZipFile(zpath)
                    for info in self.zip.infolist():
                        slug = info.filename.rsplit("/", 1)[-1].split("?", 1)[0]
                        if slug.endswith(".html") and info.file_size > 0:
                            self.members[slug] = info
                    log(f"HTTrack zip: {len(self.members)} html pages in {zpath}")
                except (zipfile.BadZipFile, OSError) as e:
                    log(f"HTTrack zip not readable yet ({e.__class__.__name__}: {e}); "
                        f"is HTTrack still running?")
                    self.zip = None
            folder = project / "everynoise.com"
            if folder.is_dir():
                self.folder = folder

    def get(self, slug):
        info = self.members.get(slug)
        if info is not None:
            data = self.zip.read(info)
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            if data:
                return data.decode("utf-8", errors="replace")
        if self.folder is not None:
            p = self.folder / slug
            if p.is_file() and p.stat().st_size > 0:
                return p.read_text(encoding="utf-8", errors="replace")
        return self.cache.get(slug)


def build(project=DEFAULT_MIRROR, db_path=DB_PATH, k=200, log=print):
    src = PageSource(project, log)
    en = EveryNoise(verbose=False, local=src)
    try:
        genres = list(en.genres().values())
    except Exception as e:   # no home page offline, cached or reachable
        raise SystemExit(f"cannot read engenremap.html: {e}")
    gid = {g.name.lower(): i for i, g in enumerate(genres, 1)}

    tmp = Path(db_path).with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    t0 = time.time()

    # genre pages -> artists, memberships, nearby/mirror
    artist_ids, artists, members, nearby, n_art = {}, [], [], [], {}
    missing_maps = 0
    for i, g in enumerate(genres, 1):
        text = src.get(g.slug)
        if text is None:
            missing_maps += 1
            continue
        page = parse_genre_page(text, g.name)
        n_art[g.name.lower()] = len(page.artists)
        for a in page.artists:
            key = a.spotify_id or "n:" + norm(a.name)
            aid = artist_ids.get(key)
            if aid is None:
                aid = artist_ids[key] = len(artist_ids) + 1
                artists.append((aid, key, a.name, norm(a.name), a.spotify_id, a.example_track))
            members.append((aid, gid[g.name.lower()], a.rank, a.top, a.left))
        for kind, lst in (("nearby", page.nearby), ("mirror", page.mirror)):
            for pos, o in enumerate(lst, 1):
                if o.name.lower() in gid:
                    nearby.append((gid[g.name.lower()], gid[o.name.lower()], kind, pos))
        if i % 500 == 0:
            log(f"  genre maps {i}/{len(genres)}  ({time.time() - t0:.0f} s)")

    con.executemany("INSERT INTO genres VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (gid[g.name.lower()], g.name, g.slug, g.top, g.left, g.color, g.size,
         *en.features(g), n_art.get(g.name.lower())) for g in genres])
    con.executemany("INSERT INTO artists VALUES (?,?,?,?,?,?)", artists)
    con.executemany("INSERT OR IGNORE INTO artist_genres VALUES (?,?,?,?,?)", members)
    con.executemany("INSERT INTO genre_nearby VALUES (?,?,?,?)", nearby)

    # similarity pages -> genre_links
    missing_sims = unknown = n_links = 0
    for i, g in enumerate(genres, 1):
        text = src.get("everynoise1d-" + g.slug[len("engenremap-"):])
        if text is None:
            missing_sims += 1
            continue
        _root, rows = parse_similarity(text)
        nearest = {r[0] for r in sorted(rows, key=lambda r: r[2])[:k]}
        links = []
        for name, ov, ac, rank in rows:
            if ov > 0 or name in nearest:
                dst = gid.get(name.lower())
                if dst is None:
                    unknown += 1
                    continue
                links.append((gid[g.name.lower()], dst, ov, ac, rank))
        con.executemany("INSERT OR IGNORE INTO genre_links VALUES (?,?,?,?,?)", links)
        n_links += len(links)
        if i % 500 == 0:
            log(f"  similarity pages {i}/{len(genres)}  ({time.time() - t0:.0f} s)")

    con.executescript(INDEXES)
    meta = {
        "built": time.strftime("%Y-%m-%d %H:%M:%S"), "project": str(project), "k_acoustic": k,
        "genres": len(genres), "genre_maps_missing": missing_maps,
        "similarity_pages_missing": missing_sims, "artists": len(artists),
        "memberships": len(members), "links": n_links, "unknown_link_names": unknown,
    }
    con.executemany("INSERT INTO meta VALUES (?,?)", [(k_, str(v)) for k_, v in meta.items()])
    con.commit()
    con.close()
    Path(db_path).unlink(missing_ok=True)
    tmp.rename(db_path)
    log(f"built {db_path} in {time.time() - t0:.0f} s")
    for k_, v in meta.items():
        log(f"  {k_}: {v}")
    return meta


class OfflineDB:
    """Read-only queries on the built index."""

    def __init__(self, path=DB_PATH):
        if not Path(path).exists():
            raise FileNotFoundError(f"{path} not found: run `python -m everyplaylist.offline build`")
        self.con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)

    def meta(self):
        return dict(self.con.execute("SELECT key, value FROM meta"))

    def genre_id(self, name):
        row = self.con.execute("SELECT id FROM genres WHERE lower(name) = lower(?)", (name,)).fetchone()
        return row[0] if row else None

    def artist_genres(self, name):
        """[(artist name, spotify id, genre, rank in genre, artists in genre)] for a name."""
        return self.con.execute("""
            SELECT a.name, a.spotify_id, g.name, ag.rank, g.n_artists
            FROM artists a JOIN artist_genres ag ON ag.artist_id = a.id JOIN genres g ON g.id = ag.genre_id
            WHERE a.norm = ? ORDER BY a.id, ag.rank""", (norm(name),)).fetchall()

    def similar(self, genre, by="overlap", n=20):
        """[(genre, overlap, acoustic distance)] most similar to a genre."""
        gid = self.genre_id(genre)
        if gid is None:
            return []
        order = "l.overlap DESC, l.acoustic" if by == "overlap" else "l.acoustic"
        where = "AND l.overlap > 0" if by == "overlap" else ""
        return self.con.execute(f"""
            SELECT g.name, l.overlap, l.acoustic FROM genre_links l JOIN genres g ON g.id = l.dst
            WHERE l.src = ? {where} ORDER BY {order} LIMIT ?""", (gid, n)).fetchall()


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="everyplaylist.offline", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the SQLite index from an HTTrack project")
    b.add_argument("project", nargs="?", default=str(DEFAULT_MIRROR))
    b.add_argument("--k", type=int, default=200, help="acoustically nearest genres kept per genre")
    b.add_argument("--db", default=str(DB_PATH))
    sub.add_parser("stats", help="show what the index contains")
    a = sub.add_parser("artist", help="everynoise genres listing an artist")
    a.add_argument("name")
    s = sub.add_parser("similar", help="genres most similar to a genre")
    s.add_argument("genre")
    s.add_argument("--by", choices=["overlap", "acoustic"], default="overlap")
    s.add_argument("--n", type=int, default=20)
    o = p.parse_args(argv)

    if o.cmd == "build":
        build(o.project, o.db, o.k)
        return 0
    db = OfflineDB()
    if o.cmd == "stats":
        for k_, v in db.meta().items():
            print(f"{k_:28} {v}")
    elif o.cmd == "artist":
        rows = db.artist_genres(o.name)
        if not rows:
            print(f"'{o.name}' is on no everynoise genre page")
        for name, sid, genre, rank, n in rows:
            print(f"{name:30} {sid or '-':24} {genre:32} #{rank}/{n}")
    elif o.cmd == "similar":
        for name, ov, ac in db.similar(o.genre, o.by, o.n):
            print(f"{name:36} overlap {ov:6.3f}   acoustic {ac:6.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
