"""How well do distances on the everynoise map predict each genre's own 'nearby' list?

For a sample of genres, ranks all 6,291 genres by several distance measures and checks how
many of the genre's `nearby` genres fall in the 20 closest (recall@20), plus the median rank
of those nearby genres. Genre pages are fetched politely and cached (see everyplaylist/net.py).

Usage (from the repo root):
    python tools/map_vs_nearby.py [SEED] [SAMPLE_SIZE]      # defaults: 1 40
"""
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from everyplaylist.everynoise import EveryNoise  # noqa: E402

EXAMPLES = ["memphis blues", "pune indie", "shoegaze", "laboratorio",
            "papuan traditional", "broadway", "avant-garde jazz"]

# Axis indices in EveryNoise.features(): electric, bouncy, energy, melodic, instrumental.
# None = raw on-screen pixel distance.
MEASURES = {
    "vertical only": [0],
    "horizontal only": [1],
    "2D map (pixels)": None,
    "2D map (normalised)": [0, 1],
    "colour only (RGB)": [2, 3, 4],
    "5D (map + colour)": [0, 1, 2, 3, 4],
}


def main(seed=1, size=40):
    en = EveryNoise(verbose=False)
    idx = en.genres()
    gs = list(idx.values())

    def dist(a, b, dims):
        if dims is None:
            return (a.top - b.top) ** 2 + (a.left - b.left) ** 2
        fa, fb = en.features(a), en.features(b)
        return sum((fa[i] - fb[i]) ** 2 for i in dims)

    def ranking(g, dims):
        return sorted((x for x in gs if x is not g), key=lambda x: dist(g, x, dims))

    rng = random.Random(seed)
    extra = [idx[n] for n in EXAMPLES if n in idx]
    sample = extra + [g for g in rng.sample(gs, size) if g not in extra]

    res = {k: ([], []) for k in MEASURES}
    for g in sample:
        near = {n.name.lower() for n in en.genre_page(g).nearby} & set(idx)
        if not near:
            continue
        for k, dims in MEASURES.items():
            order = ranking(g, dims)
            rank = {x.name.lower(): i + 1 for i, x in enumerate(order)}
            res[k][0].append(len(near & {x.name.lower() for x in order[:20]}) / len(near))
            res[k][1].append(st.median(rank[n] for n in near))

    n = len(res["5D (map + colour)"][0])
    print(f"{n} genres sampled out of {len(gs)}; random recall@20 = {20 / len(gs):.1%}")
    print(f"{'distance':22} {'recall@20':>10} {'median rank of nearby':>22}")
    for k, (rec, rk) in res.items():
        print(f"{k:22} {st.mean(rec):>10.1%} {st.median(rk):>22.0f}")

    print("\nExamples: rank of each other genre, on-screen / 5D")
    names = [x for x in EXAMPLES if x in idx and x != "shoegaze"]
    for a in names:
        ga = idx[a]
        o2, o5 = ranking(ga, None), ranking(ga, MEASURES["5D (map + colour)"])
        r2 = {x.name.lower(): i + 1 for i, x in enumerate(o2)}
        r5 = {x.name.lower(): i + 1 for i, x in enumerate(o5)}
        print(f"  {a:20} " + "  ".join(f"{b[:10]}:{r2[b]}/{r5[b]}" for b in names if b != a))
        print(f"  {'':20} 5D top 6: {', '.join(x.name for x in o5[:6])}")


if __name__ == "__main__":
    args = [int(x) for x in sys.argv[1:3]]
    main(*args)
