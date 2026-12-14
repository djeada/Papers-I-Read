#!/usr/bin/env python3
"""Classify news with gzip: no training, no model. Standard library only.

Two texts are close if they compress well together. A new text gets the label
of the training text it is closest to.

    python3 code/fetch_ag_news.py     # once: saves data/ag_news_test.csv
    python3 code/gzip_classify.py
"""
import csv
import gzip
import random
from functools import cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "ag_news_test.csv"
LABELS = {"1": "World", "2": "Sports", "3": "Business", "4": "Sci/Tech"}


def load(path=DATA):
    """Rows of (label, text) from a CSV with columns class, title, description."""
    with open(path, newline="", encoding="utf-8") as file:
        return [(LABELS[number], f"{title} {text}") for number, title, text in csv.reader(file)]


def split(rows, per_class=250, n_test=500, seed=0):
    """Training texts (per_class of each label) and a separate random test set."""
    rng = random.Random(seed)
    train, rest = [], []
    for label in sorted(LABELS.values()):
        texts = [row for row in rows if row[0] == label]
        rng.shuffle(texts)
        train += texts[:per_class]
        rest += texts[per_class:]
    rng.shuffle(rest)
    return train, rest[:n_test]


def compressed(text):
    return len(gzip.compress(text.encode("utf-8")))


@cache
def size(text):
    """Compressed size, remembered so each text is compressed only once."""
    return compressed(text)


def distance(a, b):
    """Normalized compression distance: small when a and b repeat each other."""
    size_a, size_b = size(a), size(b)
    both = compressed(a + " " + b)
    return (both - min(size_a, size_b)) / max(size_a, size_b)


def predict(text, train):
    """The label of the nearest training text."""
    return min(train, key=lambda row: distance(text, row[1]))[0]


def main():
    train, test = split(load())
    guesses = [predict(text, train) for _, text in test]
    right = [guess == label for guess, (label, _) in zip(guesses, test)]

    print(f"{len(train)} training texts, {len(test)} test texts")
    print(f"gzip accuracy: {sum(right) / len(test):.1%}   (guessing: 25%)")
    for ok, guess, (label, text) in list(zip(right, guesses, test))[:8]:
        print(f"{'right' if ok else 'WRONG'}  true {label:9} gzip {guess:9} {text[:56]}")


if __name__ == "__main__":
    main()
