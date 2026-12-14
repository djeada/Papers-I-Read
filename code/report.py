#!/usr/bin/env python3
"""Build an HTML report: gzip classification next to other models, with metrics.

Runs four classifiers on the same training and test texts, scores them against
the true labels, and writes one self-contained HTML page (data/report.html).
Standard library only. Needs data/ag_news_test.csv (see fetch_ag_news.py).

    python3 code/report.py
    python3 code/report.py --train-per-class 5 --test 1000 --seed 1
"""
import argparse
import hashlib
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path

from gzip_classify import DATA, LABELS, compressed, distance, load, split

CLASSES = sorted(LABELS.values())
K = 2  # neighbours, as in the paper
BOOTSTRAP = 2000
TEMPLATE = Path(__file__).with_name("report_template.html")
MODELS = {
    "gzip": ("gzip + NCD", "Nearest training text by compressed distance. No training, no model."),
    "bow": ("Bag of words", "Nearest training text by shared words (Jaccard distance). No compression."),
    "nb": ("Naive Bayes", "Multinomial Naive Bayes on word counts, fitted on the same training texts."),
    "centroid": ("TF-IDF centroid", "Each class is the average TF-IDF vector of its texts; nearest by cosine."),
}


# --- the other classifiers ---------------------------------------------------


@cache
def words(text):
    """Words longer than 3 letters, as a set (the bag-of-words baseline)."""
    for mark in ".,?!":
        text = text.replace(mark, " ")
    return frozenset(word for word in text.lower().split() if len(word) > 3)


def jaccard(a, b):
    wa, wb = words(a), words(b)
    union = len(wa | wb)
    return 1 - len(wa & wb) / union if union else 1.0


def tokens(text):
    return re.findall(r"[a-z]{3,}", text.lower())


def naive_bayes(train):
    counts = {label: Counter() for label in CLASSES}
    for label, text in train:
        counts[label].update(tokens(text))
    vocabulary = {word for counter in counts.values() for word in counter}
    totals = {label: sum(counter.values()) for label, counter in counts.items()}
    prior = {label: math.log(sum(l == label for l, _ in train) / len(train)) for label in CLASSES}

    def score(label, text):
        known = [word for word in tokens(text) if word in vocabulary]
        return prior[label] + sum(
            math.log((counts[label][word] + 1) / (totals[label] + len(vocabulary))) for word in known
        )

    return lambda text: max(CLASSES, key=lambda label: score(label, text))


def tfidf_centroid(train):
    docs = [Counter(tokens(text)) for _, text in train]
    frequency = Counter(word for doc in docs for word in doc)
    idf = {word: math.log(len(docs) / count) + 1 for word, count in frequency.items()}

    def vector(counter):
        raw = {word: (1 + math.log(n)) * idf[word] for word, n in counter.items() if word in idf}
        norm = math.sqrt(sum(value * value for value in raw.values())) or 1.0
        return {word: value / norm for word, value in raw.items()}

    sums = {label: defaultdict(float) for label in CLASSES}
    for (label, _), doc in zip(train, docs):
        for word, value in vector(doc).items():
            sums[label][word] += value
    centroids = {label: dict(vec) for label, vec in sums.items()}

    def cosine(vec, centroid):
        norm = math.sqrt(sum(value * value for value in centroid.values())) or 1.0
        return sum(value * centroid.get(word, 0.0) for word, value in vec.items()) / norm

    return lambda text: max(CLASSES, key=lambda label: cosine(vector(Counter(tokens(text))), centroids[label]))


# --- nearest neighbours and how ties are scored -------------------------------


def neighbours(test, train, measure):
    """For each test text, the training items as (distance, label, index), nearest first."""
    return [
        sorted(((measure(text, other), label, i) for i, (label, other) in enumerate(train)), key=lambda x: x[0])
        for _, text in test
    ]


def tied(labels):
    """Labels sharing the most votes, nearest first."""
    counts = Counter(labels)
    top = max(counts.values())
    return [label for label in dict.fromkeys(labels) if counts[label] == top]


def tie_scores(ranked, truths, seed):
    """Accuracy of the same k=2 neighbours under three ways to score a tie."""
    rng = random.Random(seed)
    top = [[label for _, label, _ in found[:K]] for found in ranked]
    ties = [tied(labels) for labels in top]
    n = len(truths)
    random_hits = sum((rng.choice(t) if len(t) > 1 else t[0]) == truth for t, truth in zip(ties, truths))
    return {
        "any": sum(truth in t for t, truth in zip(ties, truths)) / n,
        "nearest": sum(labels[0] == truth for labels, truth in zip(top, truths)) / n,
        "random": random_hits / n,
        "ties": sum(len(t) > 1 for t in ties) / n,
    }


# --- metrics ---------------------------------------------------------------------


def wilson(hits, n, z=1.96):
    """95% interval for an accuracy of hits out of n."""
    p = hits / n
    scale = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / scale
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / scale
    return [centre - half, centre + half]


