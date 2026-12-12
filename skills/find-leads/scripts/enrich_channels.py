"""Step 2: pull channel stats and recent uploads for every candidate, and compute
the features the scorer uses: cadence, views, contact info and editing signals.

Usage:
  python scripts/enrich_channels.py
  python scripts/enrich_channels.py --max-units 150       # tiny budget, e.g. to test the quota guard
  python scripts/enrich_channels.py --no-comment-check    # skip the 1-unit comment check per channel

Reads .tmp/candidates.json, writes .tmp/enriched.json.
Costs 1 unit per 50 candidates, then about 3 units per channel inside the subscriber band.
Re-running after a stop is free for everything already fetched (cached).
"""
from __future__ import annotations

import argparse
import re
import statistics
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import urlparse

from yt_api import (
    CANDIDATES_PATH,
    ENRICHED_PATH,
    QuotaStop,
    YouTube,
    add_quota_args,
    load_config,
    read_json,
    update_run_summary,
    write_json,
)

CHANNEL_PARTS = "snippet,statistics,contentDetails"
VIDEO_PARTS = "snippet,contentDetails,statistics,liveStreamingDetails"

# ---- parsing ----------------------------------------------------------------

DURATION_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")


def parse_duration(iso: str | None) -> int:
    """ISO-8601 duration from the API ("PT1H2M3S") to seconds; 0 if missing."""
    m = DURATION_RE.match(iso or "")
    if not m:
        return 0
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + int(float(s or 0))


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---- contact info -----------------------------------------------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
OBFUSCATED_AT = re.compile(r"\s*[\[\(\{<]\s*at(?:[\s-]?sign)?\s*[\]\)\}>]\s*", re.I)
OBFUSCATED_DOT = re.compile(r"\s*[\[\(\{<]\s*dot\s*[\]\)\}>]\s*", re.I)
NOT_EMAIL_TLDS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "mp4", "mov"}
CONTACT_RE = re.compile(
    r"business|inquir|enquir|contact|collab|booking|partnership|sponsorship|work with|reach (?:me|us|out)|e-?mail", re.I
)


def extract_emails(text: str | None) -> list[str]:
    """Emails in text, including "name [at] site [dot] com" style, lowercased and de-duplicated."""
    text = OBFUSCATED_DOT.sub(".", OBFUSCATED_AT.sub("@", text or ""))
    found = []
    for raw in EMAIL_RE.findall(text):
        email = raw.strip("._-").lower()
        local, _, domain = email.partition("@")
        if domain.rsplit(".", 1)[-1] in NOT_EMAIL_TLDS:  # image names like logo@2x.png
            continue
        if local in ("noreply", "no-reply", "donotreply") or domain.startswith("example."):
            continue
        if email not in found:
            found.append(email)
    return found


def contact_emails(text: str | None) -> list[str]:
    """Emails on, or right after, a line like "Business inquiries:"."""
    lines = (text or "").splitlines()
    found = []
    for i, line in enumerate(lines):
        if CONTACT_RE.search(line) or (i and CONTACT_RE.search(lines[i - 1])):
            found += [e for e in extract_emails(line) if e not in found]
    return found


GENERIC_LOCAL_PARTS = {
    "info", "contact", "hello", "hi", "business", "team", "admin", "support", "mail", "inquiries", "enquiries",
    "collab", "collabs", "partnerships", "press", "media", "booking", "bookings", "sponsorships", "podcast",
}


def owner_match(name: str, owner: tuple[str, str] | None) -> bool:
    """Whether a domain label or email local part looks like the channel's own name or handle."""
    if owner is None:
        return True
    name = re.sub(r"[^a-z0-9]", "", name.lower())
    if len(name) < 4:
        return False
    title, handle = owner
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    joined = "".join(words)
    handle = re.sub(r"[^a-z0-9]", "", (handle or "").lower())
    return (
        bool(handle) and (handle in name or name in handle)
        or bool(joined) and (joined in name or name in joined)
        or any(len(w) >= 5 and w in name for w in words)
    )


