"""Heuristic filter against AI-generated artists.

The public Deezer API exposes no AI flag (Deezer only tags AI albums inside its apps),
so this scores catalogue patterns typical of AI content farms. Every decision keeps
its reasons so they can be reviewed in the run report.

Trust levels:
  - everynoise artist matched through its sample track: existed on Spotify before the
    map froze (late 2023) -> trusted, only the blocklist applies.
  - everything else (name-only match, Deezer "related" artists): scored.
"""
import datetime
from pathlib import Path

from .deezer import norm

ROOT = Path(__file__).resolve().parent.parent
BLOCKLIST = ROOT / "ai_blocklist.txt"


def load_list(path):
    names, ids = set(), set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            if line.isdigit():
                ids.add(int(line))
            else:
                names.add(norm(line))
    return names, ids


class AIFilter:
    def __init__(self, deezer, level="normal", cutoff_year=2023):
        self.dz = deezer
        self.level = level                    # off | normal | strict
        self.cutoff = cutoff_year
        self.block_names, self.block_ids = load_list(BLOCKLIST)

    def assess(self, artist, trusted=False):
        """Return (ok, reasons) for a Deezer artist dict."""
        if self.level == "off":
            return True, []
        if artist["id"] in self.block_ids or norm(artist["name"]) in self.block_names:
            return False, ["blocklisted"]
        if trusted:
            return True, ["everynoise sample-track match"]

        albums = self.dz.albums(artist["id"])
        years = sorted(int(a["release_date"][:4]) for a in albums
                       if a.get("release_date", "")[:4].isdigit() and a["release_date"][:4] != "0000")
        fans = artist.get("nb_fan", 0)
        n_rel = artist.get("nb_album", len(albums))
        reasons, score = [], 0

        if not years:
            return (self.level != "strict"), ["no dated releases"]
        first = years[0]
        span = max(1.0, datetime.date.today().year - first + 0.5)
        per_year = n_rel / span
        singles = sum(1 for a in albums if a.get("record_type") == "single")

        if first >= self.cutoff:
            score += 2
            reasons.append(f"first release {first} (>= {self.cutoff})")
        if per_year > 12:
            score += 3 if per_year > 40 else 2
            reasons.append(f"{per_year:.0f} releases/year")
        if n_rel >= 20 and fans < 200:
            score += 3 if fans < 50 else 2
            reasons.append(f"{n_rel} releases but {fans} fans")
        if albums and singles / len(albums) > 0.9 and first >= self.cutoff - 1:
            score += 1
            reasons.append("almost only singles, recent")
        if fans < 20:
            score += 1
            reasons.append(f"only {fans} fans")

        limit = 2 if self.level == "strict" else 3
        ok = score < limit
        if self.level == "strict" and first >= self.cutoff:
            ok = False
        return ok, reasons or [f"since {first}, {n_rel} releases, {fans} fans"]
