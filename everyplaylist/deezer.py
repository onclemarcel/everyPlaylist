"""Read-only client for the public Deezer API (no login needed)."""
import json
import re
import time
import unicodedata
import urllib.parse

from .net import DiskCache, Throttle, http_get

API = "https://api.deezer.com/"


def norm(s):
    """Loose name key: no accents, case or punctuation ('The Essence' != 'Essence')."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("&", "and")
    return re.sub(r"[^0-9a-zЀ-ӿ぀-ヿ一-鿿가-힯]+", "", s)


def clean_title(t):
    """'Paranoid - 2012 - Remaster' -> 'Paranoid'; drops (feat ...), [Live] etc."""
    t = re.split(r" - ", t or "", maxsplit=1)[0]
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", t)
    return t.strip()


class Deezer:
    def __init__(self, min_delay=0.15, ttl_days=14, verbose=True):
        self.cache = DiskCache("deezer", ttl=ttl_days * 86400)
        self.throttle = Throttle(min_delay)
        self.verbose = verbose

    def get(self, path, **params):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        cached = self.cache.get(url)
        if cached is not None:
            return json.loads(cached)
        for attempt in range(5):
            data = json.loads(http_get(url, self.throttle))
            err = data.get("error") if isinstance(data, dict) else None
            if not err:
                break
            if err.get("code") == 4:            # quota: 50 requests / 5 s
                time.sleep(5)
                continue
            if err.get("code") == 800:          # no data
                data = {}
                break
            raise RuntimeError(f"Deezer error on {url}: {err}")
        self.cache.put(url, json.dumps(data))
        return data

    # --- lookups -------------------------------------------------------------

    def resolve_artist(self, name, example_track="", check=None):
        """Find the Deezer artist for an everynoise name.

        First try to match the everynoise sample track (strong evidence that it is the
        same act, not a namesake). Fall back to exact-name candidates, most fans first,
        keeping the first one that passes `check(artist)` (e.g. a genre sanity check).
        Returns (artist_dict, "track" | "name") or (None, "not found" | "namesake").
        """
        key = norm(name)
        title = norm(clean_title(example_track))
        if title:
            # Plain query: Deezer's advanced 'artist:"..."' filter misses many artists.
            q = f"{name} {clean_title(example_track)}"
            for t in self.get("search", q=q, limit=15).get("data", []):
                got = norm(clean_title(t["title"]))
                if norm(t["artist"]["name"]) == key and (title in got or got in title):
                    return self.artist(t["artist"]["id"]), "track"
        cands = [a for a in self.get("search/artist", q=name, limit=10).get("data", [])
                 if norm(a["name"]) == key]
        if not cands:
            return None, "not found"
        for c in sorted(cands, key=lambda a: -a.get("nb_fan", 0)):
            art = self.artist(c["id"])
            if check is None or check(art):
                return art, "name"
        return None, "namesake"

    def artist(self, artist_id):
        return self.get(f"artist/{artist_id}")

    def genres(self):
        """Deezer's broad genres, {id: name} (names follow the caller's locale)."""
        return {g["id"]: g["name"] for g in self.get("genre").get("data", [])}

    def top_tracks(self, artist_id, limit=100):
        return self.get(f"artist/{artist_id}/top", limit=limit).get("data", [])

    def related(self, artist_id, limit=20):
        return self.get(f"artist/{artist_id}/related", limit=limit).get("data", [])

    def albums(self, artist_id, limit=100):
        return self.get(f"artist/{artist_id}/albums", limit=limit).get("data", [])

    def track(self, track_id):
        return self.get(f"track/{track_id}")
