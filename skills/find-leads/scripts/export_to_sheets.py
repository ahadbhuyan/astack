"""Step 5: append the final leads to the "YouTube Outreach Leads" Google Sheet.

Usage:
  python scripts/export_to_sheets.py --dry-run    # show what would be added; no Google sign-in needed
  python scripts/export_to_sheets.py              # append new leads + a Run log row
  python scripts/export_to_sheets.py --sync-ids   # refresh .tmp/sheet_channel_ids.json from the sheet
                                                # (run before scoring a repeat run, so no lead repeats)
  python scripts/export_to_sheets.py --note "PDF: <link>"     # add text to this run's Run log row
  python scripts/export_to_sheets.py --log-failure "enrich: quota"   # only log a failed run
  python scripts/export_to_sheets.py --days-since-last-run   # print days since the last run that added leads

The first real run opens a browser to sign in with Google, creates the sheet and
saves its ID to .env as LEADS_SHEET_ID. If a service account key is present
(service_account.json in the work folder, or GOOGLE_SERVICE_ACCOUNT_JSON on a server),
that robot login is used instead: it never expires and never opens a browser, but the
sheet must be shared with its email as Editor. Rows are written by header name,
so you can reorder columns or add your own. Status / Date contacted / Follow-up / Notes
belong to you and are never overwritten; only brand-new rows get a Notes hint when the
review flagged them or didn't run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date

from yt_api import (
    ENV_PATH,
    REVIEWED_PATH,
    ROOT,
    RUN_SUMMARY_PATH,
    SHEET_IDS_PATH,
    SHORTLIST_PATH,
    VERIFY_PATH,
    read_json,
    units_used_today,
    write_json,
)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]  # your own sign-in: only files this tool creates
SERVICE_ACCOUNT_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]  # robot login: sheets shared with it
CREDENTIALS_PATH = ROOT / "credentials.json"
TOKEN_PATH = ROOT / "token.json"
SERVICE_ACCOUNT_PATH = ROOT / "service_account.json"
SHEET_TITLE = "YouTube Outreach Leads"
LEADS_TAB, LOG_TAB = "Leads", "Run log"

# (header, key in shortlist rows). None marks your own tracking columns.
LEAD_COLUMNS = [
    ("Rank", "rank"),
    ("Niche", "niche"),
    ("Score", "score"),
    ("Channel", "title"),
    ("URL", "channel_url"),
    ("Subs", "subscribers"),
    ("Country", "country"),
    ("Long-form uploads (90d)", "longform_90d"),
    ("Last upload", "last_longform_date"),
    ("Median views", "median_views"),
    ("Views/sub", "views_per_sub"),
    ("Trend", "trend"),
    ("Email", "email"),
    ("Other contacts", "other_contacts"),
    ("Best contact route", "best_contact"),
    ("Replies to comments?", "creator_replies_label"),
    ("Editor credited?", "editor_credited"),
    ("Sponsors?", "sponsors"),
    ("Raw live VODs (90d)", "live_vods"),
    ("Log camera?", "log_camera"),
    ("Pitch angle", "pitch_angle"),
    ("Latest video", "latest_video_title"),
    ("Latest video URL", "latest_video_url"),
    ("Score breakdown", "score_breakdown"),
    ("Status", None),
    ("Date contacted", None),
    ("Follow-up", None),
    ("Notes", "notes"),  # yours; new rows only get a hint from the review
    ("Channel ID", "channel_id"),
    ("Date added", "date_added"),
]
LEAD_HEADERS = [h for h, _ in LEAD_COLUMNS]
STATUS_OPTIONS = ["Not contacted", "Contacted", "Followed up", "Replied", "Call booked", "Won", "Not interested", "No reply"]
LOG_HEADERS = ["Date", "Keywords searched", "Units used today", "Candidates found", "Passed filters", "Leads added", "Notes"]


def final_leads() -> list[dict]:
    shortlist = read_json(SHORTLIST_PATH)
    if not shortlist:
        sys.exit("No shortlist yet. Run scripts/score_channels.py first.")
    today = date.today().isoformat()
    return [dict(row, date_added=today) for rows in shortlist.values() for row in rows if row["in_final"]]


def unreviewed_ids(leads: list[dict], review: dict | None, reviewed: set[str]) -> set[str]:
    """Leads the automated review never saw. Empty when it finished, or when the review was
    done by hand (no 'review' entry in the run summary)."""
    if not review or review.get("status") == "done":
        return set()
    return {lead["channel_id"] for lead in leads} - reviewed


def review_notes(leads: list[dict], verify: dict[str, str], unreviewed: set[str]) -> dict[str, str]:
    """{channel id: Notes hint} for new rows the review flagged or didn't cover."""
    notes = {}
    for lead in leads:
        cid = lead["channel_id"]
        if cid in verify:
            notes[cid] = f"Verify: {verify[cid]}"
        elif cid in unreviewed:
            notes[cid] = "Unreviewed (automatic review didn't run): check before pitching"
    return notes


