#!/usr/bin/env python3
"""Fetch the Fortnite 21.30.0 Android APK from Uptodown.

Strategy: scrape the versions listing, locate the 21.30 entry, resolve the
final dw.uptodown.com download link, stream the APK to disk with progress.

Prints clearly tagged lines so CI logs are easy to grep:
  [FETCH] <message>
"""
import re
import sys
import time
import urllib.request

BASE = "https://fortnite.en.uptodown.com"
VERSION_TARGET = "21.30"
OUT = sys.argv[1] if len(sys.argv) > 1 else "Fortnite-21.30.0.apk"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(msg):
    print(f"[FETCH] {msg}", flush=True)


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def find_version_page():
    html = get(f"{BASE}/android/versions").decode("utf-8", "replace")
    log(f"versions page: {len(html)} bytes")

    # Collect every candidate link on the versions page.
    hrefs = re.findall(r'href="([^"]+)"', html)
    hits = []
    for h in hrefs:
        tail = h.rsplit("/", 1)[-1]
        norm = tail.lower().replace("-", ".")
        if re.search(r'(^|[^0-9])21\.30([^0-9]|$)', norm):
            hits.append(h)
    if hits:
        log(f"candidate links: {hits[:5]}")
        return hits[0]

    # Fallback: try the canonical slug formats directly.
    for slug in (f"fortnite-{VERSION_TARGET.replace('.', '-')}-0",
                 f"fortnite-{VERSION_TARGET.replace('.', '-')}"):
        url = f"{BASE}/android/version/{slug}"
        try:
            get(url, timeout=30)
            log(f"direct slug works: {url}")
            return url
        except Exception as e:
            log(f"slug miss {url}: {e}")
    raise SystemExit("ERROR: 21.30 version page not found on uptodown")


def resolve_download_link(page_url):
    html = get(page_url).decode("utf-8", "replace")
    log(f"version page: {len(html)} bytes, url={page_url}")

    # 1) direct dw links embedded in the page
    m = re.findall(r'https://dw\.uptodown\.com[^"\'\s>]+', html)
    if m:
        log(f"embedded dw link: {m[0][:120]}")
        return m[0]

    # 2) POST-style download endpoint used by uptodown pages
    m2 = re.search(r'(https://[^"\']+\.en\.uptodown\.com/android/app/[^"\']+?/download[^"\']*)', html)
    if m2:
        log(f"download endpoint: {m2.group(1)}")
        return m2.group(1)

    # 3) save the page head for CI debugging
    log("PAGE_HEAD_BEGIN")
    print(html[:3000], flush=True)
    log("PAGE_HEAD_END")
    raise SystemExit("ERROR: no download link found on version page")


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    started = time.time()
    total = 0
    with urllib.request.urlopen(req, timeout=300) as r, open(OUT, "wb") as f:
        cd = r.headers.get("Content-Length")
        log(f"download start: content-length={cd} type={r.headers.get('Content-Type')}")
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
            if total % (200 * 1024 * 1024) < 1024 * 1024:
                rate = total / max(1, time.time() - started) / 1e6
                log(f"progress: {total/1e6:.0f} MB ({rate:.0f} MB/s)")
    secs = time.time() - started
    log(f"download done: {total} bytes in {secs:.0f}s -> {OUT}")
    if total < 100 * 1024 * 1024:
        raise SystemExit(f"ERROR: file too small ({total} bytes) — not a Fortnite APK")
    return total


if __name__ == "__main__":
    page = find_version_page()
    link = resolve_download_link(page)
    download(link)
    log("OK")
