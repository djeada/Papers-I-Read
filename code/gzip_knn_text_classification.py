#!/usr/bin/env python3
"""gzip + kNN text classification, and how its accuracy gets scored.

Reconstructs the core of "Low-Resource" Text Classification: A Parameter-Free
Classification Method with Compressors (Jiang et al., ACL Findings 2023,
arXiv:2212.09410) on a subsample of AG News, then re-scores the *same*
neighbour lists under different tie rules, next to a bag-of-words baseline.

    1. C(x) = len(gzip.compress(x))
    2. NCD(x, y) = (C(xy) - min(C(x), C(y))) / max(C(x), C(y)),  xy = x + " " + y
    3. label a test text by its k nearest training texts (default k=2, as in
       the paper)
    4. score it three ways when the k neighbours disagree (a "tie"):
         any      correct if ANY tied label is the true one (the authors'
                  calc_acc, default rand=False)
         nearest  the nearest neighbour wins (equivalent to k=1 for k=2)
         random   pick a tied label at random
    5. baseline: Jaccard distance on sets of words longer than 3 characters,
       the "BowDist" of Opitz (arXiv:2307.15002)

Standard library only. This is a small subsample, not the paper's benchmark, so
treat gaps smaller than about two standard errors as noise. The first run
downloads the AG News test split (7,600 rows) from a third-party GitHub mirror,
pinned to a commit and checked against a SHA-256; the data is not stored in
this repository. See notes/less_is_more_parameter_free_text_classification_with_gzip.md.

    python3 code/gzip_knn_text_classification.py
    python3 code/gzip_knn_text_classification.py --train-per-class 5 --test 500
    python3 -m doctest code/gzip_knn_text_classification.py
"""
import argparse
import collections
import csv
import gzip
import hashlib
import io
import math
import random
import sys
import urllib.request
from pathlib import Path

DATA_URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/"
    "03836ce08fce38daac53e9b4255ef16e0b9f6303/data/ag_news_csv/test.csv"
)
DATA_SHA256 = "521465c2428ed7f02f8d6db6ffdd4b5447c1c701962353eb2c40d548c3c85699"
CACHE = Path.home() / ".cache" / "papers-i-read" / "ag_news_test.csv"
CLASSES = {"1": "World", "2": "Sports", "3": "Business", "4": "Sci/Tech"}


# --- data ------------------------------------------------------------------


def fetch_ag_news():
    """Return the verified bytes of the AG News test CSV, downloading once."""
    if CACHE.exists():
        raw = CACHE.read_bytes()
        if hashlib.sha256(raw).hexdigest() == DATA_SHA256:
            return raw
        print("cached file failed its hash check; downloading again", file=sys.stderr)
    print(f"downloading AG News test split to {CACHE}", file=sys.stderr)
    with urllib.request.urlopen(DATA_URL, timeout=60) as response:
        raw = response.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != DATA_SHA256:
        raise SystemExit(f"sha256 {digest} != expected {DATA_SHA256}; not using it")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_bytes(raw)  # only after the hash matched
    return raw


def load_rows(path=None):
    """[(class name, "title description")] from the AG News CSV format."""
    raw = Path(path).read_bytes() if path else fetch_ag_news()
    reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""))
    return [(CLASSES[c], f"{title} {desc}") for c, title, desc in reader]


def split(rows, per_class, n_test, rng):
    """Disjoint train (`per_class` per class) and test (`n_test` random) sets."""
    by_class = collections.defaultdict(list)
    for label, text in rows:
        by_class[label].append(text)
    train, rest = [], []
    for label, texts in sorted(by_class.items()):
        rng.shuffle(texts)
        train += [(label, t) for t in texts[:per_class]]
        rest += [(label, t) for t in texts[per_class:]]
    rng.shuffle(rest)
    return train, rest[:n_test]


# --- distances -------------------------------------------------------------


def clen(text):
    return len(gzip.compress(text.encode("utf-8")))


def ncd(cx, cy, cxy):
    return (cxy - min(cx, cy)) / max(cx, cy)


def gzip_neighbours(text, train, train_clen):
    """Training items as (distance, label, text), nearest first."""
    cx = clen(text)
    found = [
        (ncd(cx, cy, clen(text + " " + other)), label, other)
        for (label, other), cy in zip(train, train_clen)
    ]
    found.sort(key=lambda item: item[0])  # stable: ties keep training order
    return found


def words(text):
    for ch in ".,?!":
        text = text.replace(ch, " ")
    return {w for w in text.lower().split() if len(w) > 3}


def bow_neighbours(text, train, train_words):
    a = words(text)
    found = []
    for (label, other), b in zip(train, train_words):
        union = len(a | b)
        found.append((1 - len(a & b) / union if union else 1.0, label, other))
    found.sort(key=lambda item: item[0])
    return found


# --- voting and scoring ----------------------------------------------------


def winners(labels):
    """Labels tied for most votes, nearest first.

    >>> winners(["a", "b", "a"])
    ['a']
    >>> winners(["a", "b"])
    ['a', 'b']
    """
    counts = collections.Counter(labels)
    top = max(counts.values())
    return [label for label in dict.fromkeys(labels) if counts[label] == top]


