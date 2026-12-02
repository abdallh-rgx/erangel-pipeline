#!/usr/bin/env bash
# Build the Erangel mount-recognition test pak with repak.
# Content: one dummy asset entry under /FortniteGame/Content/ErangelPakTest/
# The engine logs every pak it mounts regardless of content — logcat will show
# "Mounting pak" with our filename the moment this works.
set -euo pipefail

VERSION="${1:?pak version arg required (e.g. 11)}"
SEED="${2:-}"      # optional path hash seed (dec or hex, v10+)
OUT_PAK="${3:-erangel_test.pak}"

WORK="$(mktemp -d)"
mkdir -p "$WORK/FortniteGame/Content/ErangelPakTest"

# deterministic 512-byte placeholder "asset" — never referenced by the game,
# present only so the mount is observable
python3 - "$WORK/FortniteGame/Content/ErangelPakTest/TestMount.uasset" << 'EOF'
import sys, hashlib, struct
name = sys.argv[1]
payload = b"ERANGEL-PAK-MOUNT-TEST-21.30 " * 15  # 480 B
payload += hashlib.sha1(payload).digest()          # +20 B = 500 B
payload += struct.pack("<I", 0x21D30)              # marker
open(name, "wb").write(payload)
print("wrote", name, len(payload), "bytes")
EOF

ARGS=(--version "$VERSION")
if [ -n "$SEED" ]; then
  ARGS+=(--path-hash-seed "$SEED")
fi

echo "[PAK] repak pack ${ARGS[*]} $WORK $OUT_PAK"
repak pack "${ARGS[@]}" "$WORK" "$OUT_PAK"

echo "[PAK] verify by listing back:"
repak list "$OUT_PAK"

ls -la "$OUT_PAK"
rm -rf "$WORK"