def _email_matches_owner(email: str, owner) -> bool:
    local, _, domain = email.partition("@")
    label = domain.split(".")[0]
    return (local not in GENERIC_LOCAL_PARTS and owner_match(local, owner)) or owner_match(label, owner)


def pick_creator_email(
    channel_desc: str, video_descs: list[str], min_repeats: int = 2, owner: tuple[str, str] | None = None
) -> tuple[str | None, str | None]:
    """The creator's own address and where it came from, or (None, None).

    A sponsor's address shows up in one video, while the creator's sits in the
    channel description or in the footer they paste under every video. So a
    video-description email only counts if it repeats, or sits on a contact line
    and matches the channel's name (podcasts often list their guest's email once).
    """
    on_contact_line = set(contact_emails(channel_desc))
    for d in video_descs:
        on_contact_line.update(contact_emails(d))

    own = extract_emails(channel_desc)
    if own:
        own.sort(key=lambda e: e not in on_contact_line)
        return own[0], "channel description"

    counts = Counter(e for d in video_descs for e in set(extract_emails(d)))
    repeated = [e for e, n in counts.items() if n >= min_repeats]
    if repeated:
        best = max(repeated, key=lambda e: (e in on_contact_line, counts[e]))
        return best, f"repeated in {counts[best]} video descriptions"

    for d in video_descs:
        found = [e for e in contact_emails(d) if _email_matches_owner(e, owner)]
        if found:
            return found[0], "contact line in a video description"
    return None, None


URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]]+", re.I)
LINK_KINDS = {
    "x": ("x.com", "twitter.com"),
    "instagram": ("instagram.com",),
    "linkedin": ("linkedin.com",),
    "tiktok": ("tiktok.com",),
    "link_in_bio": (
        "linktr.ee", "beacons.ai", "bio.link", "stan.store", "hoo.be", "lnk.bio",
        "komi.io", "solo.to", "carrd.co", "campsite.bio",
    ),
}
NOT_A_HANDLE = {"intent", "share", "hashtag", "home", "i", "p", "reel", "reels", "explore", "stories", "search", "watch"}
# Domains that are never the creator's own website.
NOT_A_WEBSITE = (
    "youtube.com", "youtu.be", "google.com", "goo.gl", "spotify.com", "apple.com", "facebook.com", "fb.com",
    "fb.me", "twitch.tv", "reddit.com", "discord.gg", "discord.com", "bit.ly", "t.co", "tinyurl.com",
    "amzn.to", "amazon.com", "geni.us", "patreon.com", "buymeacoffee.com", "ko-fi.com", "threads.net",
    "snapchat.com", "pinterest.com", "kit.co", "bhpho.to", "howl.me",
)


