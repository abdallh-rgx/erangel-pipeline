#!/usr/bin/env python3
"""Push assembled 21.30 content into abdallh-rgx/OpenCode in git-safe batches.

- writes .gitattributes (binary marks) first
- walks assembled tree in sorted order, staging ~1.5GB per commit
- commits + pushes every batch so no single push is oversized
- finally commits inventory.json + README marker
Usage: python3 push_to_opencode.py <assembled_dir> <inventory.json> <repo_dir>
"""
import os
import subprocess
import sys
import time

ASSEMBLED = sys.argv[1]
INVENTORY = sys.argv[2]
REPO = sys.argv[3]
BATCH_BYTES = 1.5 * 1024 * 1024 * 1024


def log(m):
    print(f"[PUSH] {m}", flush=True)


def git(*args, check=True):
    r = subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args[:3])} failed:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
    return r


def main():
    git("config", "http.postBuffer", "524288000")
    git("config", "core.compression", "0")  # chunks already compressed; faster packing
    git("config", "pack.threads", "4")

    gitattr = os.path.join(REPO, "Fortnite21.30", ".gitattributes")
    os.makedirs(os.path.dirname(gitattr), exist_ok=True)
    with open(gitattr, "w") as f:
        f.write("**/* -diff -merge -text\n*.json text\n*.md text\n")
    git("add", "Fortnite21.30/.gitattributes")
    if git("diff", "--cached", "--name-only").stdout.strip():
        git("commit", "-m " + "Fortnite 21.30 content: gitattributes")
        git("push", "origin", "main")

    files = []
    for root, _dirs, names in os.walk(ASSEMBLED):
        for n in names:
            p = os.path.join(root, n)
            files.append((os.path.getsize(p), p))
    files.sort(key=lambda x: x[1])
    total = sum(s for s, _ in files)
    log(f"{len(files)} files, {total/1e9:.2f} GB")

    batch = []
    batch_size = 0
    n_batch = 0
    for size, path in files:
        rel = os.path.relpath(path, ASSEMBLED)
        dst = os.path.join(REPO, "Fortnite21.30", "assembled", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.replace(path, dst)
        batch.append(dst)
        batch_size += size
        if batch_size >= BATCH_BYTES:
            n_batch += 1
            log(f"batch {n_batch}: {len(batch)} files, {batch_size/1e9:.2f} GB -> commit+push")
            git("add", "-A", "Fortnite21.30")
            git("commit", "-m", f"Fortnite 21.30 content batch {n_batch} ({batch_size/1e9:.2f} GB)")
            for attempt in range(3):
                r = git("push", "origin", "main", check=False)
                if r.returncode == 0:
                    break
                log(f"push retry {attempt + 1}: {r.stderr[-300:]}")
                time.sleep(20)
            else:
                raise SystemExit("push failed 3 times")
            batch = []
            batch_size = 0

    shutil_copy = False  # inventory lives next to assembled; copy it in
    import shutil
    shutil.copyfile(INVENTORY, os.path.join(REPO, "Fortnite21.30", "inventory.json"))
    if batch or True:
        n_batch += 1
        git("add", "-A", "Fortnite21.30")
        git("commit", "-m", f"Fortnite 21.30 content final batch {n_batch} + inventory.json")
        git("push", "origin", "main")
    log(f"DONE: {n_batch} batches pushed")


if __name__ == "__main__":
    main()
