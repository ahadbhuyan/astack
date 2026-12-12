#!/usr/bin/env python3
"""purchase_log: keep purchases.csv up to date and show what was spent.

Usage:
  purchase_log.py add --task "desk lamp" --item "IKEA FORSÅ" --id ikea-forsa --price 24.99 --shop ikea.com
                                   log an item put in a cart on another shop (Amazon adds log themselves)
  purchase_log.py status B07PLSDPYN bought      mark the latest open row for this item: bought / skipped / returned
  purchase_log.py month                         this month's rows and totals per status
  purchase_log.py month 2026-10                 another month

Statuses: in_cart (waiting for you to press Buy), bought (seen in an order confirmation), skipped, returned.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CUR, SITE, log_add, log_rows, log_write  # noqa: E402

STATUSES = ("in_cart", "bought", "skipped", "returned")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_add = sub.add_parser("add")
    a_add.add_argument("--task", required=True)
    a_add.add_argument("--item", required=True)
    a_add.add_argument("--id", required=True, help="ASIN, or a short id for other shops")
    a_add.add_argument("--price", type=float, required=True)
    a_add.add_argument("--shop", default=SITE)
    a_st = sub.add_parser("status")
    a_st.add_argument("id")
    a_st.add_argument("status", choices=STATUSES[1:])
    a_m = sub.add_parser("month")
    a_m.add_argument("month", nargs="?", default=dt.date.today().strftime("%Y-%m"))
    a = ap.parse_args(argv)

    if a.cmd == "add":
        item = a.item if a.shop == SITE else f"{a.item} [{a.shop}]"
        log_add(a.task, item, a.id, a.price)
        print(f"Logged in_cart: {item} {CUR}{a.price:.2f}")
        return 0

    rows = log_rows()
    if a.cmd == "status":
        open_rows = [r for r in rows if r["id"] == a.id and r["status"] in ("in_cart", "add_unconfirmed")]
        if not open_rows:
            print(f"No open (in_cart) row for {a.id}.")
            return 1
        open_rows[-1]["status"] = a.status
        log_write(rows)
        print(f"{a.id}: {a.status}  ({open_rows[-1]['item'][:60]})")
        return 0

    month = [r for r in rows if r["date"].startswith(a.month)]
    if not month:
        print(f"Nothing logged in {a.month}.")
        return 0
    totals: dict[str, float] = {}
    for r in month:
        price = float(r.get("price") or r.get("price_eur") or 0)  # price_eur: logs from before v0.1
        totals[r["status"]] = totals.get(r["status"], 0) + price
        print(f"{r['date']}  {r['status']:<9}  {CUR}{price:>7.2f}  {r['item'][:60]}  ({r['task']})")
    print("Totals: " + ", ".join(f"{k} {CUR}{v:.2f}" for k, v in sorted(totals.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
