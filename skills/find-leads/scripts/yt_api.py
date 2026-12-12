"""Shared helpers for the outreach tools: paths, config, JSON files, and a
YouTube Data API client with a disk cache and quota accounting.

Every live API call is charged against a per-run budget (--max-units) and a
per-day ledger in .tmp/quota_ledger.json. YouTube's quota resets at midnight
Pacific time. Cached responses cost nothing, so re-running a step after a stop
picks up where it left off for free.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS.parent
WORKFLOW_PATH = SKILL_DIR / "workflow.md"
EXAMPLE_CONFIG_PATH = SKILL_DIR / "config.example.json"

# Your data lives in a work folder in the project you run from, never inside the skill:
# ./find-leads/ by default, or wherever FIND_LEADS_DIR points.
ROOT = Path(os.environ.get("FIND_LEADS_DIR") or Path.cwd() / "find-leads").expanduser().resolve()
TMP = ROOT / ".tmp"
CACHE_DIR = TMP / "cache"
CONFIG_PATH = ROOT / "config.json"
ENV_PATH = ROOT / ".env"
LEDGER_PATH = TMP / "quota_ledger.json"
RUN_SUMMARY_PATH = TMP / "run_summary.json"

CANDIDATES_PATH = TMP / "candidates.json"
ENRICHED_PATH = TMP / "enriched.json"
SCORED_PATH = TMP / "scored.csv"
SHORTLIST_PATH = TMP / "shortlist.json"
REVIEW_PATH = TMP / "review.md"
EXCLUSIONS_PATH = TMP / "review_exclusions.json"
VERIFY_PATH = TMP / "review_verify.json"  # {channel id: note} for leads to check by hand
REVIEWED_PATH = TMP / "review_reviewed.json"  # channel ids the automated review has already seen
SHEET_IDS_PATH = TMP / "sheet_channel_ids.json"
YIELD_PATH = TMP / "keyword_yield.csv"

# Units per call: https://developers.google.com/youtube/v3/determine_quota_cost
COSTS = {"search": 100, "channels": 1, "playlistItems": 1, "videos": 1, "commentThreads": 1}

QUOTA_ERRORS = {"quotaExceeded", "dailyLimitExceeded"}
RETRY_ERRORS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "internalError"}
KEY_ERRORS = {"keyInvalid", "keyExpired", "accessNotConfigured", "ipRefererBlocked"}

_MISS = object()


def load_config(path: Path = CONFIG_PATH) -> dict:
    """Read the work folder's config.json. On first run, copy the example there and say so."""
    path = Path(path)
    if not path.exists() and path == CONFIG_PATH:
        import shutil

        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EXAMPLE_CONFIG_PATH, path)
        print(f"First run: copied the example config to {path}. Edit its niches and keywords to fit your offer.")
    with open(path) as f:
        return json.load(f)


def read_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    with open(path) as f:
        return json.load(f)


def write_json(path: Path, data) -> None:
    """Write atomically so an interrupted run never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with open(part, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    part.replace(path)


def update_run_summary(section: str, data: dict) -> None:
    summary = read_json(RUN_SUMMARY_PATH, {})
    summary[section] = data
    write_json(RUN_SUMMARY_PATH, summary)


def pacific_today() -> str:
    """Date string for the YouTube quota day (resets at midnight Pacific)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:
        return (datetime.now(timezone.utc) - timedelta(hours=8)).date().isoformat()


def units_used_today() -> int:
    return read_json(LEDGER_PATH, {}).get(pacific_today(), 0)


def add_quota_args(parser, default_max_units: int) -> None:
    parser.add_argument(
        "--max-units",
        type=int,
        default=default_max_units,
        help=f"stop before this run spends more than N quota units (default {default_max_units})",
    )
    parser.add_argument("--refresh", action="store_true", help="ignore cached API responses and fetch fresh ones")


class QuotaStop(Exception):
    """The run must stop to protect quota. Callers save partial output and exit 2."""


def _error_reason(err) -> str:
    try:
        return json.loads(err.content)["error"]["errors"][0]["reason"]
    except Exception:
        details = getattr(err, "error_details", None) or [{}]
        return (details[0] or {}).get("reason", "") if isinstance(details, list) else ""


