"""Scraper for the (frozen, late-2023) everynoise.com genre map.

Home page: one div per genre, absolute position on the map.
  vertical:   up = more mechanical/electric, down = more organic
  horizontal: left = denser/atmospheric,     right = spikier/bouncier
  font-size:  popularity
  colour:     three more acoustic dimensions (inferred): R ~ energy, G ~ melodic vs noise,
              B ~ instrumental vs vocal
The page is 22,648 x 1,500 px, so on-screen proximity is a poor similarity measure; the
5D space (z-scored position + colour) matches each genre's own `nearby` list far better.
Genre page: `item` divs = artists (ordered by popularity), `nearbyitem` = similar
genres, `mirroritem` = opposite genres.
"""
import html
import re
from dataclasses import dataclass, field

from .net import DiskCache, Throttle, http_get

BASE = "https://everynoise.com/"

_DIV_RE = re.compile(
    r'<div id=(item|nearbyitem|mirroritem)(\d+) ([^>]*)>(.*?)(?=<div id=|</div>)', re.S)
_STYLE_RE = re.compile(r'color: (#[0-9a-fA-F]{6}); top: (-?\d+)px; left: (-?\d+)px; font-size: (\d+)%')
_TITLE_RE = re.compile(r'title="([^"]*)"')
_HREF_RE = re.compile(r'href="([^"]*)"')
_EXAMPLE_RE = re.compile(r'^e\.g\. (.*) "(.*)"$', re.S)


@dataclass
class Genre:
    name: str
    slug: str          # page file name, e.g. "engenremap-dreampop.html"
    top: int = 0
    left: int = 0
    color: str = ""
    size: int = 100


@dataclass
class Artist:
    name: str
    rank: int          # 1 = most popular in the genre
    example_track: str
    spotify_id: str
    top: int
    left: int
    genre: str


@dataclass
class GenrePage:
    genre: str
    artists: list = field(default_factory=list)
    nearby: list = field(default_factory=list)   # Genre (positions local to the page)
    mirror: list = field(default_factory=list)


AXES = ["electric", "bouncy", "energy", "melodic", "instrumental"]
# steer word -> (axis index, sign). Colour meanings are inferred, not documented by the site.
STEER_WORDS = {
    "electric": (0, 1), "organic": (0, -1),
    "bouncy": (1, 1), "atmospheric": (1, -1),
    "energetic": (2, 1), "calm": (2, -1),
    "melodic": (3, 1), "noisy": (3, -1),
    "instrumental": (4, 1), "vocal": (4, -1),
}


def _rgb(color):
    c = (color or "#808080").lstrip("#")
    return [int(c[i:i + 2], 16) for i in (0, 2, 4)]


def _parse_divs(text):
    for m in _DIV_RE.finditer(text):
        kind, num, attrs, body = m.groups()
        style = _STYLE_RE.search(attrs)
        title = _TITLE_RE.search(attrs)
        href = _HREF_RE.search(body)
        label = html.unescape(body.split("<a", 1)[0]).strip()
        yield {
            "kind": kind,
            "num": int(num),
            "label": label,
            "color": style.group(1) if style else "",
            "top": int(style.group(2)) if style else 0,
            "left": int(style.group(3)) if style else 0,
            "size": int(style.group(4)) if style else 100,
            "title": html.unescape(title.group(1)) if title else "",
            "href": html.unescape(href.group(1)) if href else "",
        }


def parse_index(text):
    """Home page (engenremap.html) -> list of Genre."""
    return [Genre(d["label"], d["href"].split("#")[0], d["top"], d["left"], d["color"], d["size"])
            for d in _parse_divs(text)
            if d["kind"] == "item" and d["href"].startswith("engenremap-")]


