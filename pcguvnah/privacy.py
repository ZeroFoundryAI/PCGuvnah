"""Check Git objects without printing possible secrets. Defense in depth, not a PII detector."""

import re
import subprocess
import sys


ALLOWED = re.compile(
    r"(?:LICENSE|README\.md|PRIVACY\.md|BENCHMARK\.md|\.gitignore|\.gitattributes|Launch\.cmd|requirements\.txt|pcguvnah/[a-z_]+\.py|tests/test_[a-z_]+\.py|examples/demo\.json)"
)
BLOCKED = [
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    r"\b[a-z]:[\\/]|/(?:home|Users)/[^/\s]+|\\\\[A-Za-z0-9.-]+\\",
    r"\b(?:gh[pousr]_|github_pat_|sk-[a-z-]*|AKIA)[a-z0-9_-]{12,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b(?:password|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*['\"][^'\"]{4,}",
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
    r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
    r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b",
    r"(?<!\d)\+?1?[-. ]?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)",
]


def git(*args):
    return subprocess.check_output(["git", *args])


def inspect_text(content):
    if len(content) > 256 * 1024 or b"\0" in content:
        raise ValueError("binary or oversized content")
    text = content.decode("utf-8")
    for i, pattern in enumerate(BLOCKED):
        match = next(
            (m for m in re.finditer(pattern, text, re.I) if m.group() != "127.0.0.1"),
            None,
        )
        if match:
            raise ValueError(
                f"pattern {i + 1} at line {text.count(chr(10), 0, match.start()) + 1}"
            )


def check_tree(tree, seen):
    for line in git("ls-tree", "-rz", tree).split(b"\0"):
        if not line:
            continue
        meta, raw = line.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        path = raw.decode()
        if not ALLOWED.fullmatch(path) or kind != "blob" or mode != "100644":
            raise ValueError("Unexpected file, link or mode")
        if oid in seen:
            continue
        try:
            inspect_text(git("cat-file", "blob", oid))
        except ValueError as e:
            raise ValueError(f"{path}: {e}") from None
        seen.add(oid)


def check(ref="HEAD"):
    seen = set()
    check_tree(git("write-tree").decode().strip(), seen)
    for revision in git("rev-list", ref).decode().splitlines():
        meta = git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", revision)
        author, email, committer, address, msg = meta.split(b"\0", 4)
        for name, mail in ((author, email), (committer, address)):
            if (
                name != b"ZeroFoundryAI"
                or mail.lower() != b"zerofoundryai" + b"@users.noreply.github.com"
            ):
                raise ValueError("Unexpected commit identity")
        inspect_text(msg)
        check_tree(revision, seen)
    print(f"Privacy checks passed for {len(seen)} unique file versions")


if __name__ == "__main__":
    try:
        check(sys.argv[1] if len(sys.argv) > 1 else "HEAD")
    except ValueError as e:
        sys.exit(str(e))
