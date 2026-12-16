"""One deterministic vector retrieval job. No user data or downloaded inputs."""

import hashlib
import sys
import numpy as np


def search(seed):
    rng = np.random.default_rng(seed)
    # Integer-valued float32 products and sums are exactly representable.
    db = rng.integers(-32, 32, (32768, 384), dtype=np.int8).astype(np.float32)
    digest = hashlib.sha256()
    for _ in range(4):
        q = rng.integers(-32, 32, (128, 384), dtype=np.int8).astype(np.float32)
        scores = q @ db.T
        digest.update(scores.argmax(axis=1).astype("<i4").tobytes())
        del scores
    return digest.hexdigest()


if __name__ == "__main__":
    print(search(int(sys.argv[1])))
