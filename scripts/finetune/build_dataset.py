"""Merge synthetic and external cases into train/valid/test JSONL files for mlx-lm.

    uv run python scripts/finetune/build_dataset.py

Writes data/finetune/all.json plus data/finetune/mlx/{train,valid,test}.jsonl (80/10/10,
stratified by source). The test split is never used in training: measure before and after on it.
"""

import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/finetune"


def main() -> None:
    cases = json.loads((DATA / "synthetic.json").read_text())
    external = DATA / "external/external.json"
    if external.exists():
        cases += json.loads(external.read_text())
    else:
        print("external cases not found; run scripts/finetune/fetch_external.py to include them")
    (DATA / "all.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1))

    rng = random.Random(3)
    by_source = defaultdict(list)
    for case in cases:
        by_source[case.get("source", "unknown")].append(case)
    splits = {"train": [], "valid": [], "test": []}
    for group in by_source.values():
        rng.shuffle(group)
        cut_test, cut_valid = len(group) // 10, len(group) // 5
        splits["test"] += group[:cut_test]
        splits["valid"] += group[cut_test:cut_valid]
        splits["train"] += group[cut_valid:]
    out = DATA / "mlx"
    out.mkdir(parents=True, exist_ok=True)
    for name, items in splits.items():
        rng.shuffle(items)
        with open(out / f"{name}.jsonl", "w") as handle:
            for case in items:
                handle.write(json.dumps({"messages": case["messages"]}, ensure_ascii=False) + "\n")
    counts = {source: len(group) for source, group in by_source.items()}
    print(f"{len(cases)} cases {counts} -> " + ", ".join(f"{k} {len(v)}" for k, v in splits.items()))


if __name__ == "__main__":
    main()
