# Fine-tuning Qwen3.5-4B for Calleb

The goal is to make the small local model reliable at Calleb's two jobs:

- **Menu decisions:** turn phone-menu speech into `{"action", "digits", "reason"}` JSON.
- **Voice turns:** speak as the customer once a representative answers. The model should:
  - answer the representative's questions instead of offering help;
  - repeat numbers digit by digit when asked;
  - end a finished call with `[END]`.

## Data

| Source | Cases | In Git | Notes |
|---|---|---|---|
| Synthetic, from [generate_synthetic.py](generate_synthetic.py) | 1,500 | yes, in `data/finetune/synthetic.json` | Brazilian Portuguese. Covers banking, telecom, delivery, healthcare, retail and utility menus, keypad words written as digits or number words, speech-recognition errors ("de GT4", "Entretenimento"), hold and closed messages, greetings, and multi-turn voice scenes. Seed 7, so the file is reproducible. |
| [Beyond IVR Touch-Tones](https://arxiv.org/abs/2510.21715) (Rojas-Galeano, 2025), [Figshare 30118690](https://figshare.com/articles/dataset/Beyond_IVR_Touch-Tones_Customer_Intent_Routing_using_LLMs/30118690) | 920 | no, downloaded by [fetch_external.py](fetch_external.py) | English intents routed through a synthetic telecom IVR. Each intent becomes one case at one level of its DTMF path, with the earlier menus as history. |
| [ConsumerBR](https://aclanthology.org/2026.propor-1.66/) (PROPOR 2026) | optional | no | 3.1 million Consumidor.gov.br complaints, distributed on Zenodo. Pass a local export with `--consumerbr FILE`; each complaint becomes the goal of a Portuguese menu case. |

**Licenses: check before training a commercial model.**

- **ConsumerBR** is released under a *research-only* license. The license forbids redistribution and use for non-research purposes, so it is not downloaded automatically.
- **Beyond IVR:** the Figshare article states no data license, and the paper itself is CC BY-NC-ND 4.0.

For that reason, neither dataset's files are stored in this repository. The scripts fetch or read them only on the training machine.

`build_dataset.py` merges everything into `data/finetune/all.json` and stratified `train/valid/test` JSONL splits (80/10/10) in `data/finetune/mlx/`. Each case is a `messages` list with the same system prompt and user format the app sends at runtime, so the model learns the real input.

## Train

```bash
scripts/finetune/train.sh                       # synthetic + Beyond IVR
scripts/finetune/train.sh --consumerbr export.csv  # also ConsumerBR, if its license allows your use
```

**Before you start:** stop `llama-server`, Calleb and other heavy apps.

**Memory:** training uses QLoRA on `mlx-community/Qwen3.5-4B-MLX-4bit`, with 16 adapted layers, rank 16, and gradient checkpointing. Expect roughly 8–10 GB of memory.

**Time:** 600 iterations of 8 examples is about 2.5 epochs, or ~3.5 million tokens at ~720 tokens per example. On an M4 Pro, estimate 1–2 hours. `mlx_lm.lora` prints tokens per second in the first minutes, which gives the real figure. Settings are in [lora.yaml](lora.yaml).

When training finishes, the script reports loss on the held-out test split. The adapter is saved in `models/adapters/calleb-qwen3.5-4b`.

## Serve the fine-tuned model

```bash
uv run mlx_lm.server --model mlx-community/Qwen3.5-4B-MLX-4bit \
  --adapter-path models/adapters/calleb-qwen3.5-4b --port 8080
```

Then set `LOCAL_LLM_MODEL=mlx-community/Qwen3.5-4B-MLX-4bit` in `.env` and restart Calleb.

`mlx_lm.server` does not enforce the JSON schema. The fine-tuned model should produce the right format, and Calleb fills in missing fields and falls back to `wait` on invalid output.

To keep llama.cpp's schema enforcement instead, follow these steps:

1. Fuse the adapter: `mlx_lm.fuse --dequantize`.
2. Convert the result to GGUF with llama.cpp's `convert_hf_to_gguf.py`.
3. Quantize it to Q4_K_M.
