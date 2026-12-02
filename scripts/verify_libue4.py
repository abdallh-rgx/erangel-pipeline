#!/usr/bin/env python3
"""Static verification of the 21.30 Android build against Midnight's expectations.

1. The build-identity string the hook scans libUE4.so for
   ("++Fortnite+Release-21.30", ASCII + UTF-16LE) must be present.
2. The offsets.txt values (ProcessRequest=0x089F02F0, SetURL=0x089EDCF8)
   must map into mapped executable segments of libUE4.so and point at
   plausible AArch64 function prologues (not zeros, not data).

Prints VERIFY PASS/FAIL lines; exits non-zero on any FAIL.
"""
import struct
import sys
import zipfile

SO_MEMBER = "lib/arm64-v8a/libUE4.so"
BUILD_STRING = b"++Fortnite+Release-21.30-CL-21088273"
OFFSET_PR = 0x089F02F0
OFFSET_SETURL = 0x089EDCF8

failures = 0


def log(msg):
    print(f"[VERIFY] {msg}", flush=True)


def fail(msg):
    global failures
    failures += 1
    print(f"[VERIFY] FAIL: {msg}", flush=True)


def pass_(msg):
    print(f"[VERIFY] PASS: {msg}", flush=True)


def segments(so_bytes):
    """Yield (vaddr_start, vaddr_end, file_off, flags) for ELF program headers."""
    assert so_bytes[:4] == b"\x7fELF", "not an ELF"
    e_phoff = struct.unpack_from("<Q", so_bytes, 0x20)[0]
    e_phentsize = struct.unpack_from("<H", so_bytes, 0x36)[0]
    e_phnum = struct.unpack_from("<H", so_bytes, 0x38)[0]
    segs = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", so_bytes, off)
        p_offset, p_vaddr, _, p_filesz, p_memsz = struct.unpack_from("<QQQQQ", so_bytes, off + 8)
        if p_type == 1:  # PT_LOAD
            segs.append((p_vaddr, p_vaddr + p_memsz, p_offset, p_flags, p_filesz))
    return segs


def va_to_file_off(segs, va):
    for vaddr, vend, foff, flags, filesz in segs:
        if vaddr <= va < vend:
            delta = va - vaddr
            if delta < filesz:
                return foff + delta, flags
            return None, flags
    return None, 0


def main(apk_path):
    with zipfile.ZipFile(apk_path) as z:
        names = z.namelist()
        if SO_MEMBER not in names:
            fail(f"{SO_MEMBER} missing from APK")
            sys.exit(1)
        so = z.read(SO_MEMBER)
        log(f"libUE4.so extracted: {len(so)} bytes")
        pak_names = [n for n in names if n.lower().endswith(".pak")]
        sig_names = [n for n in names if n.lower().endswith(".sig")]
        log(f"pak files inside APK: {len(pak_names)}; sig files: {len(sig_names)}")
        if pak_names:
            log("pak sample: " + ", ".join(pak_names[:4]))
            dirs = sorted({n.rsplit("/", 1)[0] for n in pak_names})
            log("pak directory: " + "; ".join(dirs))
        else:
            log("WARNING: no .pak files in APK root listing — OBB/paks elsewhere")

    # 1) build identity scan (mirrors hooks.cpp ContainsVersionString)
    hit_ascii = so.find(BUILD_STRING)
    hit_utf16 = so.find(BUILD_STRING.decode().encode("utf-16-le"))
    if hit_ascii >= 0 or hit_utf16 >= 0:
        pass_(f"build string present (ascii@{hex(hit_ascii) if hit_ascii>=0 else '-'} "
               f"utf16@{hex(hit_utf16) if hit_utf16>=0 else '-'})")
    else:
        fail("build string ++Fortnite+Release-21.30-CL-21088273 NOT found in libUE4.so — "
             "midnight would refuse to install hooks on this APK")

    # 2) offset plausibility
    segs = segments(so)
    exec_segs = [s for s in segs if s[3] & 1]
    log(f"PT_LOAD segments: {len(segs)} (executable: {len(exec_segs)})")
    for label, va in (("ProcessRequest", OFFSET_PR), ("SetURL", OFFSET_SETURL)):
        foff, flags = va_to_file_off(segs, va)
        if foff is None or not (flags & 1):
            fail(f"{label} VA {hex(va)} is not inside a mapped executable segment")
            continue
        window = so[foff:foff + 16]
        nonzero = any(window)
        # AArch64 function prologues typically start with STP/X4? store-pair or PAC
        # instructions; 0x00000000 / 0xFFFFFFFF runs are data.
        plausible = nonzero and window[:4] not in (b"\x00\x00\x00\x00", b"\xff\xff\xff\xff")
        if plausible:
            pass_(f"{label} VA {hex(va)} -> file {hex(foff)} bytes={window.hex()} (executable, plausible prologue)")
        else:
            fail(f"{label} VA {hex(va)} -> file {hex(foff)} looks like data: {window.hex()}")

    log(f"RESULT: {'PASS' if failures == 0 else 'FAIL'} ({failures} failures)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(sys.argv[1])