def last_run_date(log_rows: list[list[str]]) -> date | None:
    """Newest Run log date that added leads. Failed runs and runs that added nothing don't count."""
    dates = []
    for row in log_rows:
        cells = row + [""] * (7 - len(row))
        day, added, notes = cells[0], cells[5], cells[6]
        if added in ("", "0") or notes.startswith("FAILED"):
            continue
        try:
            dates.append(date.fromisoformat(day))
        except ValueError:
            continue
    return max(dates, default=None)


def to_sheet_row(lead: dict, header: list[str]) -> list:
    keys = dict(LEAD_COLUMNS)
    row = []
    for h in header:
        if h == "Status":
            row.append(STATUS_OPTIONS[0])
        elif keys.get(h):
            value = lead.get(keys[h])
            row.append("" if value is None else value)
        else:
            row.append("")
    return row


def col_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


# ---- Google auth + sheet setup ------------------------------------------------


def service_account_info() -> dict | None:
    """The robot login's key: GOOGLE_SERVICE_ACCOUNT_JSON (server) or service_account.json (work folder)."""
    raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        return json.loads(raw)
    if SERVICE_ACCOUNT_PATH.exists():
        return json.loads(SERVICE_ACCOUNT_PATH.read_text())
    return None


def get_credentials():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    info = service_account_info()
    if info:  # never expires, never opens a browser; Google tokens for apps in "Testing" last only 7 days
        from google.oauth2 import service_account

        return service_account.Credentials.from_service_account_info(info, scopes=SERVICE_ACCOUNT_SCOPES)

    if not CREDENTIALS_PATH.exists():
        sys.exit(
            "credentials.json is missing from the project folder. Create an OAuth client ID "
            "(Desktop app) in Google Cloud Console and download it there; see 'One-time setup' "
            "in the find-leads skill's workflow.md."
        )
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES) if TOKEN_PATH.exists() else None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # tokens for apps in "Testing" mode expire after 7 days; sign in again
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
        print("Opening your browser to sign in with Google...")
        creds = flow.run_local_server(port=0)
    TOKEN_PATH.write_text(creds.to_json())
    return creds


def init_tab(service, sheet_id: str, tab: str, gid: int, header: list[str]) -> None:
    service.spreadsheets().values().update(
        spreadsheetId=sheet_id, range=f"'{tab}'!A1", valueInputOption="RAW", body={"values": [header]}
    ).execute()
    requests = [
        {
            "repeatCell": {
                "range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                "fields": "userEnteredFormat.textFormat.bold",
            }
        },
        {
            "updateSheetProperties": {
                "properties": {"sheetId": gid, "gridProperties": {"frozenRowCount": 1}},
                "fields": "gridProperties.frozenRowCount",
            }
        },
    ]
    if tab == LEADS_TAB:
        requests.append({"setBasicFilter": {"filter": {"range": {"sheetId": gid}}}})
    service.spreadsheets().batchUpdate(spreadsheetId=sheet_id, body={"requests": requests}).execute()


