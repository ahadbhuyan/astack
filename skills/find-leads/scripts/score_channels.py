"""Step 3: apply the hard filters, score every channel 0-100, and pick the top leads
per niche. No API calls, so it's free to re-run after changing weights in the
config or adding review exclusions.

Usage:
  python scripts/score_channels.py

Reads .tmp/enriched.json, plus .tmp/review_exclusions.json ({channel_id: reason})
and .tmp/sheet_channel_ids.json when present. Writes .tmp/scored.csv (every channel),
.tmp/shortlist.json (top leads + review buffer), .tmp/review.md (for the review pass)
and .tmp/keyword_yield.csv.
"""
from __future__ import annotations

import csv
import re
import sys
from functools import lru_cache

from yt_api import (
    ENRICHED_PATH,
    EXCLUSIONS_PATH,
    REVIEW_PATH,
    SCORED_PATH,
    SHEET_IDS_PATH,
    SHORTLIST_PATH,
    YIELD_PATH,
    load_config,
    read_json,
    update_run_summary,
    write_json,
)

STATUS_REASONS = {
    "not_found": "channel not found",
    "hidden_subscribers": "subscriber count hidden",
    "out_of_band": "subscribers outside the band",
    "no_uploads": "no public uploads",
    "in_band": "not analysed yet (enrichment stopped early)",
}
CONTACT_LABELS = [
    ("x", "X/Twitter"),
    ("instagram", "Instagram"),
    ("linkedin", "LinkedIn"),
    ("link_in_bio", "Link-in-bio page"),
    ("website", "Website"),
    ("tiktok", "TikTok"),
]
PARTS = ("size", "reach", "need", "activity", "momentum", "budget")


@lru_cache(maxsize=4)
def _blocklist_re(terms: tuple[str, ...]) -> re.Pattern:
    alternatives = "|".join(re.escape(t.lower()) for t in terms)
    return re.compile(rf"(?<![a-z0-9])(?:{alternatives})(?![a-z0-9])", re.I)


def blocklisted(title: str, terms) -> bool:
    return bool(terms) and bool(_blocklist_re(tuple(terms)).search(title or ""))


def hard_filter_reasons(rec: dict, cfg: dict, exclusions: dict | None = None, existing_ids=frozenset()) -> list[str]:
    """Why a channel can't be a lead. An empty list means it passes."""
    flt = cfg["filters"]
    status = rec.get("status")
    if status != "enriched":
        return [STATUS_REASONS.get(status, status or "unknown")]
    reasons = []
    # Rate-based, because for heavy Shorts posters the last 50 uploads may span only a few weeks.
    # Posting Shorts as well is fine: those creators still need their long videos edited.
    longform_estimate = rec["longform_per_week"] * flt["lookback_days"] / 7
    if longform_estimate < flt["min_longform_uploads"]:
        reasons.append(f"only ~{longform_estimate:.0f} long-form uploads in {flt['lookback_days']} days")
    if rec["days_since_longform"] is None or rec["days_since_longform"] > flt["max_days_since_longform"]:
        reasons.append(f"no long-form upload in {flt['max_days_since_longform']} days")
    if rec["english_share"] is not None and rec["english_share"] < flt["min_english_share"]:
        reasons.append("videos aren't in English")
    elif rec["non_latin_title_share"] > flt["max_non_latin_title_share"]:
        reasons.append("titles aren't in English")
    elif rec.get("hindi_urdu_titles") or rec.get("hindi_urdu_words", 0) >= flt.get("max_hindi_urdu_words", 3):
        reasons.append("videos appear to be in Hindi/Urdu")
    if rec.get("no_pitch"):
        reasons.append(f"says no service pitches (\"{rec['no_pitch']}\")")
    if rec.get("niche") is None:
        reasons.append("doesn't look like a tech-review or podcast channel")
    if blocklisted(rec["title"], cfg["detection"]["brand_blocklist"]):
        reasons.append("brand/media/clips channel (blocklist)")
    if blocklisted(f"{rec['title']} {rec.get('description_snippet', '')}", cfg["detection"].get("content_blocklist", [])):
        reasons.append("off-target content, e.g. English lessons (content blocklist)")
    if exclusions and rec["channel_id"] in exclusions:
        reasons.append(f"review: {exclusions[rec['channel_id']]}")
    if rec["channel_id"] in existing_ids:
        reasons.append("already in the sheet")
    return reasons


