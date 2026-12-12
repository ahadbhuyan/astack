"""Shared helpers for the shopping tools: run a script in the Aside browser, parse Dutch-style
numbers, and keep the purchase log."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

# Your purchase log lives in a work folder in the project you run from, never inside the skill:
# ./buy/ by default, or wherever BUY_DIR points.
ROOT = Path(os.environ.get("BUY_DIR") or Path.cwd() / "buy").expanduser().resolve()
TMP = ROOT / ".tmp"
LOG = ROOT / "purchases.csv"
# Which Amazon store to use. Built and tested on amazon.nl; other EU stores share most of the page layout.
SITE = os.environ.get("AMAZON_SITE", "amazon.nl").strip().removeprefix("www.")
AMAZON = f"https://www.{SITE}"

# The store's currency, for display and the log. BUY_CURRENCY overrides it (e.g. "CHF ").
_CURRENCIES = {".co.uk": "£", ".com": "$", ".ca": "$", ".com.au": "$", ".com.mx": "$", ".co.jp": "¥",
               ".in": "₹", ".se": "kr ", ".pl": "zł ", ".com.br": "R$", ".com.tr": "₺", ".ae": "AED ", ".sa": "SAR "}
CUR = os.environ.get("BUY_CURRENCY") or next((c for end, c in sorted(_CURRENCIES.items(), key=lambda kv: -len(kv[0]))
                                              if SITE.endswith(end)), "€")


def money(x: float | None) -> str:
    return "?" if x is None else f"{CUR}{x:.2f}"
LOG_FIELDS = ["date", "task", "item", "id", "price", "status"]


class AsideError(RuntimeError):
    pass


def aside_bin() -> str | None:
    local = Path.home() / ".local/bin/aside"
    return shutil.which("aside") or (str(local) if local.exists() else None)


def run_js(script: str, args: dict, marker: str = "OUT_JSON", timeout: int = 150, **parts: str) -> dict:
    """Run one Aside script and return the JSON it printed after `MARKER=`.

    `__ARGS__` in the script becomes the args as JSON; any `__NAME__` becomes parts["name"]."""
    exe = aside_bin()
    if not exe:
        raise AsideError("Aside not found. Open the Aside app and rerun.")
    js = script.replace("__ARGS__", json.dumps(args))
    for name, text in parts.items():
        js = js.replace(f"__{name.upper()}__", text)
    p = subprocess.run([exe, "repl", js], capture_output=True, text=True, timeout=timeout)
    m = re.search(rf"^{marker}=(.*)$", p.stdout, re.M)
    if not m or "GSTACK_STEP_OK" not in p.stdout:
        tail = " | ".join((p.stdout + p.stderr).strip().splitlines()[-3:])
        raise AsideError("Browser script failed: " + re.sub(r"\x1b\[[0-9;]*m", "", tail))
    return json.loads(m.group(1))


def parse_eur(s: str | None) -> float | None:
    """'€ 12,99' -> 12.99, '1.299,00 €' -> 1299.0, '€1,299.00' -> 1299.0, '$5.74' -> 5.74, '€ 1.299' -> 1299.0.
    Any currency symbol is ignored, so it reads $, £ and € prices alike.

    The page language decides the separators (Aside shows Amazon.nl in English), so the last
    separator followed by 1-2 digits is the decimal point and every other one groups thousands."""
    t = re.sub(r"[^\d,.]", "", s or "")
    if not t:
        return None
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        t = t.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in t:
        t = t.replace(",", ".") if re.search(r",\d{1,2}$", t) else t.replace(",", "")
    elif re.search(r"\.\d{3}$", t):
        t = t.replace(".", "")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def parse_rating(s: str | None) -> float | None:
    """'4,5 van 5 sterren' or '4.5 out of 5 stars' -> 4.5."""
    m = re.search(r"\d+(?:[.,]\d)?", s or "")
    return float(m.group(0).replace(",", ".")) if m else None


def parse_count(s: str | None) -> int | None:
    """'(1.234)' -> 1234, '1,2K' -> 1200, '2K' -> 2000, '87 beoordelingen' -> 87."""
    m = re.search(r"(\d[\d.,]*)\s*([KkM]?)", s or "")
    if not m:
        return None
    num, suf = m.groups()
    if suf:
        return int(float(num.replace(",", ".")) * {"k": 1e3, "K": 1e3, "M": 1e6}[suf])
    return int(re.sub(r"[.,]", "", num))


def signed_in(greeting: str | None) -> bool | None:
    """Amazon's top-right greeting: 'Hallo, inloggen' / 'Hello, sign in' means signed out."""
    if not greeting:
        return None
    return not re.search(r"inloggen|sign in|anmelden", greeting, re.I)


def log_add(task: str, item: str, asin: str, price: float | None, status: str = "in_cart") -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists() or LOG.stat().st_size == 0
    with LOG.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": dt.date.today().isoformat(), "task": task, "item": item[:120],
                    "id": asin, "price": "" if price is None else f"{price:.2f}", "status": status})


def log_rows() -> list[dict]:
    if not LOG.exists():
        return []
    with LOG.open(newline="") as f:
        return list(csv.DictReader(f))


def log_write(rows: list[dict]) -> None:
    with LOG.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        w.writeheader()
        w.writerows(rows)