def open_sheet(service) -> tuple[str, dict[str, int]]:
    """Spreadsheet ID and {tab title: sheetId}, creating the sheet or missing tabs as needed."""
    from dotenv import load_dotenv, set_key
    from googleapiclient.errors import HttpError

    load_dotenv(ENV_PATH)
    sheet_id = os.getenv("LEADS_SHEET_ID", "").strip()
    robot = service_account_info()
    if not sheet_id and robot:
        sys.exit("LEADS_SHEET_ID is empty. A service account can't create the sheet for you: set LEADS_SHEET_ID "
                 f"to your sheet's ID and share the sheet with {robot.get('client_email')} as Editor.")
    if not sheet_id:
        created = service.spreadsheets().create(
            body={"properties": {"title": SHEET_TITLE}, "sheets": [{"properties": {"title": LEADS_TAB}}]},
            fields="spreadsheetId",
        ).execute()
        sheet_id = created["spreadsheetId"]
        set_key(str(ENV_PATH), "LEADS_SHEET_ID", sheet_id)
        print(f"Created '{SHEET_TITLE}' and saved its ID to .env")
    try:
        meta = service.spreadsheets().get(spreadsheetId=sheet_id, fields="sheets.properties(sheetId,title)").execute()
    except HttpError as err:
        if robot:
            sys.exit(f"The service account can't open the sheet ({err.resp.status}). Open the sheet → Share → add "
                     f"{robot.get('client_email')} as Editor.")
        sys.exit(
            f"Can't open the sheet in LEADS_SHEET_ID ({err.resp.status}). If it was deleted, or credentials.json "
            "was replaced, clear LEADS_SHEET_ID in .env and re-run to create a fresh sheet."
        )
    tabs = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
    for tab, header in ((LEADS_TAB, LEAD_HEADERS), (LOG_TAB, LOG_HEADERS)):
        if tab not in tabs:
            added = service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id, body={"requests": [{"addSheet": {"properties": {"title": tab}}}]}
            ).execute()
            tabs[tab] = added["replies"][0]["addSheet"]["properties"]["sheetId"]
            init_tab(service, sheet_id, tab, tabs[tab], header)
        elif tab == LEADS_TAB and not read_header(service, sheet_id):
            init_tab(service, sheet_id, tab, tabs[tab], header)
    return sheet_id, tabs


def read_header(service, sheet_id: str) -> list[str]:
    resp = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"'{LEADS_TAB}'!1:1").execute()
    return (resp.get("values") or [[]])[0]


def existing_channel_ids(service, sheet_id: str, header: list[str]) -> set[str]:
    if "Channel ID" not in header:
        sys.exit("The Leads tab has no 'Channel ID' column; it's needed to avoid duplicates. Restore that header.")
    col = col_letter(header.index("Channel ID"))
    resp = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"'{LEADS_TAB}'!{col}2:{col}").execute()
    return {row[0] for row in resp.get("values", []) if row and row[0]}


# ---- main -------------------------------------------------------------------------


