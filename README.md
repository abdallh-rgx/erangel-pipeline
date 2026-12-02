# erangel-pipeline

CI pipeline (GitHub Actions) that builds and verifies the full 21.30 standalone chain:

**Voltronite backend (21.30 manifest) → Fortnite 21.30.0 APK → Midnight hook (21.30 offsets) → test PAK → patched+signed APK artifact**

## What the `verify` workflow does, step by step

1. Clones the two forks: [Voltronite](https://github.com/abdallh-rgx/Voltronite) (backend, serves the real `++Fortnite+Release-21.30-CL-21088273-Android` manifest) and [Midnight](https://github.com/abdallh-rgx/Midnight) (client hook, non-EOS FCurl redirect with 21.30.0-21088273 offsets).
2. Runs Voltronite locally (Bun) and smoke-tests the exact endpoints the client hits through Midnight's redirect (`/launcher/api/public/assets/Android/...`, the 21.30 manifest, lightswitch).
3. Downloads the Fortnite 21.30.0 Android APK (Uptodown).
4. **Static verification** of the APK's `libUE4.so`:
   - build-identity string `++Fortnite+Release-21.30-CL-21088273` present (ASCII + UTF-16LE) — this is the exact check Midnight performs before installing hooks;
   - `ProcessRequest=0x089F02F0` / `SetURL=0x089EDCF8` map into executable ELF segments and point at plausible AArch64 prologues.
5. Reads the game's own pak footer to get the **exact pak version + path-hash seed** (no guessing).
6. Builds Midnight (`libmidnight.so`, NDK r25c — same as the repo CI) with `BACKEND_URL=http://127.0.0.1:3551` and the APK's real package name.
7. Builds `erangel_test.pak` with [repak](https://github.com/trumank/repak) using the detected parameters — one dummy asset under `/FortniteGame/Content/ErangelPakTest/` so the mount is observable in logcat (`Mounting pak`).
8. Repacks the APK with the test pak injected next to the game's paks (+ matching-size `.sig` when the game paks carry one), zipalign + debug-signs it.
9. Uploads everything as artifacts: patched APK, test pak, libmidnight.so, full logs.

The `boot-test` workflow (manual, experimental) tries the real boot on the arm64 hosted runner with an arm64 emulator and collects logcat evidence.

## Milestones

| Milestone | Status |
|---|---|
| Backend serves real 21.30 manifest (byte-exact) | done |
| Midnight targets 21.30 (offsets + build string) and compiles | done (repo CI green) |
| APK fetched + statically verified in CI | in CI |
| Test pak built with game-matched params | in CI |
| Patched+signed APK artifact | in CI |
| Game recognizes new pak (logcat `Mounting pak`) | pending — boot-test / device |
| Enter Erangel | pending (needs real map content + MountPak/sig path) |
