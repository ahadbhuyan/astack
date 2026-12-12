#!/usr/bin/env python3
"""Turn a list of emails into Gmail compose links and a one-page send queue.

Usage:
  python3 compose_links.py emails.json send_queue.html [--account you@gmail.com]

emails.json: [{"name": "...", "to": "...", "subject": "...", "body": "..."}, ...]

Adds "url" (a Gmail compose link) to each entry, saves emails.json again, and writes
send_queue.html: one row per email with an "Open email in Gmail" link. The user opens each
one, checks it, and schedules the send. Nothing is ever sent from here.

Before writing anything it checks every email and stops on a missing field. It warns, without
stopping, when a body has no opt-out line or names a weekday (a scheduled send can land on a
different day in the recipient's time zone).
Exit codes: 0 written, 2 a problem with emails.json.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from html import escape
from pathlib import Path

REQUIRED = ("to", "subject", "body")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
WEEKDAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|tonight)\b", re.I)
OPT_OUT = re.compile(r"\b(delete|unsubscribe|opt[- ]?out|remove you)\b", re.I)


def check(emails) -> tuple[list[str], list[str]]:
    """(errors, warnings) for a list of email dicts."""
    errors, warnings = [], []
    if not isinstance(emails, list) or not emails:
        return ["emails.json must be a non-empty list of {name, to, subject, body}"], []
    seen = set()
    for i, e in enumerate(emails, 1):
        label = f"email {i} ({e.get('to', '?')})" if isinstance(e, dict) else f"email {i}"
        if not isinstance(e, dict):
            errors.append(f"{label}: not an object")
            continue
        for key in REQUIRED:
            if not str(e.get(key, "")).strip():
                errors.append(f"{label}: missing '{key}'")
        to = str(e.get("to", "")).strip()
        if to and not EMAIL.match(to):
            errors.append(f"{label}: '{to}' doesn't look like an email address")
        if to.lower() in seen:
            warnings.append(f"{label}: the same address appears twice")
        seen.add(to.lower())
        body = str(e.get("body", ""))
        if body and not OPT_OUT.search(body):
            warnings.append(f"{label}: no opt-out line (e.g. Reply \"delete\" and I'll erase your address)")
        if WEEKDAY.search(body) or WEEKDAY.search(str(e.get("subject", ""))):
            warnings.append(f"{label}: names a day ('{WEEKDAY.search(body + ' ' + str(e.get('subject', ''))).group(0)}'); it may land on another day for them")
    return errors, warnings


def compose_url(e: dict, account: str = "") -> str:
    q = urllib.parse.urlencode({"to": e["to"], "su": e["subject"], "body": e["body"]}, quote_via=urllib.parse.quote)
    auth = f"&authuser={urllib.parse.quote(account)}" if account else ""
    return f"https://mail.google.com/mail/?view=cm&fs=1{auth}&{q}"


def queue_page(emails: list[dict]) -> str:
    rows = "".join(
        f"<tr><td><b>{escape(e.get('name') or e['to'])}</b><br><small>{escape(e['to'])}</small></td>"
        f"<td>{escape(e['subject'])}</td>"
        f"<td><a href=\"{escape(e['url'])}\" target=\"_blank\" rel=\"noopener\">Open email in Gmail</a></td></tr>"
        for e in emails
    )
    return (
        "<!doctype html><meta charset=utf-8><title>Send queue</title>"
        "<style>body{font:15px system-ui;max-width:900px;margin:24px auto;padding:0 16px}"
        "td{padding:8px;border-bottom:1px solid #ddd;vertical-align:top}</style>"
        f"<h1>Send queue: {len(emails)} emails</h1><ol><li>Click <b>Open email in Gmail</b> and check the text.</li>"
        "<li>Click the arrow next to Send, then <b>Schedule send</b>, and pick a weekday time.</li>"
        "<li>Keep the tab open until Gmail says <b>Send scheduled</b>.</li></ol>"
        f"<table>{rows}</table>"
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("emails_json")
    ap.add_argument("out_html")
    ap.add_argument("--account", default="", help="the Gmail address to send from, if you're signed in to several")
    a = ap.parse_args(argv)

    src = Path(a.emails_json)
    try:
        emails = json.loads(src.read_text())
    except (OSError, json.JSONDecodeError) as err:
        print(f"Can't read {src}: {err}", file=sys.stderr)
        return 2
    errors, warnings = check(emails)
    for w in warnings:
        print(f"warning: {w}")
    if errors:
        print("\n".join(f"error: {e}" for e in errors), file=sys.stderr)
        print("Nothing written. Fix emails.json and run again.", file=sys.stderr)
        return 2

    for e in emails:
        e["url"] = compose_url(e, a.account)
    src.write_text(json.dumps(emails, indent=1, ensure_ascii=False))
    Path(a.out_html).write_text(queue_page(emails))
    print(f"{len(emails)} links -> {src} | page -> {a.out_html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
