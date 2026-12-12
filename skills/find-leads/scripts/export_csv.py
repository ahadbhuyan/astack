"""Step 5, no Google account needed: add the final leads to leads.csv in the work folder.

Usage:
  python scripts/export_csv.py             # append new leads to find-leads/leads.csv
  python scripts/export_csv.py --dry-run   # show what would be added

Same columns as the Google Sheet export (export_to_sheets.py), so you can import the CSV
into any spreadsheet later. A channel already in leads.csv is never added twice, and its
ID is remembered so the next scoring run skips it. Your own columns (Status, Date contacted,
Follow-up, Notes) are never overwritten: rows are only ever appended.
"""
from __future__ import annotations

import argparse
import csv

from export_to_sheets import LEAD_HEADERS, final_leads, review_notes, to_sheet_row, unreviewed_ids
from yt_api import REVIEWED_PATH, ROOT, RUN_SUMMARY_PATH, SHEET_IDS_PATH, VERIFY_PATH, read_json, write_json

CSV_PATH = ROOT / "leads.csv"


def existing_ids() -> set[str]:
    if not CSV_PATH.exists():
        return set()
    with open(CSV_PATH, newline="") as f:
        return {row.get("Channel ID", "") for row in csv.DictReader(f)} - {""}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be added, change nothing")
    args = parser.parse_args()

    have = existing_ids() | set(read_json(SHEET_IDS_PATH, []))
    added = [lead for lead in final_leads() if lead["channel_id"] not in have]
    unreviewed = unreviewed_ids(added, read_json(RUN_SUMMARY_PATH, {}).get("review"), set(read_json(REVIEWED_PATH, [])))
    notes = review_notes(added, read_json(VERIFY_PATH, {}), unreviewed)

    for lead in added[:10]:
        print(f"  {lead['niche']:8} {lead['score']:5.1f}  {lead['title']}")
    if len(added) > 10:
        print(f"  ... and {len(added) - 10} more")
    if args.dry_run:
        print(f"\nDry run: would add {len(added)} new leads to {CSV_PATH}")
        return

    new_file = not CSV_PATH.exists()
    with open(CSV_PATH, "a", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(LEAD_HEADERS)
        for lead in added:
            if lead["channel_id"] in notes:
                lead = dict(lead, notes=notes[lead["channel_id"]])
            writer.writerow(to_sheet_row(lead, LEAD_HEADERS))
    write_json(SHEET_IDS_PATH, sorted(have | {lead["channel_id"] for lead in added}))
    print(f"\nAdded {len(added)} new leads to {CSV_PATH}")


if __name__ == "__main__":
    main()
