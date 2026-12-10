"""Score `codemap search` on a fixed query set: is a right answer in the top K, and how high?

Run from a directory with a .codemap.toml whose map the queries were written for:

    python /path/to/codemap/bench/search_eval.py /path/to/codemap/bench/toodoo-queries.json

It uses codemap's own ranking code and the embedder from your user settings,
so the numbers describe what `codemap search` does, not a re-implementation.
Use it before and after changing the embedding text, the model, or the
keyword weights. Compare runs against the same map: summaries added to the
code in between move the numbers too.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from codemap.build import build
from codemap.cli import make_embedder
from codemap import vectors
from codemap.config import find_config, load_config
from codemap.render import load_catalog
from codemap.search import candidates, search, vector_search
from codemap.settings import load_embedder_settings

K = 5


def rank_of(titles: list[str], accept: list[str]) -> int | None:
    for i, title in enumerate(titles, start=1):
        if any(a in title for a in accept):
            return i
    return None


def score(ranks: list[int | None]) -> str:
    found = sum(1 for r in ranks if r)
    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    return f"{found}/{len(ranks)} in top {K}, MRR {mrr:.2f}"


def main() -> int:
    queries = json.loads(Path(sys.argv[1]).read_text())["queries"]
    config = load_config(find_config(Path.cwd()))
    build(config)
    types = load_catalog(config.output_path)["types"]
    cands = candidates(types)
    embedder = make_embedder(load_embedder_settings())
    loaded = vectors.matrix(config, [c.text for c in cands], embedder.id) if embedder else None
    if embedder and loaded.matrix is None:
        print(f"vector index incomplete ({loaded.missing} missing): run `codemap embed` first")
        return 1

    for field in ("query", "outsider"):
        kw, vec = [], []
        for q in queries:
            text, accept = q[field], q["accept"]
            kw.append(rank_of([h.title for h in search(types, text.split(), K)], accept))
            if embedder:
                hits = vector_search(cands, loaded.matrix, embedder.embed_query(text), K, loaded.floor)
                vec.append(rank_of([h.title for h in hits], accept))
                if "-v" in sys.argv and not vec[-1]:
                    print(f"  vector miss: {text!r} -> {[h.title.split('(')[0] for h in hits[:3]]}")
        print(f"{field:<9} keyword {score(kw)}")
        if embedder:
            print(f"{'':<9} vectors {score(vec)}   ({embedder.id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