def is_correct(neighbour_labels, truth, k, rule, rng=None):
    """Score one prediction from labels ordered nearest first.

    >>> is_correct(["a", "b"], "b", 2, "any")      # tie, truth among the tied
    True
    >>> is_correct(["a", "b"], "b", 2, "nearest")  # tie, nearest ("a") wins
    False
    >>> is_correct(["a", "b"], "c", 2, "any")      # truth not among them
    False
    >>> is_correct(["a", "a", "b"], "a", 3, "any")  # no tie: all rules agree
    True
    >>> is_correct(["a", "b", "c"], "a", 3, "nearest")  # 1-1-1 -> k=2 -> k=1
    True
    """
    tied = winners(neighbour_labels[:k])
    if len(tied) == 1:
        return tied[0] == truth
    if rule == "any":
        return truth in tied
    if rule == "random":
        return rng.choice(tied) == truth
    if rule == "nearest":
        while len(tied) > 1:  # shrink k until one label wins; k=1 always does
            k -= 1
            tied = winners(neighbour_labels[:k])
        return tied[0] == truth
    raise ValueError(f"unknown tie rule: {rule}")


def evaluate(neighbours, truths, k, seed):
    """Accuracy of one method's neighbour lists under each tie rule."""
    rng = random.Random(seed)
    labels = [[label for _, label, _ in ranked] for ranked in neighbours]
    count = len(truths)

    def acc(kk, rule):
        hits = (is_correct(seen, truth, kk, rule, rng) for seen, truth in zip(labels, truths))
        return sum(hits) / count

    return {
        "k=1": acc(1, "any"),
        "any": acc(k, "any"),
        "nearest": acc(k, "nearest"),
        "random": acc(k, "random"),
        "ties": sum(len(winners(seen[:k])) > 1 for seen in labels) / count,
    }


# --- output ----------------------------------------------------------------


def clip(text, width):
    return text if len(text) <= width else text[: width - 1] + "…"


def show_example(index, test, neighbours, k):
    truth, text = test[index]
    top = neighbours[index][:3]
    tie = len(winners([label for _, label, _ in neighbours[index][:k]])) > 1
    print(f"\ntest text: {clip(text, 100)}\n  true class: {truth}")
    for dist, label, other in top:
        print(f"  NCD {dist:.3f}  [{label:8}] {clip(other, 70)}")
    top_labels = [label for _, label, _ in neighbours[index][:k]]
    if tie:
        print(f"  top-{k} labels differ {top_labels}: a tie. "
              f"'any' scores this {'correct' if truth in top_labels else 'wrong'}; "
              f"'nearest' predicts {top_labels[0]}.")
    else:
        print(f"  top-{k} labels agree: predicts {top_labels[0]}.")


def explain_ncd(text, other):
    cx, cy, cxy = clen(text), clen(other), clen(text + " " + other)
    print(f"\nworked example: C(x)={cx}  C(y)={cy}  C(xy)={cxy}  ->  "
          f"NCD = ({cxy} - {min(cx, cy)}) / {max(cx, cy)} = {ncd(cx, cy, cxy):.3f}")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="gzip + kNN text classification on a subsample of AG News.")
    ap.add_argument("--train-per-class", type=int, default=250)
    ap.add_argument("--test", type=int, default=500, help="number of test texts")
    ap.add_argument("--k", type=int, default=2, help="neighbours (paper uses 2)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--show", type=int, default=2, help="examples to print")
    ap.add_argument("--data", help="AG News-format CSV to use instead of downloading")
    args = ap.parse_args(argv)

    rng = random.Random(args.seed)
    train, test = split(load_rows(args.data), args.train_per_class, args.test, rng)
    print(f"{len(train)} training texts ({args.train_per_class} per class), "
          f"{len(test)} test texts, k={args.k}, seed={args.seed}")

    train_clen = [clen(t) for _, t in train]
    train_words = [words(t) for _, t in train]
    truths = [label for label, _ in test]

    gz, bow = [], []
    for i, (_, text) in enumerate(test, 1):
        gz.append(gzip_neighbours(text, train, train_clen))
        bow.append(bow_neighbours(text, train, train_words))
        if i % 100 == 0:
            print(f"  classified {i}/{len(test)}", file=sys.stderr)

    shown = list(range(min(args.show, len(test))))
    first_tie = next((i for i, ranked in enumerate(gz)
                      if len(winners([lab for _, lab, _ in ranked[:args.k]])) > 1), None)
    if args.show and first_tie is not None and first_tie not in shown:
        shown.append(first_tie)
    for i in shown:
        show_example(i, test, gz, args.k)
    if shown:
        explain_ncd(test[shown[0]][1], gz[shown[0]][0][2])

    print(f"\naccuracy (one standard error is at most {math.sqrt(0.25 / len(test)):.3f})")
    print(f"{'':22}{'k=1':>8}{'k=%d any' % args.k:>10}{'nearest':>9}{'random':>8}{'ties':>8}")
    for name, neighbours in (("gzip + NCD", gz), ("bag-of-words Jaccard", bow)):
        r = evaluate(neighbours, truths, args.k, args.seed)
        print(f"{name:22}{r['k=1']:8.3f}{r['any']:10.3f}{r['nearest']:9.3f}"
              f"{r['random']:8.3f}{r['ties']:8.1%}")
    print("any = correct if either tied label is right (the paper's scoring); "
          "nearest = closest neighbour breaks ties;\nrandom = coin flip; "
          f"ties = share of texts whose top-{args.k} labels disagree")


if __name__ == "__main__":
    main()
