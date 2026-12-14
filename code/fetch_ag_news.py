#!/usr/bin/env python3
"""Download the AG News test split (7,600 rows) to data/ag_news_test.csv.

The file comes from a public GitHub mirror, pinned to one commit and checked
against a SHA-256, so the data is exactly what the notes describe. It is not
stored in this repository (the mirror has no license).
"""
import hashlib
import urllib.request
from pathlib import Path

URL = (
    "https://raw.githubusercontent.com/mhjabreel/CharCnn_Keras/"
    "03836ce08fce38daac53e9b4255ef16e0b9f6303/data/ag_news_csv/test.csv"
)
SHA256 = "521465c2428ed7f02f8d6db6ffdd4b5447c1c701962353eb2c40d548c3c85699"
OUT = Path(__file__).resolve().parent.parent / "data" / "ag_news_test.csv"

raw = urllib.request.urlopen(URL, timeout=60).read()
digest = hashlib.sha256(raw).hexdigest()
if digest != SHA256:
    raise SystemExit(f"checksum mismatch ({digest}); nothing saved")
OUT.parent.mkdir(exist_ok=True)
OUT.write_bytes(raw)
print(f"saved {len(raw):,} bytes to {OUT}")
