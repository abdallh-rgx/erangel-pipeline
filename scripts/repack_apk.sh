#!/usr/bin/env bash
# Repack the 21.30 APK with the test pak injected next to the game's own paks,
# then sign it with a freshly generated debug key (self-signed is fine for
# adb install on emulator/device).
set -euo pipefail

APK_IN="${1:?input apk}"
PAK_FILE="${2:?test pak}"
APK_OUT="${3:-Fortnite-21.30-erangel-test.apk}"
BUILD_TOOLS="${BUILD_TOOLS:?path to android build-tools}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "[REPACK] extracting $(du -h "$APK_IN" | cut -f1) ..."
unzip -q -o "$APK_IN" -d "$WORK/apk"

PAKDIR="$(dirname "$(find "$WORK/apk" -name '*.pak' | head -1)")"
if [ -z "$PAKDIR" ]; then
  echo "[REPACK] ERROR: no .pak directory found inside APK"
  exit 1
fi
echo "[REPACK] pak directory: $PAKDIR"
SIGS="$(find "$PAKDIR" -maxdepth 1 -name '*.sig' | head -1 || true)"
if [ -n "${SIGS:-}" ]; then
  SZ=$(stat -c%s "$SIGS")
  echo "[REPACK] game sig sample size: $SZ — creating matching zero-filled sig"
  python3 -c "open('$PAKDIR/erangel_test.sig','wb').write(bytes($SZ))"
else
  echo "[REPACK] game paks carry no .sig files — injecting pak without sig"
fi

cp "$PAK_FILE" "$PAKDIR/erangel_test.pak"
echo "[REPACK] injected:" && ls -la "$PAKDIR" | tail -5

echo "[REPACK] rezipping ..."
(cd "$WORK/apk" && zip -q -r -X "$WORK/repacked.apk" .)

echo "[REPACK] zipalign ..."
"$BUILD_TOOLS/zipalign" -f -p 4 "$WORK/repacked.apk" "$WORK/aligned.apk"

echo "[REPACK] generating debug keystore + signing ..."
KEYSTORE="$WORK/debug.keystore"
keytool -genkeypair -v -keystore "$KEYSTORE" -alias androiddebugkey \
  -storepass android -keypass android -keyalg RSA -keysize 2048 \
  -validity 10000 -dname "CN=Android Debug,O=Android,C=US" > /dev/null 2>&1
"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android \
  --out "$APK_OUT" "$WORK/aligned.apk"

"$BUILD_TOOLS/apksigner" verify "$APK_OUT" && echo "[REPACK] signature OK"
ls -la "$APK_OUT"
sha256sum "$APK_OUT"
