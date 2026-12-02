#!/usr/bin/env python3
"""Read a real pak from the installed APK and derive the parameters the test
pak must use (version + path-hash seed) so the engine parses our pak exactly
like its own.

Layout reference (FPakInfo footer, sizes by version):
  v1-v2: 45 B, v3: 49, v4-v6: 53, v7-v9: 221, v10-v11: 225 (v10+ adds the 8B
  path-hash seed). The footer starts with the pak magic and, for v10+, ends
  with it too.
"""
import struct
import sys
import zipfile

PAK_MAGIC = 0x5A6F12E1

SIZES = {1: 45, 2: 45, 3: 49, 4: 53, 5: 53, 6: 53, 7: 221, 8: 221, 9: 221, 10: 225, 11: 225}


def log(msg):
    print(f"[PAKDET] {msg}", flush=True)


def parse_footer(buf):
    """buf = last N bytes; try every plausible version and return parsed info."""
    results = []
    for ver, size in SIZES.items():
        if len(buf) < size:
            continue
        f = buf[-size:]
        (magic,) = struct.unpack_from("<I", f, 0)
        if magic != PAK_MAGIC:
            continue
        (version,) = struct.unpack_from("<i", f, 4)
        if version != ver:
            continue
        idx_off, idx_size = struct.unpack_from("<qq", f, 8)
        idx_hash = f[24:44]
        (benc,) = struct.unpack_from("<B", f, 44)
        seed = 0
        if version >= 10:
            (seed,) = struct.unpack_from("<Q", f, 45)
        # v10+ footers end with the magic again
        if version >= 10:
            (tail_magic,) = struct.unpack_from("<I", f, size - 4)
            if tail_magic != PAK_MAGIC:
                continue
        results.append((version, idx_off, idx_size, benc, seed))
    return results


def main(apk_path):
    with zipfile.ZipFile(apk_path) as z:
        paks = [n for n in z.namelist() if n.lower().endswith(".pak")]
        if not paks:
            log("ERROR: no .pak files in APK")
            sys.exit(1)
        log(f"found {len(paks)} paks; parsing: {paks[0]}")
        # read just the tail of the first pak (footer is at the very end)
        with z.open(paks[0]) as f:
            f.seek(0, 2)
            total = f.tell()
            log(f"pak size: {total} bytes")
            f.seek(max(0, total - 512))
            tail = f.read(512)

    results = parse_footer(tail)
    if not results:
        log("ERROR: could not parse pak footer with any known version layout")
        sys.exit(1)
    version, idx_off, idx_size, enc, seed = results[0]
    log(f"DETECTED: version={version} index_offset={idx_off} index_size={idx_size} "
        f"encrypted_index={enc} path_hash_seed={hex(seed)}")
    # sanity: index offset must land inside the file
    if not (0 < idx_off < total):
        log(f"ERROR: index offset {idx_off} outside pak (size {total}) — parse wrong")
        sys.exit(1)
    print(f"::set-output name=pak_version::{version}")
    print(f"::set-output name=path_hash_seed::{seed}")


if __name__ == "__main__":
    main(sys.argv[1])
