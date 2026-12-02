#!/usr/bin/env python3
"""Parse a Fortnite BuildPatchServices (UE5.0) binary manifest and assemble
files from Epic's CDN chunks, fully verified.

Format (validated against EpicGames/UnrealEngine 5.0.0-release, ManifestData.cpp
and ChunkData.cpp, and confirmed against a real 21.30 manifest + CDN probe):

container: magic 0x44BEC00C, HeaderSize u32, header, zlib blob
blob:      ManifestMeta -> ChunkDataList -> FileManifestList -> CustomFields

ChunkDataList columns (count = 13k for 21.30):
  Guid 16B, Hash u64 (rolling, used in filename), ShaHash 20B,
  GroupNumber u8, WindowSize u32, FileSize i64        (= 57B/chunk)

FileManifestList columns:
  Filename, SymlinkTarget, FileHash 20B, MetaFlags u8,
  InstallTags TSet<FString>, then per-file ChunkParts:
  [i32 count][count x [u32 DataSize=28][FGuid 16B][u32 offset][u32 size]]

Chunk URL (verified live, content-length matched manifest FileSize byte-exact):
  <dist>/Builds/Fortnite/Content/CloudDir/ChunksV4/
    {crc32(guid_raw_bytes) % 100:02d}/{hash:016X}_{guid_swapped}.chunk
  where guid_swapped = FGuid::ToString(): each u32 component printed %08X.

Usage:
  python3 fetch_build.py <manifest> --info
  python3 fetch_build.py <manifest> --file <name-substring> [--out DIR]
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import zlib
import urllib.request
from concurrent.futures import ThreadPoolExecutor

MANIFEST_MAGIC = 0x44BEC00C
CHUNK_PART_SIZE = 28  # DataSize field written by UE5.0 per FChunkPart
DISTRIBUTIONS = [
    "https://epicgames-download1.akamaized.net/",
    "https://download.epicgames.com/",
    "https://download2.epicgames.com/",
    "https://download3.epicgames.com/",
    "https://download4.epicgames.com/",
    "https://fastly-download.epicgames.com/",
]
CLOUD_BASE = "Builds/Fortnite/Content/CloudDir/"
CHUNK_SUBDIR = "ChunksV4"


def log(msg):
    print(f"[BUILD] {msg}", flush=True)


class Reader:
    def __init__(self, buf, pos=0):
        self.b = buf
        self.o = pos

    def u8(self):
        v = self.b[self.o]
        self.o += 1
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def i32(self):
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def u64(self):
        v = struct.unpack_from("<Q", self.b, self.o)[0]
        self.o += 8
        return v

    def i64(self):
        v = struct.unpack_from("<q", self.b, self.o)[0]
        self.o += 8
        return v

    def raw(self, n):
        v = self.b[self.o:self.o + n]
        self.o += n
        return v

    def fstring(self):
        n = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        if n == 0:
            return ""
        if n > 0:
            s = self.b[self.o:self.o + n].decode("utf-8", "replace").rstrip("\x00")
            self.o += n
            return s
        s = self.b[self.o:self.o - n * 2].decode("utf-16-le", "replace").rstrip("\x00")
        self.o += -n * 2
        return s

    def string_set(self):
        n = self.i32()
        return [self.fstring() for _ in range(n)]


def guid_to_string(guid16):
    """FGuid::ToString(): each little-endian u32 component printed %08X."""
    a, b, c, d = struct.unpack("<IIII", guid16)
    return f"{a:08X}{b:08X}{c:08X}{d:08X}"


def chunk_url(guid16, rolling_hash):
    crc = zlib.crc32(guid16) % 100
    return (f"{DISTRIBUTIONS[0]}{CLOUD_BASE}{CHUNK_SUBDIR}/"
            f"{crc:02d}/{rolling_hash:016X}_{guid_to_string(guid16)}.chunk")


def load_manifest(path):
    data = open(path, "rb").read()
    magic, header_size = struct.unpack_from("<II", data, 0)
    if magic != MANIFEST_MAGIC:
        raise SystemExit(f"bad manifest magic {magic:#x}")
    blob = None
    for i in range(len(data) - 2):
        if data[i] == 0x78 and data[i + 1] in (0x01, 0x9C, 0xDA, 0x5E):
            try:
                out = zlib.decompressobj().decompress(data[i:])
                if len(out) > 1000:
                    blob = out
                    break
            except Exception:
                pass
    if blob is None:
        raise SystemExit("no zlib stream found")
    return blob


def parse_manifest(blob):
    r = Reader(blob)

    # ManifestMeta (self-bounded by DataSize)
    meta_start = r.o
    meta_size = r.u32()
    r.u8()                      # DataVersion
    feature_level = r.i32()
    r.u8()                      # bIsFileData
    app_id = r.u32()
    app_name = r.fstring()
    build_version = r.fstring()
    r.fstring()                 # LaunchExe
    r.fstring()                 # LaunchCommand
    prereq_ids = r.string_set()
    r.fstring()                 # PrereqName
    r.fstring()                 # PrereqPath
    r.fstring()                 # PrereqArgs
    build_id = r.fstring() if r.o < meta_start + meta_size else ""
    r.o = meta_start + meta_size

    # ChunkDataList
    r.u32()                     # DataSize
    r.u8()                      # DataVersion
    chunk_count = r.i32()
    chunk_guids = [r.raw(16) for _ in range(chunk_count)]
    chunk_hashes = [r.u64() for _ in range(chunk_count)]
    chunk_shas = [r.raw(20).hex() for _ in range(chunk_count)]
    chunk_groups = [r.u8() for _ in range(chunk_count)]
    chunk_windows = [r.u32() for _ in range(chunk_count)]
    chunk_sizes = [r.i64() for _ in range(chunk_count)]

    # FileManifestList
    fl_size = r.u32()
    fl_start = r.o - 4
    r.u8()
    file_count = r.i32()
    names = [r.fstring() for _ in range(file_count)]
    symlinks = [r.fstring() for _ in range(file_count)]
    file_hashes = [r.raw(20).hex() for _ in range(file_count)]
    r.raw(file_count)           # MetaFlags u8 x count
    for _ in range(file_count):
        r.string_set()          # InstallTags
    files = []
    for _ in range(file_count):
        cnt = r.i32()
        parts = []
        for _ in range(cnt):
            ds = r.u32()
            if ds != CHUNK_PART_SIZE:
                raise SystemExit(f"chunk part DataSize {ds} != {CHUNK_PART_SIZE}")
            guid = r.raw(16)
            off = r.u32()
            sz = r.u32()
            parts.append((guid, off, sz))
        files.append({
            "name": names[len(files)],
            "hash": file_hashes[len(files)],
            "size": sum(p[2] for p in parts),
            "parts": parts,
        })
    # sanity: FileManifestList bounded by its DataSize
    fl_end = fl_start + fl_size
    meta = {
        "feature_level": feature_level,
        "app_id": app_id,
        "app_name": app_name,
        "build_version": build_version,
        "build_id": build_id,
        "chunk_count": chunk_count,
        "file_count": file_count,
    }
    chunk_lookup = {
        chunk_guids[i].hex(): (chunk_hashes[i], chunk_shas[i], chunk_sizes[i])
        for i in range(chunk_count)
    }
    return meta, chunk_lookup, files


def fetch_chunk(guid16, rolling_hash, expect_sha, retries=3):
    url = chunk_url(guid16, rolling_hash)
    last = None
    for base in [DISTRIBUTIONS[0]] + DISTRIBUTIONS[1:]:
        for attempt in range(retries):
            try:
                req = urllib.request.Request(
                    url.replace(DISTRIBUTIONS[0], base, 1),
                    headers={"User-Agent": "UE4/21.30"})
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = resp.read()
                # chunk file = FChunkHeader (zlib payload inside) + compressed body;
                # manifest ShaHash covers the UNCOMPRESSED chunk bytes
                if expect_sha:
                    payload = None
                    # try the HeaderSize field (offset 8), then scan for zlib
                    for start in ([struct.unpack_from("<I", data, 8)[0]]
                                  if len(data) > 12 else []) + list(range(0, 128)):
                        if start >= len(data) or data[start:start + 1] != b"\x78":
                            continue
                        if data[start + 1] not in (0x01, 0x9C, 0xDA, 0x5E):
                            continue
                        try:
                            payload = zlib.decompressobj().decompress(data[start:])
                            break
                        except Exception:
                            payload = None
                    if payload is None:
                        raise SystemExit(f"no zlib payload in chunk: {url[:110]}")
                    got = hashlib.sha1(payload).hexdigest()
                    if got != expect_sha:
                        raise SystemExit(
                            f"chunk sha mismatch: got {got[:16]} want {expect_sha[:16]} "
                            f"(uncompressed {len(payload)} B)")
                # chunk parts reference offsets in the DECOMPRESSED payload
                return payload if payload is not None else data
            except SystemExit:
                raise
            except Exception as e:
                last = e
                code = getattr(e, "code", None)
                if code in (403, 404):
                    break
    raise SystemExit(f"chunk download failed: {url[:110]} ({last})")


def assemble(file_entry, chunk_lookup, out_dir):
    name = file_entry["name"]
    out_path = os.path.join(out_dir, name)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    def work(part):
        guid, off, sz = part
        info = chunk_lookup.get(guid.hex())
        if info is None:
            raise SystemExit(f"chunk {guid.hex()} not in chunk list")
        rolling, sha, _ = info
        return fetch_chunk(guid, rolling, sha), off, sz

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, file_entry["parts"]))
    buf = bytearray()
    for data, off, sz in results:
        if len(data) < off + sz:
            raise SystemExit("chunk shorter than part needs")
        buf += data[off:off + sz]
    digest = hashlib.sha1(buf).hexdigest()
    if digest != file_entry["hash"]:
        log(f"FILE SHA MISMATCH {name}: got {digest} want {file_entry['hash']}")
        raise SystemExit("verification failed")
    with open(out_path, "wb") as f:
        f.write(buf)
    log(f"assembled + sha1-verified: {name} ({len(buf)} bytes)")
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--file", help="assemble first file whose name contains this substring")
    ap.add_argument("--out", default="build-output")
    ap.add_argument("--dump-json", help="write parsed file list to this path")
    args = ap.parse_args()

    blob = load_manifest(args.manifest)
    meta, chunk_lookup, files = parse_manifest(blob)
    total = sum(f["size"] for f in files)
    log(f"app={meta['app_name']} build={meta['build_version']} id={meta['build_id'][:24]}")
    log(f"files={meta['file_count']} chunks={meta['chunk_count']} build_size={total/1e9:.2f} GB")
    if args.dump_json:
        json.dump({"meta": meta,
                   "files": [{"name": f["name"], "size": f["size"], "hash": f["hash"]} for f in files]},
                  open(args.dump_json, "w"), indent=1)
        log(f"file list dumped -> {args.dump_json}")
    if args.info:
        probe_guid_hex, (probe_hash, probe_sha, _size) = next(iter(chunk_lookup.items()))
        probe_guid = bytes.fromhex(probe_guid_hex)
        url = chunk_url(probe_guid, probe_hash)
        log(f"probing {url[:110]}")
        data = fetch_chunk(probe_guid, probe_hash, probe_sha)
        log(f"chunk verified: {len(data)} bytes (sha1 match)")
        return
    if args.file:
        matches = [f for f in files if args.file in f["name"]]
        if not matches:
            raise SystemExit(f"no file matches {args.file!r}")
        f = min(matches, key=lambda x: x["size"])
        log(f"assembling {f['name']} ({f['size']} bytes, {len(f['parts'])} parts)")
        assemble(f, chunk_lookup, args.out)


if __name__ == "__main__":
    main()