def parse_genre_page(text, genre_name):
    """Genre page (engenremap-<slug>.html) -> GenrePage with artists, nearby and mirror genres."""
    page = GenrePage(genre_name)
    for d in _parse_divs(text):
        if d["kind"] == "item":
            m = _EXAMPLE_RE.match(d["title"])
            sid = d["href"].split("id=", 1)[1] if "id=" in d["href"] else ""
            page.artists.append(Artist(
                name=d["label"], rank=d["num"],
                example_track=m.group(2) if m else "",
                spotify_id=sid, top=d["top"], left=d["left"], genre=genre_name))
        else:
            if not d["href"].startswith("engenremap-") or d["label"].lower() == genre_name.lower():
                continue
            g = Genre(d["label"], d["href"].split("#")[0], d["top"], d["left"], d["color"], d["size"])
            (page.nearby if d["kind"] == "nearbyitem" else page.mirror).append(g)
    page.artists.sort(key=lambda a: a.rank)
    return page


_SIM_RE = re.compile(
    r'title="overlap: ([\d.]+), acoustic distance: ([\d.]+)">(\d+)</td>.*?'
    r'href="everynoise1d-([^"]+)\.html" title="Re-sort[^>]*>([^<]*)</a>', re.S)


def parse_similarity(text):
    """Similarity page (everynoise1d-<slug>.html): every genre ranked against the root genre.

    Returns (root_name, [(name, overlap, acoustic_distance, rank), ...]). `overlap` is shared
    artists/listeners (0-1, sparse: ~20 genres per root), `acoustic_distance` is the site's own
    distance over all its audio attributes. The root row has overlap 100 and distance 0.
    """
    rows, root = [], None
    for ov, ac, rank, _slug, name in _SIM_RE.findall(text):
        name = html.unescape(name)
        if rank == "1" and float(ac) == 0.0:
            root = name
            continue
        rows.append((name, float(ov), float(ac), int(rank)))
    return root, rows


class EveryNoise:
    def __init__(self, min_delay=3.0, verbose=True, local=None):
        self.cache = DiskCache("everynoise")      # site is frozen: cache forever
        self.throttle = Throttle(min_delay)
        self.verbose = verbose
        self.local = local                        # offline source with .get(slug) -> text | None
        self._index = None
        self._feat = None

    def _page(self, slug):
        text = self.local.get(slug) if self.local else None
        if text is None:
            text = self.cache.get(slug)
        if text is None:
            if self.verbose:
                print(f"  [everynoise] fetching {slug}")
            text = http_get(BASE + slug, self.throttle)
            self.cache.put(slug, text)
        return text

    def genres(self):
        """All genres from the home page, keyed by lower-case name."""
        if self._index is None:
            self._index = {g.name.lower(): g for g in parse_index(self._page("engenremap.html"))}
        return self._index

    # --- 5D acoustic space: z-scored map position + colour channels -------------

    def _build_features(self):
        gs = list(self.genres().values())
        raw = {g.name.lower(): [g.top, g.left, *_rgb(g.color)] for g in gs}
        cols = list(zip(*raw.values()))
        mean = [sum(c) / len(c) for c in cols]
        sd = [(sum((x - m) ** 2 for x in c) / len(c)) ** 0.5 or 1.0 for c, m in zip(cols, mean)]
        # top grows downwards (towards organic): flip it so +electric is up, like the map reads
        self._feat = {k: [(-(v[0] - mean[0]) / sd[0])] + [(x - m) / s for x, m, s in zip(v[1:], mean[1:], sd[1:])]
                      for k, v in raw.items()}

    def features(self, genre):
        """[electric, bouncy, energy, melodic, instrumental] as z-scores (0 = average genre)."""
        if self._feat is None:
            self._build_features()
        return self._feat[genre.name.lower()]

    def neighbours(self, genre, k=20, space="5d"):
        """Closest genres in the 5D space, or on the raw 2D page ('map', what the eye sees)."""
        if space == "map":
            key = lambda g: (g.top - genre.top) ** 2 + (g.left - genre.left) ** 2
        else:
            f = self.features(genre)
            key = lambda g: sum((a - b) ** 2 for a, b in zip(self.features(g), f))
        return sorted((g for g in self.genres().values() if g.name != genre.name), key=key)[:k]

    def find_genre(self, name):
        idx = self.genres()
        return idx.get(name.strip().lower())

    def search_genres(self, pattern):
        p = pattern.lower()
        return sorted((g for k, g in self.genres().items() if p in k), key=lambda g: -g.size)

    def genre_page(self, genre):
        return parse_genre_page(self._page(genre.slug), genre.name)