def _host_matches(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def classify_link(url: str) -> tuple[str | None, str | None]:
    """("x" | "instagram" | ... | "web", normalized URL) or (None, None) for links that aren't a profile."""
    if not url.lower().startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = re.sub(r"^(?:www|m|mobile)\.", "", parsed.netloc.lower().split(":")[0])
    segs = [s.lower() for s in parsed.path.split("/") if s]
    for kind, domains in LINK_KINDS.items():
        if not _host_matches(host, domains):
            continue
        if kind == "linkedin":
            if len(segs) >= 2 and segs[0] in ("in", "company"):
                return kind, f"https://linkedin.com/{segs[0]}/{segs[1]}"
            return None, None
        if not segs or segs[0] in NOT_A_HANDLE:
            return None, None
        return kind, f"https://{domains[0]}/{segs[0]}"
    return ("web", f"https://{host}") if host else (None, None)


def _links(text: str | None) -> list[tuple[str, str]]:
    out = []
    for raw in URL_RE.findall(text or ""):
        link = classify_link(raw.rstrip(".,;:!?"))
        if link[0] and link not in out:
            out.append(link)
    return out


def extract_contacts(
    channel_desc: str, video_descs: list[str], min_repeats: int = 2, owner: tuple[str, str] | None = None
) -> dict[str, str]:
    """The creator's own profiles: links in the channel description, or repeated in
    several video footers (guests' and sponsors' links appear only once). A website
    must match the channel's name, so affiliate and marketplace links don't count."""
    own = _links(channel_desc)
    counts = Counter(link for d in video_descs for link in set(_links(d)))
    repeated = [link for link, n in counts.most_common() if n >= min_repeats]
    contacts: dict[str, str] = {}
    for kind, url in own + repeated:
        if kind != "web":
            contacts.setdefault(kind, url)
    for kind, url in own:
        host = urlparse(url).netloc
        if kind == "web" and not _host_matches(host, NOT_A_WEBSITE) and owner_match(host.split(".")[0], owner):
            contacts["website"] = url
            break
    return contacts


# ---- editing / budget signals ----------------------------------------------

SOFTWARE = r"final cut|premiere|davinci|resolve|capcut|imovie|after effects|vegas|filmora|descript|lumafusion|adobe"
CREDIT_RE = re.compile(
    r"\b(?:edited|editing|edits|edit|post[- ]?production|colou?r(?:ed|[- ]?grad(?:ed|ing|e))?)\s+by\b"
    r"(?!\s*(?:me|myself|yours truly|ai)\b)"
    r"|^[^\w\n]*(?:video |lead |podcast |episode )?(?:editor|editing|colou?rist|colou?r[- ]?grad(?:e|ing))\s*[:\-–—|]"
    rf"(?!\s*(?:{SOFTWARE})\b)\s*\S",
    re.I | re.M,
)
COLOR_CREDIT_RE = re.compile(r"colou?r(?:ist|ed|[- ]?grad)", re.I)
SPONSOR_RE = re.compile(
    r"sponsored by|thanks? (?:to )?[\w .&'-]{1,40}? for sponsoring"
    r"|(?:video|episode|show) is (?:brought to you|sponsored|made possible) by|today'?s sponsor"
    r"|(?:use|with) (?:my |our )?(?:code|promo code|coupon code)\b|promo code|paid promotion|in partnership with"
    r"|#ad\b|#sponsored",
    re.I,
)
AFFILIATE_RE = re.compile(
    r"affiliate|commission|amzn\.to/|geni\.us/|amazon\.[a-z.]+/\S*tag=|bhpho\.to/|howl\.me/|kit\.co/", re.I
)
MEMBERSHIP_RE = re.compile(
    r"patreon\.com/|buymeacoffee\.com/|ko-fi\.com/|join this channel|/join\b|channel membership"
    r"|supercast\.com|memberful\.com",
    re.I,
)
# The API's language codes are self-declared and often wrong (Hindi channels tagged "en"),
# so also look for Hindi/Urdu written in Latin letters.
HINDI_URDU_WORD_RE = re.compile(
    r"\b(?:dosto|doston|kardo|karo|karein|kijiye|hai|hain|kya|kaise|kyun|kyon|aur|mera|meri|aap|aapko|aapke"
    r"|apne|apna|bhai|nahi|nahin|sabse|wala|wali|lekin|jankari|sasta|sasti|dekho|dekhiye|zaroor)\b",
    re.I,
)
HINDI_URDU_TITLE_RE = re.compile(r"\b(?:hindi|urdu)\b", re.I)
# Creators who say outright that they don't want service pitches.
NO_PITCH_RE = re.compile(
    r"not (?:looking for|hiring|accepting) (?:an? |any )?(?:video )?(?:editors?|thumbnail|services?|freelancers?)"
    r"|(?:will|do) not (?:respond|reply) to (?:any )?(?:solicit|service|pitch|sales)"
    r"|sell any (?:form of )?(?:service|product)"
    r"|no (?:solicitation|solicitors|service pitches|cold pitches)",
    re.I,
)
LIVE_TITLE_RE = re.compile(r"\blive\b|livestream|\bstream(?:ing|ed)?\b|\bvod\b|\bq ?& ?a\b", re.I)
PODCAST_TITLE_RE = re.compile(r"\bpodcast\b|\bep(?:isode)?\.?\s*#?\s*\d+", re.I)
TECH_TITLE_RE = re.compile(
    r"\b(?:review|reviewed|unboxing|unboxed|vs\.?|versus|hands[- ]on|tested|teardown|first look|impressions"
    r"|worth it|long[- ]term|setup|benchmark|comparison|compared|buying guide|upgrade)\b",
    re.I,
)


@lru_cache(maxsize=4)
def camera_patterns(cameras: tuple[str, ...]) -> list[tuple[str, re.Pattern]]:
    """Whole-token matchers, so "fx3" doesn't match "fx30" and "a7 iv" also matches "a7iv"."""
    out = []
    for name in cameras:
        body = re.escape(name.lower()).replace(r"\ ", r"[\s-]?")
        out.append((name, re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])", re.I)))
    return out


def find_log_cameras(channel_desc: str, video_descs: list[str], cameras, min_repeats: int = 2) -> list[str]:
    """Log-capable gear in the creator's gear list: named in the channel description or
    repeated across video footers. A camera they reviewed once doesn't count."""
    patterns = camera_patterns(tuple(cameras))
    counts = Counter(name for d in video_descs for name, rx in patterns if rx.search(d or ""))
    return [name for name, rx in patterns if rx.search(channel_desc or "") or counts[name] >= min_repeats]


def _non_latin_letters(title: str) -> tuple[int, int]:
    letters = [c for c in title if c.isalpha()]
    return sum(1 for c in letters if not ("a" <= c.lower() <= "z" or "À" <= c <= "ɏ")), len(letters)


def mostly_non_latin(title: str) -> bool:
    other, total = _non_latin_letters(title)
    return bool(total) and other / total > 0.5


def non_latin_share(titles: list[str]) -> float:
    """Share of titles written mostly in a non-Latin script (Devanagari, Arabic, Cyrillic...)."""
    titles = [t for t in titles if t]
    return sum(map(mostly_non_latin, titles)) / len(titles) if titles else 0.0


def tagged_hindi_urdu(title: str) -> bool:
    """An English-letter title labelled "Hindi"/"Urdu" means the video itself is in that language.
    A title with any Devanagari in it is a translated copy, which an English channel may also post."""
    return bool(HINDI_URDU_TITLE_RE.search(title)) and _non_latin_letters(title)[0] == 0


def _share(pattern: re.Pattern, texts: list[str]) -> float:
    return round(sum(1 for t in texts if pattern.search(t)) / len(texts), 2) if texts else 0.0


def assign_niche(hits: dict[str, int], podcast_ok: bool, podcast_strong: bool, tech_ok: bool) -> str | None:
    """Explicit podcast branding wins; otherwise the niche that found the channel most
    often, as long as the content backs it up. Long videos alone never turn a
    channel into a podcast, but clear review content makes it tech."""
    if podcast_strong:
        return "podcast"
    ok = {"podcast": podcast_ok, "tech": tech_ok}
    for niche in sorted(hits, key=hits.get, reverse=True):
        if ok.get(niche, True):
            return niche
    return "tech" if tech_ok else None


def count_creator_replies(threads: list[dict] | None, channel_id: str) -> int | None:
    """Comments and replies the creator wrote under their own video. None = comments off."""
    if threads is None:
        return None
    n = 0
    for t in threads:
        top = t.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
        n += top.get("authorChannelId", {}).get("value") == channel_id
        for reply in t.get("replies", {}).get("comments", []):
            n += reply.get("snippet", {}).get("authorChannelId", {}).get("value") == channel_id
    return n


# ---- features -----------------------------------------------------------------


def compute_features(channel: dict, videos: list[dict], cfg: dict, now: datetime, truncated: bool) -> dict:
    """Everything the scorer needs, from one channel resource and its recent uploads
    (newest first). `truncated` means the uploads list was cut off at the fetch limit."""
    flt, det, sc = cfg["filters"], cfg["detection"], cfg["scoring"]
    sn, st = channel.get("snippet", {}), channel.get("statistics", {})
    window_start = now - timedelta(days=flt["lookback_days"])

    vids = []
    for v in videos:
        vs, stats = v.get("snippet", {}), v.get("statistics", {})
        if vs.get("liveBroadcastContent") in ("live", "upcoming"):
            continue
        seconds = parse_duration(v.get("contentDetails", {}).get("duration"))
        if not seconds:
            continue
        title = vs.get("title", "")
        # Premieres also carry liveStreamingDetails, so require a live-sounding title or stream length.
        live_vod = "liveStreamingDetails" in v and bool(LIVE_TITLE_RE.search(title) or seconds >= 90 * 60)
        vids.append(
            {
                "id": v["id"],
                "title": title,
                "description": vs.get("description", ""),
                "published": parse_time(vs["publishedAt"]),
                "seconds": seconds,
                "short": seconds <= flt["shorts_max_seconds"],
                "views": int(stats.get("viewCount", 0) or 0),
                "comments": int(stats.get("commentCount", 0) or 0),
                "category": vs.get("categoryId"),
                "lang": (vs.get("defaultAudioLanguage") or vs.get("defaultLanguage") or "").lower(),
                "live_vod": live_vod,
            }
        )
    vids.sort(key=lambda x: x["published"], reverse=True)
    longs = [v for v in vids if not v["short"]]
    long_w = [v for v in longs if v["published"] >= window_start]
    shorts_w = [v for v in vids if v["short"] and v["published"] >= window_start]

    # If the fetch limit cut the list off inside the window, rate over the span we actually saw.
    coverage_days = flt["lookback_days"]
    if truncated and vids and vids[-1]["published"] > window_start:
        coverage_days = max((now - vids[-1]["published"]).days, 7)
    per_week = len(long_w) / coverage_days * 7

    times = sorted(v["published"] for v in long_w)
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(times, times[1:])]
    regularity = None
    if len(gaps) >= 2 and statistics.mean(gaps) > 0:
        regularity = round(max(0.0, 1 - (statistics.pstdev(gaps) / statistics.mean(gaps)) / 1.5), 2)

    # Views: skip videos younger than a week, they haven't finished collecting views.
    matured = [v for v in longs if now - v["published"] >= timedelta(days=sc["views_min_age_days"])]
    last10 = [v["views"] for v in matured[:10]]
    median_views = int(statistics.median(last10)) if last10 else None
    subs = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0) or 0)
    recent, older = [v["views"] for v in matured[:5]], [v["views"] for v in matured[5:15]]
    trend = None
    if len(recent) >= 3 and len(older) >= 3 and statistics.median(older) > 0:
        trend = round(statistics.median(recent) / statistics.median(older), 2)

    langs = [v["lang"] for v in vids[:20] if v["lang"]]
    english_share = round(sum(lang.startswith("en") for lang in langs) / len(langs), 2) if langs else None

    channel_desc = sn.get("description", "")
    descs = [v["description"] for v in vids[:30]]
    recent_long_descs = [v["description"] for v in longs[:15]]
    credit_texts = [channel_desc] + recent_long_descs
    owner = (sn.get("title", ""), sn.get("customUrl", ""))
    email, email_source = pick_creator_email(channel_desc, descs, det["min_repeats"], owner)
    email_domain = email.partition("@")[2] if email else ""
    credits = [m.group(0).strip() for t in credit_texts for m in CREDIT_RE.finditer(t or "")]
    recent_titles = [v["title"] for v in vids[:20]]
    no_pitch = NO_PITCH_RE.search(channel_desc)

    pool = long_w or longs[:10]
    median_minutes = round(statistics.median(v["seconds"] for v in pool) / 60, 1) if pool else None
    pool_titles = [v["title"] for v in pool]
    podcast_title_share = _share(PODCAST_TITLE_RE, pool_titles)
    mentions_podcast = "podcast" in f"{sn.get('title', '')} {channel_desc}".lower()
    long_episodes = (median_minutes or 0) >= flt["podcast_min_median_minutes"]
    tech_category_share = (
        round(sum(v["category"] == "28" for v in vids[:20]) / len(vids[:20]), 2) if vids else 0.0
    )  # 28 = Science & Technology
    tech_title_share = _share(TECH_TITLE_RE, pool_titles)

    latest = longs[0] if longs else None
    comment_video = next(
        (v for v in longs if now - v["published"] >= timedelta(days=2) and v["comments"] >= 3), latest
    )

    return {
        "subscribers": subs,
        "country": sn.get("country", ""),
        "total_views": int(st.get("viewCount", 0) or 0),
        "video_count": int(st.get("videoCount", 0) or 0),
        "longform_90d": len(long_w),
        "shorts_90d": len(shorts_w),
        "longform_per_week": round(per_week, 2),
        "coverage_days": coverage_days,
        "regularity": regularity,
        "days_since_longform": (now - latest["published"]).days if latest else None,
        "last_longform_date": latest["published"].date().isoformat() if latest else None,
        "median_longform_minutes": median_minutes,
        "median_views": median_views,
        "views_per_sub": round(median_views / subs, 3) if median_views is not None and subs else None,
        "trend": trend,
        "english_share": english_share,
        "non_latin_title_share": round(non_latin_share(recent_titles), 2),
        "email": email,
        "email_source": email_source,
        "management_email": bool(email)
        and (
            any(m in email for m in det["management_email_markers"])
            or any(m in email_domain for m in det.get("org_email_domain_markers", []))
        ),
        "contacts": extract_contacts(channel_desc, descs, det["min_repeats"], owner),
        "no_pitch": no_pitch.group(0) if no_pitch else None,
        "hindi_urdu_titles": any(map(tagged_hindi_urdu, recent_titles)),
        "hindi_urdu_words": len(
            {w.lower() for text in [channel_desc, *recent_titles] for w in HINDI_URDU_WORD_RE.findall(text)}
        ),
        "editor_credited": bool(credits),
        "colorist_credited": any(COLOR_CREDIT_RE.search(c) for c in credits),
        "credit_examples": credits[:2],
        "sponsor_videos": sum(1 for t in recent_long_descs if SPONSOR_RE.search(t or "")),
        "affiliate_links": any(AFFILIATE_RE.search(t or "") for t in credit_texts),
        "memberships": any(MEMBERSHIP_RE.search(t or "") for t in credit_texts),
        "log_cameras": find_log_cameras(channel_desc, descs, det["log_cameras"], det["min_repeats"]),
        "live_vods_90d": sum(v["live_vod"] for v in long_w),
        "podcast_title_share": podcast_title_share,
        "mentions_podcast": mentions_podcast,
        "tech_title_share": tech_title_share,
        "tech_category_share": tech_category_share,
        "podcast_ok": mentions_podcast or podcast_title_share >= flt["podcast_min_title_share"] or long_episodes,
        "podcast_strong": podcast_title_share >= flt["podcast_min_title_share"] and (mentions_podcast or long_episodes),
        "tech_ok": max(tech_category_share, tech_title_share) >= flt["tech_min_share"],
        "latest_video": (
            {
                "id": latest["id"],
                "title": latest["title"],
                "url": f"https://www.youtube.com/watch?v={latest['id']}",
                "published": latest["published"].date().isoformat(),
            }
            if latest
            else None
        ),
        "comment_check_video": comment_video["id"] if comment_video else None,
        "recent_titles": [v["title"] for v in longs[:8]],
        "description_snippet": " ".join(channel_desc.split())[:300],
    }


