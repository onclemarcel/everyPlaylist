"""Walks the everynoise genre map and collects Deezer tracks along the way."""
import math
import re
from dataclasses import dataclass, field

from .deezer import clean_title, norm
from .everynoise import AXES, STEER_WORDS


# Catalogue filler that is not a song (mostly met in deep cuts).
NOT_A_SONG = re.compile(r"\b(studio chatter|chatter|interview|false start|commentary|skit|dialogue|"
                        r"count[- ]?in|spoken intro|track by track)\b", re.I)


def parse_steer(spec):
    """'instrumental:2,calm' -> unit vector in the 5D space, or None for no steering."""
    if not spec or spec == "none":
        return None
    v = [0.0] * len(AXES)
    for part in spec.split(","):
        word, _, weight = part.strip().lower().partition(":")
        if word not in STEER_WORDS:
            raise ValueError(f"unknown steer word '{word}' (use: {', '.join(STEER_WORDS)})")
        i, sign = STEER_WORDS[word]
        v[i] += sign * float(weight or 1)
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else None


def describe(feat):
    return " ".join(f"{a} {x:+.1f}" for a, x in zip(AXES, feat))


@dataclass
class Pick:
    title: str
    artist: str
    album: str
    deezer_id: int
    link: str
    genre: str
    role: str                 # seed | similar
    via: str = ""             # how the artist got in (match type, seed it is similar to)
    isrc: str = ""


@dataclass
class Report:
    genres: list = field(default_factory=list)
    picks: list = field(default_factory=list)
    rejected: list = field(default_factory=list)   # (artist, genre, reason)


