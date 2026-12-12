#!/usr/bin/env python3
"""Check that Google Drive folders (or files) open for someone who isn't signed in.

Usage:
  python3 scripts/check_shared.py <folder_id or link> [...]

OK          the page loads without a sign-in redirect (prints its title)
NOT SHARED  Drive sends a stranger to sign-in: the share step isn't done yet
NO ANSWER   the request failed (offline, timeout); try again
Exit codes: 0 all shared, 1 at least one not shared or unanswered, 2 usage problem.
"""
from __future__ import annotations

import re
import subprocess
import sys

ID = re.compile(r"(?:/folders/|/file/d/|[?&]id=)([A-Za-z0-9_-]{10,})|^([A-Za-z0-9_-]{10,})$")


def to_url(arg: str) -> str | None:
    """A folder or file link, or a bare id (treated as a folder)."""
    m = ID.search(arg.strip())
    if not m:
        return None
    if m.group(2):
        return f"https://drive.google.com/drive/folders/{m.group(2)}"
    kind = "file/d" if "/file/d/" in arg else "drive/folders"
    return f"https://drive.google.com/{kind}/{m.group(1)}"


def verdict(output: str) -> tuple[str, str]:
    """('OK' | 'NOT SHARED' | 'NO ANSWER', title) from curl's body plus its last line '<code> <final url>'."""
    if "\n" not in output:
        return "NO ANSWER", ""
    body, last = output.rsplit("\n", 1)
    code, _, url = last.partition(" ")
    if not code.isdigit() or code == "000":
        return "NO ANSWER", ""
    title = re.search(r"<title>(.*?)</title>", body, re.S)
    title = title.group(1).replace(" - Google Drive", "").strip() if title else "?"
    if code == "200" and "accounts.google.com" not in url:
        return "OK", title
    return "NOT SHARED", ""


def check(url: str) -> tuple[str, str]:
    r = subprocess.run(
        ["curl", "-s", "-L", "-m", "30", "-A", "Mozilla/5.0", "-w", "\n%{http_code} %{url_effective}", url],
        capture_output=True, text=True,
    )
    return verdict(r.stdout)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    bad = 0
    for arg in argv:
        url = to_url(arg)
        if not url:
            print(f"{arg}: not a Drive id or link")
            bad += 1
            continue
        status, title = check(url)
        bad += status != "OK"
        print(f"{arg}: {status} {title}".rstrip())
    print("all shared" if not bad else f"{bad} not shared or not checked")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
