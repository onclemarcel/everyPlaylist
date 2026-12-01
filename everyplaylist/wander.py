"""Walks the everynoise genre map and collects Deezer tracks along the way."""
import math
from dataclasses import dataclass, field

from .deezer import clean_title, norm
from .everynoise import AXES, STEER_WORDS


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
    def __init__(self, en, dz, ai, opts, rng, log=print):
        self.en, self.dz, self.ai, self.o, self.rng, self.log = en, dz, ai, opts, rng, log
        self.used_artists = set()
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

    def _tracks(self, artist, n):
        out, seen_titles = [], set()
        top = [t for t in self.dz.top_tracks(artist["id"], 15) if t["artist"]["id"] == artist["id"]]
        if self.o.track_pick == "random":
            top = top[:10]
            self.rng.shuffle(top)
        for t in top:
            key = (artist["id"], norm(clean_title(t["title"])))
            if t["id"] in self.used_tracks or key in seen_titles or key in self.used_tracks:
                continue
            seen_titles.add(key)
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

    def _accept(self, artist, genre, trusted):
        if artist is None or artist["id"] in self.used_artists:
            return False
        ok, reasons = self.ai.assess(artist, trusted=trusted)
        if not ok:
            self.report.rejected.append((artist["name"], genre, "; ".join(reasons)))
            self.log(f"    x {artist['name']}: AI filter ({'; '.join(reasons)})")
            return False
        self.used_artists.add(artist["id"])
        return True

    def _seed_pool(self, page):
        lo, hi = self.o.depth
        n = len(page.artists)
        a, b = int(lo * n), max(int(hi * n), int(lo * n) + 1)
        pool = page.artists[a:b]
        self.rng.shuffle(pool)
        return pool

    def _similar(self, seed_dz, seed_en, page):
        want, got = self.o.similar, 0
        if want <= 0:
            return
        if self.o.similar_source == "everynoise":
            others = sorted((a for a in page.artists if a is not seed_en),
                            key=lambda a: (a.top - seed_en.top) ** 2 + (a.left - seed_en.left) ** 2)[:8]
            self.rng.shuffle(others)
            for a in others:
                if got >= want or self._full():
                    return
                dz, how = self.dz.resolve_artist(a.name, a.example_track)
                if dz and self._accept(dz, page.genre, trusted=(how == "track")):
                    titles = self._add(dz, page.genre, "similar", f"map neighbour of {seed_dz['name']}",
                                       self.o.similar_tracks)
                    if titles:
                        got += 1
                        self.log(f"    ~ {dz['name']} -> {', '.join(titles)}")
        else:
            rel = self.dz.related(seed_dz["id"], 20)[:10]
            self.rng.shuffle(rel)
            for r in rel:
                if got >= want or self._full():
                    return
                if self._accept(r, page.genre, trusted=False):
                    titles = self._add(r, page.genre, "similar", f"Deezer related to {seed_dz['name']}",
                                       self.o.similar_tracks)
                    if titles:
                        got += 1
                        self.log(f"    ~ {r['name']} -> {', '.join(titles)}")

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
                dz, how = self.dz.resolve_artist(a.name, a.example_track)
                if dz is None:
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
