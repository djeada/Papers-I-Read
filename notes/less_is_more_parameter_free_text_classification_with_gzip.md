## Less is More: Parameter-Free Text Classification with Gzip

Also published as "Low-Resource" Text Classification: A Parameter-Free Classification Method with Compressors (ACL Findings 2023).

### Links

* https://arxiv.org/abs/2212.09410
* https://aclanthology.org/2023.findings-acl.426/
* Authors' code: https://github.com/bazingagin/npc_gzip
* Critique of the scoring: https://kenschutte.com/gzip-knn-paper/
* Bag-of-words comparison: https://arxiv.org/abs/2307.15002
* My reconstruction: [`code/gzip_knn_text_classification.py`](../code/gzip_knn_text_classification.py)
* Minimal demo and HTML report: [`code/gzip_classify.py`](../code/gzip_classify.py) (the classifier in about 70 lines), [`code/report.py`](../code/report.py) (compares it with three other models); `code/fetch_ag_news.py` downloads the data

### Notes

#### Summary

Classify text with no training: compress each text with gzip, measure how similar two texts are from how well they compress together, and label a test text by its nearest training texts. The paper reports results competitive with non-pretrained neural networks, better than BERT on five out-of-distribution sets (four of them low-resource languages), and strength in few-shot settings. The idea is neat. The headline comparison turned out to depend on how ties were scored.

#### Key ideas

* **Normalized Compression Distance:** `NCD(x, y) = (C(xy) - min(C(x), C(y))) / max(C(x), C(y))`, where `C` is compressed length and `xy` is the two texts joined with a space. If `y` repeats strings from `x`, `xy` compresses well and the distance is small. It approximates an uncomputable Kolmogorov-complexity distance.
* **Classifier:** plain kNN over that distance, with `k=2`. No parameters, no pre-training, no fine-tuning.
* **What gzip actually matches** is shared character strings, not meaning. In the default run of my reconstruction, the three nearest neighbours of an article headed "(NewsFactor)" were three other "(NewsFactor) NewsFactor -" articles, all Sci/Tech. That is a shared-boilerplate match that happens to correlate with the label, seen in one example rather than measured.

#### Does it hold up?

With `k=2`, two neighbours with different labels are a tie. In the authors' code (`original_codebase/experiments.py`, as of December 2026), `calc_acc` has `rand=False` by default and the `--random` flag is off by default. In that mode a prediction counts as correct if *any* tied label is the true one, which is roughly top-2 accuracy. Ken Schutte found this in July 2023. With a standard tie-break his corrected numbers were lower: KinyarwandaNews 0.891 to 0.835, KirundiNews 0.905 to 0.858, SwahiliNews 0.927 to 0.850. He reports that on KirundiNews gzip went from best to worst. Juri Opitz recomputed the scores with realistic tie-breaking and showed that a bag-of-words kNN (Jaccard distance on word sets) is similar or better, and cheaper.

I re-scored the same neighbours on a subsample of AG News (4 classes, 500 or 1,000 test texts, seed 0, Python 3.12). One standard error is at most 0.022 at n=500 and 0.016 at n=1,000.

| Training texts | Method | k=1 (= nearest wins) | k=2, paper's scoring | k=2, random ties |
|---|---|---|---|---|
| 5 per class | gzip + NCD | 0.356 | 0.565 | 0.344 |
| 5 per class | bag-of-words | 0.420 | 0.600 | 0.366 |
| 250 per class | gzip + NCD | 0.646 | 0.798 | 0.602 |
| 250 per class | bag-of-words | 0.704 | 0.818 | 0.650 |
| 1000 per class | gzip + NCD | 0.755 | 0.868 | 0.715 |
| 1000 per class | bag-of-words | 0.746 | 0.857 | 0.731 |

* The method really does work without training: from 0.36 with 20 training texts to 0.76 with 4,000, against 0.25 for chance.
* The tie rule alone adds 11 to 21 points for gzip. For gzip the top-2 neighbours disagree on 36% to 71% of texts, and the gap is largest with the least training data, which is exactly where the few-shot claim lives.
* Under fair scoring, bag-of-words is ahead by about 4 to 6 points at 5 and 250 per class (the gap persisted with 2,000 test texts and with a second seed) and level at 1,000 per class.

Limits: this is a subsample of one dataset, not the paper's full benchmark. I did not reproduce the paper's full AG News result or any low-resource-language result, and I did not check whether the authors have since published corrected numbers. The bag-of-words baseline is my implementation of Opitz's distance.

#### Takeaway

When a trivial method beats a trained model, check the metric and the baselines before the idea. Here the deciding factor was a default tie rule in the evaluation code, not the compressor.
