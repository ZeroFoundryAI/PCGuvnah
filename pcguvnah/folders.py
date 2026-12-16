import os
from pathlib import Path


def audit(root, limit=10000):
    # Bound the work even in a single huge directory. Never open files.
    pending = [Path(root)]
    visited = singles = skipped = entries = 0
    while pending:
        folder = pending.pop()
        try:
            if folder.is_symlink() or folder.is_junction():
                skipped += 1
                continue
            with os.scandir(folder) as items:
                single = False
                count = 0
                for item in items:
                    entries += 1
                    if entries > limit:
                        return visited, singles, skipped, "partial"
                    count += 1
                    if item.is_dir(follow_symlinks=False):
                        if item.name.lower() in {
                            ".git",
                            "node_modules",
                            ".venv",
                            "__pycache__",
                        }:
                            skipped += 1
                        else:
                            pending.append(Path(item.path))
                    elif count == 1:
                        single = item.name.lower().endswith(".json") and item.is_file(
                            follow_symlinks=False
                        )
                visited += 1
                singles += int(count == 1 and single)
        except OSError:
            skipped += 1
    return visited, singles, skipped, "complete"