def size_fraction(subs: int | None, cfg: dict) -> float:
    """1.0 inside the sweet spot, tapering linearly to `size_edge_fraction` at the band edges."""
    flt, sc = cfg["filters"], cfg["scoring"]
    lo, hi = sc["size_sweet_spot"]
    mn, mx, edge = flt["min_subscribers"], flt["max_subscribers"], sc["size_edge_fraction"]
    if subs is None or not mn <= subs <= mx:
        return 0.0
    if subs < lo:
        return edge + (1 - edge) * (subs - mn) / (lo - mn)
    if subs > hi:
        return 1 - (1 - edge) * (subs - hi) / (mx - hi)
    return 1.0


def score_channel(rec: dict, cfg: dict) -> dict:
    """Points per component plus "total" (0-100). Each component is a 0-1 fraction
    built from fixed sub-signal points, then scaled by its weight in the config."""
    sc = cfg["scoring"]
    niche = rec["niche"]

    reach = 0.0
    if rec["email"]:
        reach += 9 if rec["email_source"].startswith("contact line") else 12
        reach -= 5 if rec["management_email"] else 0
    replies = rec.get("creator_replies")
    reach += 3 if replies is None else 8 if replies >= 3 else 5 if replies >= 1 else 0
    routes = len(rec["contacts"])
    reach += 5 if routes >= 2 else 3 if routes == 1 else 0

    need = 0.0 if rec["editor_credited"] else 8
    if niche == "podcast":
        if rec["live_vods_90d"] >= 2:
            need += 8
        elif (rec["median_longform_minutes"] or 0) >= 90:
            need += 5
    elif niche == "tech" and rec["log_cameras"] and not rec["colorist_credited"]:
        need += 8
    minutes_per_week = rec["longform_per_week"] * (rec["median_longform_minutes"] or 0)
    if not rec["editor_credited"] and minutes_per_week >= sc["workload_minutes_per_week"].get(niche, 30):
        need += 4

    regularity = rec["regularity"] if rec["regularity"] is not None else 0.5
    activity = min(rec["longform_per_week"], 1.0) * 10 + regularity * 5

    # Older videos have had longer to collect views, so recent ÷ older naturally sits below 1:
    # matching the older ones (≥1.0) is already strong, and only a big gap (<0.6) means a dip.
    vps, trend = rec["views_per_sub"], rec["trend"]
    momentum = min(vps / sc["views_per_sub_full"], 1.0) * 6 if vps is not None else 2
    momentum += 2 if trend is None else 4 if trend >= 1.0 else 2.5 if trend >= 0.6 else 1

    sponsors = rec["sponsor_videos"]
    budget = (5 if sponsors >= 2 else 3 if sponsors == 1 else 0) + 2 * rec["affiliate_links"] + 3 * rec["memberships"]

    fractions = {
        "size": size_fraction(rec["subscribers"], cfg),
        "reach": max(reach, 0) / 25,
        "need": need / 20,
        "activity": activity / 15,
        "momentum": momentum / 10,
        "budget": budget / 10,
    }
    points = {k: round(sc["weights"][k] * v, 1) for k, v in fractions.items()}
    points["total"] = round(sum(points.values()), 1)
    return points


def pitch_angle(rec: dict) -> str:
    """The two strongest reasons to reach out, phrased as signal → offer."""
    angles = []
    podcast = rec["niche"] == "podcast"
    if podcast and rec["live_vods_90d"] >= 2:
        angles.append(
            f"Posts raw livestream VODs ({rec['live_vods_90d']} in 90d) → offer tight edited episodes with audio cleanup"
        )
    elif podcast and (rec["median_longform_minutes"] or 0) >= 90:
        angles.append(
            f"Very long episodes (~{rec['median_longform_minutes']:.0f} min) → offer a tighter cut: dead air out, "
            "multicam switching, audio polish"
        )
    if rec["log_cameras"] and not rec["colorist_credited"]:
        angles.append(
            f"Shoots on log-capable gear ({', '.join(rec['log_cameras'][:2])}), no colorist credited → "
            "offer a grade (send a before/after still)"
        )
    if not rec["editor_credited"] and rec["longform_per_week"] >= 1:
        angles.append(
            f"~{rec['longform_per_week']:.1f} long videos a week with no editor credited → take editing off their plate"
        )
    if rec["trend"] is not None and rec["trend"] < 0.6:
        angles.append("Recent videos get fewer views than older ones → pitch a pacing/retention-focused edit")
    if rec["editor_credited"]:
        angles.append("Already credits an editor → pitch yourself as a backup/overflow editor or for grading")
    if not angles:
        angles.append(
            "Podcast editing: multicam cuts, audio cleanup, tighter pacing"
            if podcast
            else "Long-form edit + color grade on one of their recent reviews"
        )
    return " · ".join(angles[:2])


