"""Namesake guard: does a name-matched Deezer artist fit the everynoise genre?

Deezer only has ~26 broad album genres, but that is enough to spot gross mismatches,
e.g. an everynoise 'memphis blues' name resolving to a Deezer artist whose albums are
all Rap/Hip Hop. Each everynoise genre gets a Deezer genre profile learned from a few
of its artists that were matched through their sample track (reliable identities).
"""
from collections import Counter


class GenreCheck:
    def __init__(self, deezer, min_overlap=0.3, sample=4, min_share=0.15):
        self.dz = deezer
        self.min_overlap = min_overlap    # share of the artist's albums that must fit
        self.sample = sample              # track-matched artists used to learn a profile
        self.min_share = min_share        # profile genres below this share are ignored
        self._profiles = {}
        self._names = None
        self.last_reason = ""

    def album_genres(self, artist_id):
        return Counter(a["genre_id"] for a in self.dz.albums(artist_id)
                       if a.get("genre_id", -1) > 0)

    def name(self, gid):
        if self._names is None:
            self._names = self.dz.genres()
        return self._names.get(gid, str(gid))

    def profile(self, page):
        """{deezer genre id: average share} over a few track-matched artists of the page."""
        if page.genre not in self._profiles:
            total, n = Counter(), 0
            for a in page.artists[:25]:            # most popular first: likeliest to match
                if n >= self.sample:
                    break
                if not a.example_track:
                    continue
                art, how = self.dz.resolve_artist(a.name, a.example_track)
                if how != "track":
                    continue
                g = self.album_genres(art["id"])
                if not g:
                    continue
                s = sum(g.values())
                for k, v in g.items():
                    total[k] += v / s
                n += 1
            self._profiles[page.genre] = {k: v / n for k, v in total.items()} if n >= 2 else {}
        return self._profiles[page.genre]

    def expected(self, page):
        return {k for k, v in self.profile(page).items() if v >= self.min_share}

    def check(self, page, artist):
        """True if the artist plausibly belongs to the genre; reason kept in last_reason."""
        exp = self.expected(page)
        if not exp:
            self.last_reason = "no genre profile"
            return True
        g = self.album_genres(artist["id"])
        if not g:
            self.last_reason = "no album genres"
            return True
        share = sum(v for k, v in g.items() if k in exp) / sum(g.values())
        self.last_reason = (f"{share:.0%} of albums in {'/'.join(self.name(k) for k in sorted(exp))}, "
                            f"mostly {self.name(g.most_common(1)[0][0])}")
        return share >= self.min_overlap
