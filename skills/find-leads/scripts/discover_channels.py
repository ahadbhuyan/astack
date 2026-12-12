"""Step 1: find candidate channels by searching each seed keyword for videos
published in the last N days (so every candidate is currently active).

Usage:
  python scripts/discover_channels.py                      # all niches, all keywords (~4,000 units)
  python scripts/discover_channels.py --limit-keywords 1   # smoke test: first keyword per niche (~200 units)
  python scripts/discover_channels.py --niche podcast --reserve --append
                                                         # second pass when a niche comes up short

Writes .tmp/candidates.json and .tmp/keyword_yield.csv. Each search costs 100 units.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime, timedelta, timezone

from yt_api import (
    CANDIDATES_PATH,
    YIELD_PATH,
    QuotaStop,
    YouTube,
    add_quota_args,
    load_config,
    read_json,
    update_run_summary,
    write_json,
)

SEARCH_FIELDS = "nextPageToken,items(id/videoId,snippet(channelId,channelTitle,title,publishedAt))"


def published_after(days: int) -> str:
    # Rounded to midnight UTC so re-running on the same day hits the cache.
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
    return start.strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    cfg = load_config()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--niche", choices=[*cfg["niches"], "all"], default="all")
    parser.add_argument("--limit-keywords", type=int, metavar="N", help="only the first N keywords per niche")
    parser.add_argument("--reserve", action="store_true", help="search each niche's reserve_keywords instead")
    parser.add_argument("--append", action="store_true", help="add to the existing candidates.json instead of replacing it")
    add_quota_args(parser, cfg["discovery"]["max_units"])
    args = parser.parse_args()

    disc = cfg["discovery"]
    yt = YouTube.from_config(cfg, args.max_units, args.refresh)
    candidates: dict = read_json(CANDIDATES_PATH, {}) if args.append else {}
    after = published_after(disc["published_within_days"])
    niches = list(cfg["niches"]) if args.niche == "all" else [args.niche]
    today = date.today().isoformat()
    yield_rows, searched, stopped = [], [], None

    try:
        for niche in niches:
            ncfg = cfg["niches"][niche]
            keywords = ncfg["reserve_keywords" if args.reserve else "keywords"][: args.limit_keywords]
            print(f"[{niche}] searching {len(keywords)} keywords")
            for kw in keywords:
                channels, new, videos, page_token = set(), 0, 0, None
                for _ in range(disc["pages_per_keyword"]):
                    params = dict(
                        part="snippet",
                        q=kw,
                        type="video",
                        maxResults=50,
                        publishedAfter=after,
                        relevanceLanguage=disc["relevance_language"],
                        videoDuration=ncfg["video_duration"],
                        order=ncfg["order"],
                        fields=SEARCH_FIELDS,
                    )
                    if page_token:
                        params["pageToken"] = page_token
                    resp = yt.search(params)
                    for item in resp.get("items", []):
                        if not item.get("id", {}).get("videoId"):
                            continue  # YouTube sometimes returns a result without a video ID; skip it
                        sn = item["snippet"]
                        cid = sn["channelId"]
                        videos += 1
                        cand = candidates.get(cid)
                        if cand is None:
                            cand = candidates[cid] = {
                                "channel_id": cid,
                                "title": sn["channelTitle"],
                                "hits": {},  # niche -> matching video IDs (a list, so re-runs don't double count)
                                "keywords": [],
                                "first_seen": today,
                            }
                            new += 1
                        hits = cand["hits"].setdefault(niche, [])
                        if item["id"]["videoId"] not in hits:
                            hits.append(item["id"]["videoId"])
                        if kw not in cand["keywords"]:
                            cand["keywords"].append(kw)
                        channels.add(cid)
                    page_token = resp.get("nextPageToken")
                    if not page_token:
                        break
                searched.append(kw)
                yield_rows.append({"niche": niche, "keyword": kw, "videos": videos, "channels": len(channels), "new_channels": new})
                print(f"  {kw!r}: {videos} videos from {len(channels)} channels ({new} new)")
    except QuotaStop as stop:
        stopped = str(stop)

    write_json(CANDIDATES_PATH, candidates)
    with open(YIELD_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["niche", "keyword", "videos", "channels", "new_channels"])
        writer.writeheader()
        writer.writerows(yield_rows)

    by_niche = {n: sum(1 for c in candidates.values() if n in c["hits"]) for n in cfg["niches"]}
    update_run_summary(
        "discover",
        {
            "date": today,
            "keywords": searched,
            "units": yt.units,
            "candidates": len(candidates),
            "candidates_by_niche": by_niche,
            "complete": stopped is None,
        },
    )
    print(f"\n{len(candidates)} candidate channels ({', '.join(f'{n}: {c}' for n, c in by_niche.items())})")
    print(yt.quota_line())
    print("Wrote .tmp/candidates.json and .tmp/keyword_yield.csv")
    if stopped:
        print(f"\nSTOPPED EARLY: {stopped}")
        sys.exit(2)


if __name__ == "__main__":
    main()
