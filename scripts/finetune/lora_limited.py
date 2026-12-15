"""Runs mlx_lm.lora with a capped GPU memory budget so the Mac stays usable.

Set CALLEB_TRAIN_MEMORY_GB (default 6) to change the cap.
"""
import os

import mlx.core as mx
from mlx_lm.lora import main

GB = 1024**3
mx.set_memory_limit(int(float(os.environ.get("CALLEB_TRAIN_MEMORY_GB", "6")) * GB))
mx.set_cache_limit(1 * GB)

if __name__ == "__main__":
    main()
