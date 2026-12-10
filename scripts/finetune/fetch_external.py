"""Download and convert the external datasets into Calleb's chat format.

The raw files are NOT committed: their licenses do not clearly allow redistribution or
commercial use (see scripts/finetune/README.md). This script fetches them on the training
machine into data/finetune/external/ (git-ignored) and writes converted cases next to them.

- Beyond IVR Touch-Tones (Rojas-Galeano, 2025, arXiv:2510.21715), Figshare article 30118690:
  920 English customer intents, each routed to a DTMF path in a synthetic telecom IVR.
  Each intent becomes one menu-decision case at one level of its path (menu speech -> key).
- ConsumerBR (PROPOR 2026): research-only license, distributed through Zenodo on request.
  If you have the export, pass --consumerbr PATH (CSV or JSONL with a complaint text column);
  complaints become goals for Portuguese menu cases. Check the license before using it.

    uv run python scripts/finetune/fetch_external.py [--consumerbr data.csv]
"""

import argparse
import csv
import json
import random
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.finetune.generate_synthetic import SECTORS, decision_messages, option_line  # noqa: E402
from src.agents.decision import Decision  # noqa: E402
from src.core.goal import Goal  # noqa: E402

OUT = ROOT / "data/finetune/external"
FIGSHARE = "https://ndownloader.figshare.com/files/"
BEYOND_IVR_FILES = {"augmented_user_intents.csv": "57928294", "plain_text_ivr.txt": "57928303"}


def download() -> Path:
    folder = OUT / "beyond_ivr"
    folder.mkdir(parents=True, exist_ok=True)
    for name, file_id in BEYOND_IVR_FILES.items():
        target = folder / name
        if not target.exists():
            request = urllib.request.Request(FIGSHARE + file_id, headers={"User-Agent": "calleb-dataset-fetch"})
            with urllib.request.urlopen(request, timeout=60) as response:
                target.write_bytes(response.read())
    return folder


def parse_menus(text: str) -> dict[str, str]:
    """Map each DTMF prefix ('' for the root) to the spoken menu message."""
    menus, path, lines = {}, None, []
    for raw in text.splitlines():
        line = raw.strip()
        header = re.search(r"\(DTMF: ([\d-]+)\)", line)
        if line.startswith("--- Root Menu"):
            path, lines = "", []
        elif header:
            if path is not None and lines:
                menus[path] = " ".join(lines)
            path, lines = header.group(1), []
        elif line and path is not None and not line.startswith(("IVR Message", "---", "IVR Menu")):
            lines.append(line)
    if path is not None and lines:
        menus[path] = " ".join(lines)
    return menus


def beyond_ivr_cases(folder: Path, seed: int) -> list[dict]:
    """One case per intent (920), at a random level of its path, with the earlier levels as history."""
    rng = random.Random(seed)
    menus = parse_menus((folder / "plain_text_ivr.txt").read_text())
    cases = []
    with open(folder / "augmented_user_intents.csv", newline="") as handle:
        for row in csv.DictReader(handle):
            steps = row["dtmf_path"].split("-")
            labels = [part.strip() for part in row["description"].split("->")]
            depth = rng.randrange(len(steps))
            menu = menus.get("-".join(steps[:depth]))
            if not menu:
                continue
            history: list[str] = []
            for level in range(depth):
                history += [menus.get("-".join(steps[:level]), ""), f"digits: {steps[level]}"]
            goal = Goal(objective=row["customer_intent"][:1000], reach_human=row["type"].strip().lower().startswith("agent"))
            reason = f"Routes toward {labels[min(depth, len(labels) - 1)]}"[:240]
            case = decision_messages(goal, menu, history, Decision(action="digits", digits=steps[depth], reason=reason))
            case["source"] = "beyond_ivr"
            cases.append(case)
    return cases


def consumerbr_cases(path: Path, limit: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    if path.suffix == ".jsonl":
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    else:
        with open(path, newline="") as handle:
            rows = list(csv.DictReader(handle))
    column = next((c for c in ("relato", "complaint", "texto", "text", "consumer_text") if rows and c in rows[0]), None)
    if column is None:
        raise SystemExit(f"No complaint text column found in {path}; columns: {list(rows[0]) if rows else []}")
    cases = []
    for row in rng.sample(rows, k=min(limit, len(rows))):
        text = " ".join(str(row[column]).split())[:400]
        if len(text) < 20:
            continue
        sector = SECTORS[rng.choice(list(SECTORS))]
        options = rng.sample(sector["options"], k=min(4, len(sector["options"])))
        keys = rng.sample(list("12345678"), k=len(options))
        lines = [option_line(phrase, key, rng) for (_, phrase), key in zip(options, keys)]
        human_key = rng.choice(["0", "9"])
        lines.insert(rng.randint(0, len(lines)), option_line("falar com um atendente", human_key, rng))
        goal = Goal(objective=f"Resolver esta reclamação: {text}"[:1000], reach_human=True)
        case = decision_messages(goal, " ".join(lines), [], Decision(action="digits", digits=human_key,
                                                                      reason="Direct option to reach a human representative"))
        case["source"] = "consumerbr"
        cases.append(case)
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--consumerbr", type=Path, help="local ConsumerBR export (CSV or JSONL)")
    parser.add_argument("--consumerbr-limit", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    cases = beyond_ivr_cases(download(), args.seed)
    print(f"beyond_ivr: {len(cases)} cases")
    if args.consumerbr:
        extra = consumerbr_cases(args.consumerbr, args.consumerbr_limit, args.seed)
        print(f"consumerbr: {len(extra)} cases")
        cases += extra
    (OUT / "external.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1))
    print(f"wrote {OUT / 'external.json'}")


if __name__ == "__main__":
    main()