class YouTube:
    def __init__(self, max_units: int, refresh: bool = False, cache_ttl_days: float = 7, daily_units: int = 10_000):
        from dotenv import load_dotenv

        load_dotenv(ENV_PATH)
        self.api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
        if not self.api_key:
            raise SystemExit(
                "YOUTUBE_API_KEY is empty in .env. Create a key in Google Cloud Console "
                "(see 'One-time setup' in the find-leads skill's workflow.md) and paste it in."
            )
        self.max_units = max_units
        self.refresh = refresh
        self.ttl = timedelta(days=cache_ttl_days)
        self.daily_units = daily_units
        self.units = 0
        self.live_calls = 0
        self.cached_calls = 0
        self._service = None

    @classmethod
    def from_config(cls, cfg: dict, max_units: int, refresh: bool = False) -> "YouTube":
        q = cfg.get("quota", {})
        return cls(max_units, refresh, q.get("cache_ttl_days", 7), q.get("daily_units", 10_000))

    # ---- public calls -------------------------------------------------------

    def search(self, params: dict) -> dict:
        """One page of search.list (100 units). Returns the raw response."""
        return self._cached_call("search", params, params) or {}

    def channels(self, ids: list[str], part: str) -> dict[str, dict]:
        """channels.list for any number of IDs, 50 per call, cached per channel."""
        return self._by_id("channels", ids, part)

    def videos(self, ids: list[str], part: str) -> dict[str, dict]:
        """videos.list for any number of IDs, 50 per call, cached per video."""
        return self._by_id("videos", ids, part)

    def playlist_items(self, playlist_id: str, max_results: int = 50) -> list[dict] | None:
        """Newest items of a playlist (one page). None if the playlist doesn't exist."""
        params = dict(part="contentDetails", playlistId=playlist_id, maxResults=max_results)
        resp = self._cached_call("playlistItems", params, params, soft={"playlistNotFound"})
        return None if resp is None else resp.get("items", [])

    def comment_threads(self, video_id: str, max_results: int = 100) -> list[dict] | None:
        """Top comment threads with their inline replies. None if comments are off."""
        params = dict(
            part="snippet,replies",
            videoId=video_id,
            maxResults=max_results,
            order="relevance",
            textFormat="plainText",
            fields="items(snippet/topLevelComment/snippet/authorChannelId,replies/comments/snippet/authorChannelId)",
        )
        resp = self._cached_call(
            "commentThreads", params, params, soft={"commentsDisabled", "forbidden", "videoNotFound"}
        )
        return None if resp is None else resp.get("items", [])

    def quota_line(self) -> str:
        return (
            f"{self.units:,} units this run ({self.live_calls} live calls, {self.cached_calls} cache hits) · "
            f"today (Pacific): {units_used_today():,} of {self.daily_units:,}"
        )

    # ---- internals ----------------------------------------------------------

    def _by_id(self, method: str, ids: list[str], part: str) -> dict[str, dict]:
        out, missing = {}, []
        for i in dict.fromkeys(ids):
            hit = self._cache_get(method, {"id": i, "part": part})
            if hit is _MISS:
                missing.append(i)
            else:
                out[i] = hit
                self.cached_calls += 1
        for start in range(0, len(missing), 50):
            batch = missing[start : start + 50]
            resp = self._execute(method, dict(part=part, id=",".join(batch))) or {}
            for item in resp.get("items", []):
                self._cache_put(method, {"id": item["id"], "part": part}, item)
                out[item["id"]] = item
        return out

    def _cached_call(self, method: str, key: dict, params: dict, soft: set[str] = frozenset()):
        hit = self._cache_get(method, key)
        if hit is not _MISS:
            self.cached_calls += 1
            return hit
        resp = self._execute(method, params, soft)
        self._cache_put(method, key, resp)
        return resp

    def _execute(self, method: str, params: dict, soft: set[str] = frozenset()):
        from googleapiclient.errors import HttpError
        from httplib2 import HttpLib2Error

        cost = COSTS[method]
        for attempt in range(5):
            if self.units + cost > self.max_units:
                raise QuotaStop(
                    f"Run budget reached ({self.units:,} of {self.max_units:,} units). "
                    "Re-run with a higher --max-units to continue; finished calls are cached."
                )
            if units_used_today() + cost > self.daily_units:
                raise QuotaStop(
                    f"Today's quota ledger is at {units_used_today():,} of {self.daily_units:,} units. "
                    "Quota resets at midnight Pacific; re-run the same command then."
                )
            self._charge(cost)
            try:
                return getattr(self._client(), method)().list(**params).execute(num_retries=0)
            except HttpError as err:
                status, reason = err.resp.status, _error_reason(err)
                if reason in QUOTA_ERRORS:
                    raise QuotaStop(
                        "YouTube reports the daily quota is used up. It resets at midnight Pacific; "
                        "re-run the same command then (cached results are reused)."
                    ) from err
                if reason in KEY_ERRORS or (status == 400 and "API key" in str(err)):
                    raise SystemExit(
                        f"YouTube rejected the API key ({reason or status}). Check YOUTUBE_API_KEY in .env "
                        "and that YouTube Data API v3 is enabled for its project."
                    ) from err
                if reason in soft or status == 404:
                    return None
                if status not in (429, 500, 502, 503, 504) and reason not in RETRY_ERRORS:
                    raise
            except (OSError, HttpLib2Error):  # timeouts, dropped connections, DNS hiccups
                pass
            time.sleep(min(2**attempt, 16) + random.random())
        raise RuntimeError(f"{method}.list kept failing after 5 attempts: {params}")

    def _client(self):
        if self._service is None:
            from googleapiclient.discovery import build

            self._service = build("youtube", "v3", developerKey=self.api_key, cache_discovery=False)
        return self._service

    def _charge(self, cost: int) -> None:
        self.units += cost
        self.live_calls += 1
        ledger = read_json(LEDGER_PATH, {})
        today = pacific_today()
        ledger[today] = ledger.get(today, 0) + cost
        write_json(LEDGER_PATH, ledger)

    def _cache_path(self, method: str, key: dict) -> Path:
        digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:32]
        return CACHE_DIR / method / f"{digest}.json"

    def _cache_get(self, method: str, key: dict):
        if self.refresh:
            return _MISS
        entry = read_json(self._cache_path(method, key))
        if entry is None:
            return _MISS
        fetched = datetime.fromisoformat(entry["fetched_at"])
        if datetime.now(timezone.utc) - fetched > self.ttl:
            return _MISS
        return entry["data"]

    def _cache_put(self, method: str, key: dict, data) -> None:
        write_json(
            self._cache_path(method, key),
            {"fetched_at": datetime.now(timezone.utc).isoformat(), "key": key, "data": data},
        )