def other_contacts(rec: dict) -> str:
    return " · ".join(rec["contacts"][key] for key, _ in CONTACT_LABELS if key in rec["contacts"])


def best_contact(rec: dict) -> str:
    if rec["email"]:
        return "Email (agency/company address, may be filtered)" if rec["management_email"] else "Email"
    social = next((label for key, label in CONTACT_LABELS if key in rec["contacts"]), None)
    manual = "About tab → 'View email address' (manual)"
    return f"{manual}, else {social}" if social else manual


def replies_label(rec: dict) -> str:
    replies = rec.get("creator_replies")
    if replies is None:
        return "Unknown"
    return f"Yes ({replies})" if replies else "No"


def lead_row(rec: dict, points: dict, rank: int, in_final: bool) -> dict:
    latest = rec.get("latest_video") or {}
    return {
        "rank": rank,
        "niche": rec["niche"],
        "score": points["total"],
        "in_final": in_final,
        "title": rec["title"],
        "channel_url": rec["channel_url"],
        "subscribers": rec["subscribers"],
        "country": rec["country"],
        "longform_90d": rec["longform_90d"],
        "last_longform_date": rec["last_longform_date"],
        "median_views": rec["median_views"],
        "views_per_sub": rec["views_per_sub"],
        "trend": rec["trend"],
        "email": rec["email"] or "",
        "email_source": rec["email_source"] or "",
        "other_contacts": other_contacts(rec),
        "best_contact": best_contact(rec),
        "creator_replies_label": replies_label(rec),
        "editor_credited": "Yes" if rec["editor_credited"] else "No",
        "sponsors": "Yes" if rec["sponsor_videos"] else "No",
        "live_vods": rec["live_vods_90d"],
        "log_camera": ", ".join(rec["log_cameras"]) or "No",
        "pitch_angle": pitch_angle(rec),
        "latest_video_title": latest.get("title", ""),
        "latest_video_url": latest.get("url", ""),
        "score_breakdown": " · ".join(f"{k} {points[k]:g}" for k in PARTS),
        "channel_id": rec["channel_id"],
        # Context for the review pass; not exported.
        "description_snippet": rec.get("description_snippet", ""),
        "recent_titles": rec.get("recent_titles", []),
        "credit_examples": rec.get("credit_examples", []),
    }


def review_markdown(shortlist: dict[str, list[dict]], cfg: dict) -> str:
    out = ["# Review pass", "", "Exclude anything that isn't a real fit. Add it to .tmp/review_exclusions.json as",
           '{"<channel id>": "<short reason>"}, then re-run tools/score_channels.py.', ""]
    for niche, rows in shortlist.items():
        target = cfg["niches"][niche]["target_leads"]
        out += [f"## {niche}: {len(rows)} shortlisted (top {target} go to the sheet)", ""]
        for r in rows:
            out += [
                f"### {r['rank']}. {r['title']} ({r['score']})",
                f"{r['channel_url']} · {r['subscribers']:,} subs · {r['country'] or 'country -'} · `{r['channel_id']}`",
                f"Email: {r['email'] or '-'} ({r['email_source'] or 'none found'}) · Replies to comments: "
                f"{r['creator_replies_label']} · Other: {r['other_contacts'] or '-'}",
                f"Editor credited: {r['editor_credited']}"
                + (f" {r['credit_examples']}" if r["credit_examples"] else "")
                + f" · Sponsors: {r['sponsors']} · Live VODs: {r['live_vods']} · Log camera: {r['log_camera']}"
                f" · {r['score_breakdown']}",
                f"Pitch: {r['pitch_angle']}",
                f"About: {r['description_snippet'] or '-'}",
                "Recent: " + " | ".join(r["recent_titles"][:5]),
                "",
            ]
    return "\n".join(out)


