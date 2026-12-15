#!/bin/sh
# Builds the dataset and fine-tunes Qwen3.5-4B with LoRA on this Mac (mlx-lm).
# Stop llama-server, Calleb and other heavy apps first: training uses ~8-10 GB.
set -eu
cd "$(dirname "$0")/../.."
uv sync --extra local
uv run python scripts/finetune/fetch_external.py "$@"   # pass --consumerbr FILE to include ConsumerBR
uv run python scripts/finetune/build_dataset.py
nice -n 19 uv run python scripts/finetune/lora_limited.py --config scripts/finetune/lora.yaml
nice -n 19 uv run python scripts/finetune/lora_limited.py --config scripts/finetune/lora.yaml --train false --test true --data data/finetune/mlx
echo "Adapter saved in models/adapters/calleb-qwen3.5-4b. See scripts/finetune/README.md to serve it."