class Wanderer:
    def __init__(self, en, dz, ai, opts, rng, log=print, genre_check=None):
        self.en, self.dz, self.ai, self.o, self.rng, self.log = en, dz, ai, opts, rng, log
        self.gc = genre_check
        self._consensus = {}
        self.used_artists = set()
        self.used_names = set()
        self.used_tracks = set()
        self.report = Report()

    # --- genre walk ------------------------------------------------------------

    def _random_genre(self, visited):
        pool = [g for k, g in self.en.genres().items() if k not in visited]
        return self.rng.choice(pool)

    def _pool(self, cur, page):
        """Candidate next genres for the chosen hop mode, closest first."""
        idx = self.en.genres()
        if self.o.hop == "5d":
            return self.en.neighbours(cur, 20)
        if self.o.hop == "map":                       # on-screen neighbours: acoustic coincidences
            return self.en.neighbours(cur, 8, space="map")
        pool = [idx.get(g.name.lower(), g) for g in page.nearby]
        if len(pool) < 6:                              # short nearby list: top up from 5D space
            pool += self.en.neighbours(cur, 12)
        return pool

    def _next_genre(self, cur, page, visited):
        if self.rng.random() < self.o.jump:
            if self.o.jump_to == "mirror" and page.mirror:
                idx = self.en.genres()
                cands = [idx.get(g.name.lower(), g) for g in page.mirror]
            else:
                g = self._random_genre(visited)
                self.log(f"  ~ jump to random genre: {g.name}")
                return g
        else:
            cands = self._pool(cur, page)
        seen, uniq = set(visited), []
        for g in cands:
            if g.name.lower() not in seen:
                seen.add(g.name.lower())
                uniq.append(g)
        if not uniq:
            return self._random_genre(visited)
        if self.o.steer:
            fc = self.en.features(cur)

            def score(g):
                d = [a - b for a, b in zip(self.en.features(g), fc)]
                progress = sum(x * u for x, u in zip(d, self.o.steer))
                return progress - self.o.cohesion * math.sqrt(sum(x * x for x in d))

            uniq.sort(key=score, reverse=True)
            return self.rng.choice(uniq[:3])
        return self.rng.choice(uniq[:8])


    # --- tracks ------------------------------------------------------------------

    def _year(self, artist_id, track):
        """Release year of a track: its album in the artist's album list, else the track itself."""
        albums = {a["id"]: a.get("release_date", "") for a in self.dz.albums(artist_id)}
        date = albums.get(track.get("album", {}).get("id")) or self.dz.track(track["id"]).get("release_date", "")
        return int(date[:4]) if date[:4].isdigit() and date[:4] != "0000" else None

    def _tracks(self, artist, n):
        """Pick n tracks: distinct songs ranked by popularity, sliced by --track-depth,
        filtered by --years, then taken in order or at random."""
        aid = artist["id"]
        top = [t for t in self.dz.top_tracks(aid)
               if t["artist"]["id"] == aid and not NOT_A_SONG.search(t["title"])]
        top.sort(key=lambda t: -t.get("rank", 0))
        songs, versions = [], {}
        for t in top:                                   # one entry per song: its most popular version
            key = (aid, norm(clean_title(t["title"])))
            if key not in versions:
                versions[key] = []
                songs.append(t)
            versions[key].append(t)
        lo, hi = self.o.track_depth
        a = int(lo * len(songs))
        b = max(int(hi * len(songs)), a + max(n, 5))
        pool = songs[a:b]
        if self.o.years:
            # Reissues and compilations carry their own dates: date a song by its earliest version.
            y0, y1 = self.o.years

            def song_year(t):
                ys = [y for v in versions[(aid, norm(clean_title(t["title"])))]
                      if (y := self._year(aid, v)) is not None]
                return min(ys) if ys else None

            pool = [t for t in pool if (y := song_year(t)) is not None and y0 <= y <= y1]
        if self.o.track_pick == "random":
            self.rng.shuffle(pool)
        out = []
        for t in pool:
            if t["id"] in self.used_tracks or (aid, norm(clean_title(t["title"]))) in self.used_tracks:
                continue
            out.append(t)
            if len(out) >= n:
                break
        return out

    def _add(self, artist, genre, role, via, n):
        added = []
        for t in self._tracks(artist, n):
            if self._full():
                break
            isrc = self.dz.track(t["id"]).get("isrc", "") if self.o.isrc else ""
            p = Pick(t["title"], artist["name"], t.get("album", {}).get("title", ""),
                     t["id"], t["link"], genre, role, via, isrc)
            self.report.picks.append(p)
            self.used_tracks.add(t["id"])
            self.used_tracks.add((artist["id"], norm(clean_title(t["title"]))))
            added.append(t["title"])
        return added

    def _full(self):
        return len(self.report.picks) >= self.o.length

    # --- artists -----------------------------------------------------------------

    def _resolve(self, a, page):
        """everynoise artist -> (Deezer artist, how). Name-only matches must pass the genre check."""
        check = (lambda art: self.gc.check(page, art)) if self.gc else None
        dz, how = self.dz.resolve_artist(a.name, a.example_track, check=check)
        if how == "namesake":
            reason = f"likely namesake ({self.gc.last_reason})"
            self.report.rejected.append((a.name, page.genre, reason))
            self.log(f"    - {a.name}: {reason}")
        return dz, how

    def _accept(self, artist, genre, trusted):
        if artist is None or artist["id"] in self.used_artists:
            return False
        if norm(artist["name"]) in self.used_names:     # duplicate Deezer profile of an act we have
            return False
        ok, reasons = self.ai.assess(artist, trusted=trusted)
        if not ok:
            self.report.rejected.append((artist["name"], genre, "; ".join(reasons)))
            self.log(f"    x {artist['name']}: AI filter ({'; '.join(reasons)})")
            return False
        self.used_artists.add(artist["id"])
        self.used_names.add(norm(artist["name"]))
        return True

    def _seed_pool(self, page):
        lo, hi = self.o.depth
        n = len(page.artists)
        a, b = int(lo * n), max(int(hi * n), int(lo * n) + 1)
        pool = page.artists[a:b]
        self.rng.shuffle(pool)
        return pool

    def _consensus_pool(self, page):
        """Artists of the genre and of its first nearby genres, by normalised name."""
        if page.genre not in self._consensus:
            pool = {norm(a.name): a for a in page.artists}
            idx = self.en.genres()
            for g in page.nearby[:self.o.consensus_genres]:
                for a in self.en.genre_page(idx.get(g.name.lower(), g)).artists:
                    pool.setdefault(norm(a.name), a)
            self._consensus[page.genre] = pool
        return self._consensus[page.genre]

    def _take_similar(self, dz, trusted, page, via):
        if not self._accept(dz, page.genre, trusted=trusted):
            return False
        titles = self._add(dz, page.genre, "similar", via, self.o.similar_tracks)
        if titles:
            self.log(f"    ~ {dz['name']} ({via}) -> {', '.join(titles)}")
        return bool(titles)

    def _similar_everynoise(self, seed_dz, seed_en, page, want):
        got = 0
        others = sorted((a for a in page.artists if a is not seed_en),
                        key=lambda a: (a.top - seed_en.top) ** 2 + (a.left - seed_en.left) ** 2)[:8]
        self.rng.shuffle(others)
        for a in others:
            if got >= want or self._full():
                break
            dz, how = self._resolve(a, page)
            if dz and dz["id"] not in self.used_artists and \
                    self._take_similar(dz, how == "track", page, f"map neighbour of {seed_dz['name']}"):
                got += 1
        return got

    def _similar_deezer(self, seed_dz, page, want):
        got = 0
        rel = self.dz.related(seed_dz["id"], 20)[:10]
        self.rng.shuffle(rel)
        for r in rel:
            if got >= want or self._full():
                break
            if r["id"] not in self.used_artists and \
                    self._take_similar(r, False, page, f"Deezer related to {seed_dz['name']}"):
                got += 1
        return got

    def _similar_consensus(self, seed_dz, page, want):
        """Deezer related artists (listener similarity) that everynoise also places in this
        genre or a nearby one (acoustic similarity)."""
        got = 0
        pool = self._consensus_pool(page)
        hits = [(r, pool[norm(r["name"])]) for r in self.dz.related(seed_dz["id"], 20)
                if norm(r["name"]) in pool and r["id"] not in self.used_artists]
        self.rng.shuffle(hits)
        for r, a in hits:
            if got >= want or self._full():
                break
            trusted = False
            if a.example_track:            # same act as on everynoise? then it predates the AI wave
                art, how = self.dz.resolve_artist(a.name, a.example_track)
                trusted = how == "track" and art["id"] == r["id"]
            if self._take_similar(r, trusted, page, f"consensus with {seed_dz['name']}, everynoise {a.genre}"):
                got += 1
        return got

    def _similar(self, seed_dz, seed_en, page):
        want = self.o.similar
        if want <= 0:
            return
        src = self.o.similar_source
        if src == "everynoise":
            self._similar_everynoise(seed_dz, seed_en, page, want)
        elif src == "deezer":
            self._similar_deezer(seed_dz, page, want)
        else:
            got = self._similar_consensus(seed_dz, page, want)
            if got < want:                 # no agreement: fall back to everynoise map neighbours
                self._similar_everynoise(seed_dz, seed_en, page, want - got)

    # --- main loop -------------------------------------------------------------

    def run(self, start):
        cur, visited = start, set()
        for hop in range(self.o.hops):
            if self._full():
                break
            visited.add(cur.name.lower())
            feat = self.en.features(cur)
            self.report.genres.append({"name": cur.name, "features": dict(zip(AXES, (round(x, 2) for x in feat)))})
            self.log(f"[{hop + 1}/{self.o.hops}] {cur.name}   ({describe(feat)})")
            page = self.en.genre_page(cur)
            seeds, tries = 0, 0
            for a in self._seed_pool(page):
                if seeds >= self.o.artists_per_genre or self._full() or tries >= self.o.artists_per_genre * 4:
                    break
                tries += 1
                dz, how = self._resolve(a, page)
                if dz is None:
                    if how == "not found":
                        self.report.rejected.append((a.name, cur.name, "not on Deezer"))
                        self.log(f"    - {a.name}: not on Deezer")
                    continue
                if not self._accept(dz, cur.name, trusted=(how == "track")):
                    continue
                titles = self._add(dz, cur.name, "seed", f"everynoise #{a.rank} ({how} match)",
                                   self.o.tracks_per_artist)
                if not titles:
                    continue
                seeds += 1
                self.log(f"  + {dz['name']} (#{a.rank}, {how} match) -> {', '.join(titles)}")
                self._similar(dz, a, page)
            cur = self._next_genre(cur, page, visited)
        return self.report