def base_record(cand: dict, channel: dict | None, flt: dict) -> dict:
    """Identity + subscriber-band status for one candidate."""
    cid = cand["channel_id"]
    rec = {
        "channel_id": cid,
        "title": cand["title"],
        "keywords": cand["keywords"],
        "hits": {niche: len(videos) for niche, videos in cand["hits"].items()},
        "first_seen": cand.get("first_seen"),
    }
    if channel is None:
        rec["status"] = "not_found"
        return rec
    sn, st = channel.get("snippet", {}), channel.get("statistics", {})
    custom = sn.get("customUrl")
    subs = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0) or 0)
    rec.update(
        title=sn.get("title", cand["title"]),
        channel_url=f"https://www.youtube.com/{custom}" if custom else f"https://www.youtube.com/channel/{cid}",
        subscribers=subs,
        country=sn.get("country", ""),
    )
    if subs is None:
        rec["status"] = "hidden_subscribers"
    elif not flt["min_subscribers"] <= subs <= flt["max_subscribers"]:
        rec["status"] = "out_of_band"
    else:
        rec["status"] = "in_band"  # becomes "enriched" once its uploads are analysed
    return rec


def main() -> None:
    cfg = load_config()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-comment-check", action="store_true", help="skip checking whether creators reply to comments")
    add_quota_args(parser, cfg["enrichment"]["max_units"])
    args = parser.parse_args()

    candidates = read_json(CANDIDATES_PATH)
    if not candidates:
        sys.exit("No candidates yet. Run tools/discover_channels.py first.")
    from score_channels import hard_filter_reasons  # only spend the comment-check unit on viable channels

    yt = YouTube.from_config(cfg, args.max_units, args.refresh)
    flt, enr = cfg["filters"], cfg["enrichment"]
    check_comments = enr["comment_check"] and not args.no_comment_check
    now = datetime.now(timezone.utc)
    records: dict[str, dict] = {}
    comment_checks, stopped = 0, None

    try:
        channels = yt.channels(list(candidates), CHANNEL_PARTS)
        for cid, cand in candidates.items():
            records[cid] = base_record(cand, channels.get(cid), flt)
        in_band = [cid for cid, rec in records.items() if rec["status"] == "in_band"]
        print(
            f"{len(channels)} of {len(candidates)} channels fetched; {len(in_band)} have "
            f"{flt['min_subscribers']:,}–{flt['max_subscribers']:,} subscribers"
        )

        for i, cid in enumerate(in_band, 1):
            rec, channel = records[cid], channels[cid]
            uploads = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
            items = yt.playlist_items(uploads, enr["uploads_to_fetch"]) if uploads else None
            if not items:
                rec["status"] = "no_uploads"
                continue
            ids = [it["contentDetails"]["videoId"] for it in items]
            found = yt.videos(ids, VIDEO_PARTS)
            feats = compute_features(
                channel, [found[v] for v in ids if v in found], cfg, now, truncated=len(items) >= enr["uploads_to_fetch"]
            )
            rec.update(feats)
            rec["niche"] = assign_niche(rec["hits"], feats["podcast_ok"], feats["podcast_strong"], feats["tech_ok"])
            rec["status"] = "enriched"
            rec["creator_replies"] = None
            if check_comments and rec["comment_check_video"] and not hard_filter_reasons(rec, cfg):
                rec["creator_replies"] = count_creator_replies(yt.comment_threads(rec["comment_check_video"]), cid)
                comment_checks += 1
            if i % 25 == 0 or i == len(in_band):
                print(f"  analysed {i}/{len(in_band)} · {yt.units:,} units so far")
    except QuotaStop as stop:
        stopped = str(stop)

    write_json(ENRICHED_PATH, records)
    statuses = Counter(rec["status"] for rec in records.values())
    update_run_summary(
        "enrich",
        {
            "units": yt.units,
            "channels": len(records),
            "statuses": dict(statuses),
            "comment_checks": comment_checks,
            "complete": stopped is None,
        },
    )
    print("\n" + " · ".join(f"{status}: {n}" for status, n in statuses.most_common()))
    print(yt.quota_line())
    print("Wrote .tmp/enriched.json")
    if stopped:
        print(f"\nSTOPPED EARLY: {stopped}")
        sys.exit(2)


if __name__ == "__main__":
    main()
