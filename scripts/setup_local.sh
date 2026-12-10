#!/bin/sh
# Installs the local model stack on Apple Silicon and downloads Whisper and the Piper voice.
# The LLM weights are large; download them separately when you start the model server.
set -eu
cd "$(dirname "$0")/.."
uv sync --extra local
mkdir -p models/piper
VOICE="$(basename "${PIPER_VOICE_PATH:-models/piper/pt_BR-faber-medium.onnx}" .onnx)"
[ -f "models/piper/$VOICE.onnx" ] || uv run python -m piper.download_voices --download-dir models/piper "$VOICE"
uv run python -c "from huggingface_hub import snapshot_download; snapshot_download('${LOCAL_WHISPER_MODEL:-mlx-community/whisper-large-v3-turbo}')"
echo "Whisper and Piper are ready. Start the LLM server next (see README)."
