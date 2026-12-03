#!/usr/bin/env python3
"""Download 100% of a Fortnite build manifest content from Epic's CDN.

Extends fetch_build.py (same parsing/verification core) with:
  --all            download every chunk (deduped, sha-verified) then assemble
                   every file; files > --split-mb are stored as 64MB parts
  --chunks-dir DIR raw CDN chunk cache (deleted-friendly after assembly)
  --out DIR        assembled tree root
  --split-mb MB    threshold above which files are stored in parts (default 64)

Outputs (in --out):
  assembled/<original tree>          every manifest file (big ones split)
  inventory.json                     [{name, size, sha1, stored: [paths]}]

Disk plan on CI: chunks (~12GB) + assembled (13.7GB) -> needs ~26GB free.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_build import load_manifest, parse_manifest, fetch_chunk  # noqa: E402


def log(msg):
    print(f"[ALL] {msg}", flush=True)


def download_all_chunks(manifest_path, chunks_dir, workers=16):
    blob = load_manifest(manifest_path)
    meta, chunk_lookup, files = parse_manifest(blob)
    log(f"build {meta['build_version']} | {meta['chunk_count']} chunks | {meta['file_count']} files")
    os.makedirs(chunks_dir, exist_ok=True)

    todo = []
    for guid_hex, (rolling, sha, size) in chunk_lookup.items():
        path = os.path.join(chunks_dir, guid_hex[:2], f"{guid_hex}.bin")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        todo.append((guid_hex, rolling, sha, size, path))
    log(f"chunks to download: {len(todo)}")

    done = [0]

    def work(item):
        guid_hex, rolling, sha, size, path = item
        guid = bytes.fromhex(guid_hex)
        payload = fetch_chunk(guid, rolling, sha)
        tmp = path + ".tmp"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(payload)
        os.replace(tmp, path)
        done[0] += 1
        if done[0] % 500 == 0:
            log(f"chunks {done[0]}/{len(todo)}")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(work, todo))
    log(f"all chunks cached in {chunks_dir}")
    return meta, chunk_lookup, files


def assemble_all(files, chunk_lookup, chunks_dir, out_dir, split_mb, inventory_path):
    split_bytes = split_mb * 1024 * 1024

    def read_part(guid_hex, off, sz):
        path = os.path.join(chunks_dir, guid_hex[:2], f"{guid_hex}.bin")
        with open(path, "rb") as f:
            f.seek(off)
            return f.read(sz)

    inventory = []
    errors = []

    def process(entry):
        name = entry["name"]
        try:
            buf = bytearray()
            for guid, off, sz in entry["parts"]:
                buf += read_part(guid.hex(), off, sz)
            digest = hashlib.sha1(buf).hexdigest()
            if digest != entry["hash"]:
                errors.append(f"SHA MISMATCH {name}")
                log(f"FILE SHA MISMATCH {name}: got {digest} want {entry['hash']}")
                return None
            rel = name.replace("\\", "/")
            if len(buf) > split_bytes:
                stored = []
                part_size = 64 * 1024 * 1024
                n = (len(buf) + part_size - 1) // part_size
                for i in range(n):
                    ppath = os.path.join(out_dir, rel + f"__part{i:03d}")
                    os.makedirs(os.path.dirname(ppath), exist_ok=True)
                    with open(ppath, "wb") as f:
                        f.write(buf[i * part_size:(i + 1) * part_size])
                    stored.append(rel + f"__part{i:03d}")
                inventory.append({"name": rel, "size": len(buf), "sha1": digest,
                                  "stored": stored, "split": True})
            else:
                ppath = os.path.join(out_dir, rel)
                os.makedirs(os.path.dirname(ppath), exist_ok=True)
                with open(ppath, "wb") as f:
                    f.write(buf)
                inventory.append({"name": rel, "size": len(buf), "sha1": digest,
                                  "stored": [rel], "split": False})
            return name
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
            log(f"ERROR {name}: {e}")
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(process, files))
    ok = sum(1 for r in results if r)
    log(f"assembled {ok}/{len(files)} files; errors: {len(errors)}")
    if errors:
        with open(inventory_path + ".errors.txt", "w") as f:
            f.write("\n".join(errors))
    with open(inventory_path, "w") as f:
        json.dump({"meta_build": "21.30", "files": inventory}, f, indent=1)
    return ok, len(files), errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--chunks-dir", default="chunks")
    ap.add_argument("--out", default="assembled")
    ap.add_argument("--split-mb", type=int, default=64)
    ap.add_argument("--inventory", default=None)
    ap.add_argument("--info-only", action="store_true")
    args = ap.parse_args()
    inventory_path = args.inventory or os.path.join(args.out, "..", "inventory.json")

    if args.info_only:
        blob = load_manifest(args.manifest)
        meta, _, files = parse_manifest(blob)
        total = sum(f["size"] for f in files)
        log(f"build={meta['build_version']} files={meta['file_count']} chunks={meta['chunk_count']} total={total/1e9:.2f}GB")
        return

    meta, chunk_lookup, files = download_all_chunks(args.manifest, args.chunks_dir)
    ok, total, errors = assemble_all(files, chunk_lookup, args.chunks_dir,
                                     args.out, args.split_mb, os.path.abspath(inventory_path))
    # chunk cache no longer needed once assembled
    shutil.rmtree(args.chunks_dir, ignore_errors=True)
    log(f"DONE ok={ok}/{total} errors={len(errors)}")


if __name__ == "__main__":
    main()