def per_class(truths, guesses):
    confusion = [[sum(t == a and g == b for t, g in zip(truths, guesses)) for b in CLASSES] for a in CLASSES]
    rows = []
    for i, label in enumerate(CLASSES):
        hits, support = confusion[i][i], sum(confusion[i])
        predicted = sum(row[i] for row in confusion)
        precision = hits / predicted if predicted else 0.0
        recall = hits / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        rows.append({"label": label, "precision": precision, "recall": recall, "f1": f1, "support": support})
    return confusion, rows


def describe(model, truths, guesses):
    n = len(truths)
    hits = sum(t == g for t, g in zip(truths, guesses))
    confusion, rows = per_class(truths, guesses)
    macro = {key: sum(row[key] for row in rows) / len(rows) for key in ("precision", "recall", "f1")}
    name, about = MODELS[model]
    return {
        "id": model,
        "name": name,
        "about": about,
        "accuracy": hits / n,
        "ci": wilson(hits, n),
        "macro": macro,
        "classes": rows,
        "confusion": confusion,
    }


def paired_gap(first, second, seed=0):
    """Accuracy of `first` minus `second`, with a paired bootstrap 95% interval."""
    rng = random.Random(seed)
    n = len(first)
    gaps = sorted(
        sum(first[i] - second[i] for i in [rng.randrange(n) for _ in range(n)]) / n for _ in range(BOOTSTRAP)
    )
    return sum(first) / n - sum(second) / n, [gaps[int(0.025 * BOOTSTRAP)], gaps[int(0.975 * BOOTSTRAP) - 1]]


# --- assembling the report -----------------------------------------------------------


def worked_example(test, train, found):
    """C(x), C(y), C(xy) for the first test text and its nearest training text."""
    text, other = test[0][1], train[found[0][0][2]][1]
    cx, cy, cxy = compressed(text), compressed(other), compressed(text + " " + other)
    return {"x": text, "y": other, "cx": cx, "cy": cy, "cxy": cxy, "ncd": distance(text, other)}


def shown_path(path):
    """The data file as a repository-relative path, so the report holds no home directory."""
    try:
        return str(Path(path).resolve().relative_to(Path(__file__).resolve().parent.parent))
    except ValueError:
        return Path(path).name


def build(args):
    raw = Path(args.data).read_bytes()
    train, test = split(load(args.data), args.train_per_class, args.test, args.seed)
    truths = [label for label, _ in test]
    print(f"{len(train)} training texts, {len(test)} test texts; classifying ...", file=sys.stderr)

    gzip_found = neighbours(test, train, distance)
    bow_found = neighbours(test, train, jaccard)
    bayes, centroid = naive_bayes(train), tfidf_centroid(train)
    guesses = {
        "gzip": [found[0][1] for found in gzip_found],
        "bow": [found[0][1] for found in bow_found],
        "nb": [bayes(text) for _, text in test],
        "centroid": [centroid(text) for _, text in test],
    }
    models = sorted((describe(m, truths, guesses[m]) for m in MODELS), key=lambda m: -m["accuracy"])
    right = {m: [int(g == t) for g, t in zip(guesses[m], truths)] for m in MODELS}
    paired = []
    for m in MODELS:
        gap, ci = paired_gap(right["gzip"], right[m])
        paired.append({"id": m, "gap": gap, "ci": ci})

    items = [
        {
            "text": text,
            "true": label,
            "guess": {m: guesses[m][i] for m in MODELS},
            "tie": len(tied([lab for _, lab, _ in gzip_found[i][:K]])) > 1,
            "near": [
                {"d": d, "label": lab, "text": train[j][1]} for d, lab, j in gzip_found[i][:3]
            ],
        }
        for i, (label, text) in enumerate(test)
    ]
    return {
        "meta": {
            "dataset": "AG News, test split",
            "file": shown_path(args.data),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "rows": raw.count(b"\n"),
            "train": len(train),
            "test": len(test),
            "per_class": args.train_per_class,
            "seed": args.seed,
            "k": K,
            "chance": 1 / len(CLASSES),
            "command": "python3 code/report.py " + " ".join(sys.argv[1:]),
        },
        "classes": CLASSES,
        "counts": {
            "train": dict(Counter(label for label, _ in train)),
            "test": dict(Counter(truths)),
        },
        "models": models,
        "paired": paired,
        "scoring": {
            "gzip": tie_scores(gzip_found, truths, args.seed),
            "bow": tie_scores(bow_found, truths, args.seed),
        },
        "example": worked_example(test, train, gzip_found),
        "items": items,
    }


def write(report, out):
    page = TEMPLATE.read_text(encoding="utf-8")
    blob = json.dumps(report, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    out.parent.mkdir(exist_ok=True)
    out.write_text(page.replace("/*__REPORT__*/null", blob), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Build the gzip classification report.")
    ap.add_argument("--data", default=DATA, help="AG News CSV (class, title, description)")
    ap.add_argument("--train-per-class", type=int, default=250)
    ap.add_argument("--test", type=int, default=500)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=DATA.with_name("report.html"))
    args = ap.parse_args()
    write(build(args), args.out)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