def append_log_row(service, sheet_id: str, row: list) -> None:
    service.spreadsheets().values().append(
        spreadsheetId=sheet_id,
        range=f"'{LOG_TAB}'!A1",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()


def run_log_row(added: list[dict], note: str = "") -> list:
    summary = read_json(RUN_SUMMARY_PATH, {})
    discover, enrich, score = summary.get("discover", {}), summary.get("enrich", {}), summary.get("score", {})
    niches = score.get("niches", {})
    by_niche = {}
    for lead in added:
        by_niche[lead["niche"]] = by_niche.get(lead["niche"], 0) + 1
    notes = [f"{n} short by {s['shortfall']}" for n, s in niches.items() if s.get("shortfall")]
    review = summary.get("review", {})
    excluded = review["excluded"] if "excluded" in review else score.get("excluded_in_review")
    if excluded:
        notes.append(f"{excluded} excluded in review")
    if not discover.get("complete", True) or not enrich.get("complete", True):
        notes.append("a step stopped early on quota")
    if note:
        notes.append(note)
    return [
        date.today().isoformat(),
        len(discover.get("keywords", [])),
        units_used_today(),  # the ledger; per-step counts reset when a step is re-run from cache
        discover.get("candidates", 0),
        sum(s.get("passed", 0) for s in niches.values()),
        " · ".join(f"{n} {c}" for n, c in by_niche.items()) or "0",
        "; ".join(notes),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print what would be added, without signing in")
    mode.add_argument("--sync-ids", action="store_true", help="only refresh the local list of channel IDs already in the sheet")
    mode.add_argument("--log-failure", metavar="TEXT", help="only add a Run log row saying this run failed, and why")
    mode.add_argument("--days-since-last-run", action="store_true",
                      help="print the days since the last run that added leads ('none' if there wasn't one)")
    parser.add_argument("--note", default="", metavar="TEXT", help="extra text for this run's Run log row")
    args = parser.parse_args()

    if args.dry_run:
        leads = final_leads()
        known = set(read_json(SHEET_IDS_PATH, []))
        new = [lead for lead in leads if lead["channel_id"] not in known]
        skipped = len(leads) - len(new)
        print(f"Would add {len(new)} leads" + (f" ({skipped} already in the sheet)." if skipped else "."))
        for lead in new[:5]:
            print(f"  [{lead['niche']}] #{lead['rank']} {lead['title']} ({lead['score']}) · {lead['email'] or lead['best_contact']}")
            print(f"      {lead['pitch_angle']}")
        return

    from googleapiclient.discovery import build

    service = build("sheets", "v4", credentials=get_credentials(), cache_discovery=False)
    sheet_id, tabs = open_sheet(service)

    if args.log_failure or args.days_since_last_run:
        if args.log_failure:
            append_log_row(service, sheet_id, [date.today().isoformat(), "", units_used_today(), "", "", "0",
                                               f"FAILED: {args.log_failure}"])
            print("Logged the failure in the Run log tab.")
            return
        resp = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=f"'{LOG_TAB}'!A2:G").execute()
        last = last_run_date(resp.get("values", []))
        print("none" if last is None else (date.today() - last).days)
        return

    header = read_header(service, sheet_id)
    existing = existing_channel_ids(service, sheet_id, header)

    if args.sync_ids:
        write_json(SHEET_IDS_PATH, sorted(existing))
        print(f"{len(existing)} channel IDs in the sheet → .tmp/sheet_channel_ids.json")
        return

    added = [lead for lead in final_leads() if lead["channel_id"] not in existing]
    unreviewed = unreviewed_ids(added, read_json(RUN_SUMMARY_PATH, {}).get("review"), set(read_json(REVIEWED_PATH, [])))
    notes = review_notes(added, read_json(VERIFY_PATH, {}), unreviewed)
    for lead in added:
        lead["notes"] = notes.get(lead["channel_id"], "")
    if added:
        resp = service.spreadsheets().values().append(
            spreadsheetId=sheet_id,
            range=f"'{LEADS_TAB}'!A1",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": [to_sheet_row(lead, header) for lead in added]},
        ).execute()
        first, last = map(int, re.search(r"(\d+):[A-Z]+(\d+)$", resp["updates"]["updatedRange"]).groups())
        if "Status" in header:
            status_col = header.index("Status")
            rule = {
                "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in STATUS_OPTIONS]},
                "showCustomUi": True,
                "strict": False,
            }
            grid = {"sheetId": tabs[LEADS_TAB], "startRowIndex": first - 1, "endRowIndex": last,
                    "startColumnIndex": status_col, "endColumnIndex": status_col + 1}
            service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id, body={"requests": [{"setDataValidation": {"range": grid, "rule": rule}}]}
            ).execute()

    append_log_row(service, sheet_id, run_log_row(added, args.note))
    write_json(SHEET_IDS_PATH, sorted(existing | {lead["channel_id"] for lead in added}))
    print(f"Added {len(added)} new leads ({len(existing)} were already there).")
    if unreviewed:
        print(f"{len(unreviewed)} of them weren't reviewed; their Notes say so.")
    print(f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit")


if __name__ == "__main__":
    main()
