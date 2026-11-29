"""Download the local embedding model once (all-MiniLM-L6-v2, ONNX, about 80 MB).

After this runs, episodic memory embeds fully offline. The model is cached by chromadb in
``~/.cache/chroma/onnx_models/all-MiniLM-L6-v2``.
"""

import asyncio
import sys

from kinship.skeleton.memory.episodic import MINILM_DIMENSIONS, MiniLMEmbedder


async def main() -> int:
    embedder = MiniLMEmbedder()
    [vector] = await embedder.embed(["warm-up"])
    if len(vector) != MINILM_DIMENSIONS:
        sys.stderr.write(f"unexpected embedding size {len(vector)}\n")
        return 1
    sys.stdout.write(f"{embedder.model_id} ready ({MINILM_DIMENSIONS} dimensions)\n")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