def keyword_niches(cfg: dict) -> dict[str, str]:
    return {
        kw: niche
        for niche, ncfg in cfg["niches"].items()
        for kw in ncfg["keywords"] + ncfg.get("reserve_keywords", [])
    }


def main() -> None:
    cfg = load_config()
    records: dict = read_json(ENRICHED_PATH)
    if not records:
        sys.exit("No enriched data yet. Run tools/enrich_channels.py first.")
    exclusions = read_json(EXCLUSIONS_PATH, {})
    existing = set(read_json(SHEET_IDS_PATH, []))

    scored, passed = [], {niche: [] for niche in cfg["niches"]}
    for rec in records.values():
        reasons = hard_filter_reasons(rec, cfg, exclusions, existing)
        points = score_channel(rec, cfg) if not reasons else {}
        scored.append((rec, reasons, points))
        if not reasons and rec["niche"] in passed:
            passed[rec["niche"]].append((rec, points))

    shortlist: dict[str, list[dict]] = {}
    final_ids: set[str] = set()
    for niche, entries in passed.items():
        entries.sort(key=lambda e: e[1]["total"], reverse=True)
        target = cfg["niches"][niche]["target_leads"]
        keep = entries[: target + cfg["selection"]["review_buffer"]]
        shortlist[niche] = [lead_row(rec, pts, i, i <= target) for i, (rec, pts) in enumerate(keep, 1)]
        final_ids.update(r["channel_id"] for r in shortlist[niche] if r["in_final"])

    write_json(SHORTLIST_PATH, shortlist)
    REVIEW_PATH.write_text(review_markdown(shortlist, cfg))

    with open(SCORED_PATH, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["channel_id", "title", "niche", "status", "subscribers", "score", *PARTS, "filter_reasons", "keywords"])
        for rec, reasons, points in sorted(scored, key=lambda s: s[2].get("total", -1), reverse=True):
            writer.writerow(
                [rec["channel_id"], rec["title"], rec.get("niche") or "", rec["status"], rec.get("subscribers"),
                 points.get("total", ""), *(points.get(k, "") for k in PARTS), "; ".join(reasons),
                 "; ".join(rec["keywords"])]
            )

    # Which keywords actually produce leads, so weak ones can be swapped out next run.
    kw_niche, stats = keyword_niches(cfg), {}
    for rec, reasons, _ in scored:
        for kw in rec["keywords"]:
            s = stats.setdefault(kw, {"niche": kw_niche.get(kw, "?"), "keyword": kw, "channels": 0, "in_band": 0, "passed": 0, "final": 0})
            s["channels"] += 1
            s["in_band"] += rec["status"] in ("in_band", "enriched", "no_uploads")
            s["passed"] += not reasons
            s["final"] += rec["channel_id"] in final_ids
    with open(YIELD_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["niche", "keyword", "channels", "in_band", "passed", "final"])
        writer.writeheader()
        writer.writerows(sorted(stats.values(), key=lambda s: (s["niche"], -s["final"], -s["passed"])))

    summary = {}
    for niche, rows in shortlist.items():
        target = cfg["niches"][niche]["target_leads"]
        final = sum(r["in_final"] for r in rows)
        summary[niche] = {"passed": len(passed[niche]), "shortlisted": len(rows), "final": final, "shortfall": max(target - final, 0)}
        print(f"\n{niche}: {len(passed[niche])} passed the filters → {final} of {target} leads")
        for r in rows[:10]:
            print(f"  {r['rank']:>3}. {r['score']:>5}  {r['subscribers']:>8,} subs  {r['title'][:45]}")
        if final < target:
            print(f"  SHORT by {target - final}: run a second discovery pass (see the workflow).")
    update_run_summary("score", {"niches": summary, "excluded_in_review": len(exclusions), "already_in_sheet": len(existing)})
    print("\nWrote .tmp/shortlist.json, .tmp/review.md, .tmp/scored.csv, .tmp/keyword_yield.csv")


if __name__ == "__main__":
    main()
