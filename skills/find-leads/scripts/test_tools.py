"""Offline tests for the parsing, detection and scoring logic (no API calls).

Run (from the skill folder):  python -m unittest discover -s scripts -p "test_*.py"
"""
from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from enrich_channels import (
    CREDIT_RE,
    HINDI_URDU_WORD_RE,
    NO_PITCH_RE,
    SPONSOR_RE,
    assign_niche,
    compute_features,
    count_creator_replies,
    extract_contacts,
    extract_emails,
    find_log_cameras,
    non_latin_share,
    owner_match,
    parse_duration,
    pick_creator_email,
    tagged_hindi_urdu,
)
import review_with_claude
from export_to_sheets import (
    LEAD_HEADERS,
    SERVICE_ACCOUNT_SCOPES,
    col_letter,
    get_credentials,
    last_run_date,
    review_notes,
    to_sheet_row,
    unreviewed_ids,
)
from review_with_claude import ClaudeCodeError, ask_claude, checklist_text, merge_answer, unreviewed_rows
from score_channels import hard_filter_reasons, lead_row, pitch_angle, score_channel, size_fraction
from yt_api import EXAMPLE_CONFIG_PATH, load_config

CFG = load_config(EXAMPLE_CONFIG_PATH)
NOW = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
FOOTER = "Business inquiries: hello@gadgetguy.com\nGear I use: Sony FX3, Rode mic\nhttps://instagram.com/gadgetguy"


def iso_duration(seconds: int) -> str:
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"PT{h}H{m}M{s}S"


def video(i, days_ago, seconds, views, title="Pixel 11 review", desc=FOOTER, live=False, lang="en", category="28"):
    v = {
        "id": f"vid{i}",
        "snippet": {
            "title": title,
            "description": desc,
            "publishedAt": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "categoryId": category,
            "defaultAudioLanguage": lang,
            "liveBroadcastContent": "none",
        },
        "contentDetails": {"duration": iso_duration(seconds)},
        "statistics": {"viewCount": str(views), "commentCount": "12"},
    }
    if live:
        v["liveStreamingDetails"] = {"actualStartTime": v["snippet"]["publishedAt"]}
    return v


def channel(subs=25_000, title="Gadget Guy", desc="Honest tech reviews. https://x.com/gadgetguy"):
    return {
        "id": "UCtech",
        "snippet": {"title": title, "description": desc, "country": "US", "customUrl": "@gadgetguy"},
        "statistics": {"subscriberCount": str(subs), "viewCount": "1000000", "videoCount": "200"},
        "contentDetails": {"relatedPlaylists": {"uploads": "UUtech"}},
    }


def tech_record(**overrides):
    """A weekly tech reviewer: 12 long videos 7 days apart, 2 Shorts, Sony FX3 in every footer."""
    vids = [video(i, 2 + 7 * i, 600, 8000 + 500 * i) for i in range(12)]
    vids += [video(100, 3, 45, 20000, title="#shorts"), video(101, 10, 50, 15000, title="#shorts")]
    rec = {"channel_id": "UCtech", "title": "Gadget Guy", "channel_url": "https://www.youtube.com/@gadgetguy",
           "keywords": ["Pixel 11 review"], "hits": {"tech": 3}, "status": "enriched", "creator_replies": 4}
    rec.update(compute_features(channel(), vids, CFG, NOW, truncated=False))
    rec["niche"] = assign_niche(rec["hits"], rec["podcast_ok"], rec["podcast_strong"], rec["tech_ok"])
    rec.update(overrides)
    return rec


class ParsingTests(unittest.TestCase):
    def test_parse_duration(self):
        self.assertEqual(parse_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_duration("PT45S"), 45)
        self.assertEqual(parse_duration("PT10M"), 600)
        self.assertEqual(parse_duration("P1DT2H"), 93600)
        self.assertEqual(parse_duration("P0D"), 0)
        self.assertEqual(parse_duration(None), 0)

    def test_col_letter(self):
        self.assertEqual([col_letter(i) for i in (0, 25, 26, 29)], ["A", "Z", "AA", "AD"])


class EmailTests(unittest.TestCase):
    def test_obfuscated_and_junk(self):
        text = "Email: Biz [at] Creator [dot] com · logo@2x.png · noreply@site.com · team@studio.io."
        self.assertEqual(extract_emails(text), ["biz@creator.com", "team@studio.io"])

    def test_channel_description_wins(self):
        email, source = pick_creator_email("Contact: me@mine.com", ["sponsor@brand.com"] * 3)
        self.assertEqual((email, source), ("me@mine.com", "channel description"))

    def test_repeated_footer_beats_one_off_sponsor(self):
        descs = ["Use code X at deals@sponsor.com", "Business: hi@creator.tv", "Business: hi@creator.tv"]
        self.assertEqual(pick_creator_email("", descs)[0], "hi@creator.tv")

    def test_single_email_needs_contact_line(self):
        self.assertEqual(pick_creator_email("", ["support@sponsor.com is great"]), (None, None))
        email, source = pick_creator_email("", ["For business inquiries:\nbooking@creator.fm"])
        self.assertEqual(email, "booking@creator.fm")
        self.assertTrue(source.startswith("contact line"))


class ContactTests(unittest.TestCase):
    def test_own_profiles_not_guests(self):
        descs = [
            "Follow me https://instagram.com/Host_Name and https://twitter.com/hostname/status/1",
            "Guest: https://instagram.com/guest_one · https://www.instagram.com/host_name/",
            "https://x.com/hostname",
        ]
        contacts = extract_contacts("Site: https://www.hostshow.com/about · https://linkedin.com/in/host-name", descs)
        self.assertEqual(contacts["instagram"], "https://instagram.com/host_name")
        self.assertEqual(contacts["x"], "https://x.com/hostname")
        self.assertEqual(contacts["linkedin"], "https://linkedin.com/in/host-name")
        self.assertEqual(contacts["website"], "https://hostshow.com")
        self.assertNotIn("guest_one", str(contacts))

    def test_platform_links_are_not_websites(self):
        contacts = extract_contacts("https://youtube.com/@me https://amzn.to/abc https://patreon.com/me", [])
        self.assertNotIn("website", contacts)


class DetectionTests(unittest.TestCase):
    def test_editor_credits(self):
        for text in ["Edited by @jane_cuts", "Video Editor: Sam Lee", "🎬 Editor - Mike", "Colour graded by Ana",
                     "Post-production by Studio X"]:
            self.assertTrue(CREDIT_RE.search(text), text)
        for text in ["Code editor: VS Code", "Editing: DaVinci Resolve", "Editing software: Final Cut Pro",
                     "Edited by me", "Thumbnail by Leo"]:
            self.assertFalse(CREDIT_RE.search(text), text)

    def test_sponsor_reads(self):
        self.assertTrue(SPONSOR_RE.search("Thanks to NordVPN for sponsoring this video"))
        self.assertTrue(SPONSOR_RE.search("Use code TECH10 for 10% off"))
        self.assertFalse(SPONSOR_RE.search("I bought this phone myself"))

    def test_log_cameras_need_a_gear_list(self):
        cams = CFG["detection"]["log_cameras"]
        self.assertEqual(find_log_cameras("", ["Gear: Sony FX3", "Gear: Sony FX3"], cams), ["fx3"])
        self.assertEqual(find_log_cameras("", ["Sony FX3 review!", "Unboxing a phone"], cams), [])
        self.assertEqual(find_log_cameras("", ["Gear: FX30", "Gear: FX30"], cams), ["fx30"])
        self.assertEqual(find_log_cameras("Shot on a Sony a7IV", [], cams), ["a7 iv"])

    def test_non_latin_titles(self):
        self.assertEqual(non_latin_share(["iPhone review", "Pixel vs Galaxy"]), 0)
        self.assertEqual(non_latin_share(["आईफोन रिव्यू", "iPhone review"]), 0.5)

    def test_creator_replies(self):
        threads = [
            {"snippet": {"topLevelComment": {"snippet": {"authorChannelId": {"value": "UCfan"}}}},
             "replies": {"comments": [{"snippet": {"authorChannelId": {"value": "UCme"}}}]}},
            {"snippet": {"topLevelComment": {"snippet": {"authorChannelId": {"value": "UCme"}}}}},
        ]
        self.assertEqual(count_creator_replies(threads, "UCme"), 2)
        self.assertIsNone(count_creator_replies(None, "UCme"))


class ReviewLearningsTests(unittest.TestCase):
    """Patterns found in the first full run's review pass (2026-10-16)."""

    def test_no_pitch_descriptions(self):
        for text in ["Opinion-driven videos on various technology. Not looking for an editor/thumbnail maker. Cheers.",
                     "If you reach out to sell any form of service or product, I will not respond.",
                     "I will not respond to any solicitors, personal inquiries or general questions"]:
            self.assertTrue(NO_PITCH_RE.search(text), text)
        self.assertFalse(NO_PITCH_RE.search("For business inquiries: me@site.com. Not looking back!"))

    def test_hindi_urdu_in_latin_letters(self):
        desc = "Hello Dosto! Mera naam hai Amit. Is channel par aapko naye smartphones aur jankari milti hai."
        self.assertGreaterEqual(len({w.lower() for w in HINDI_URDU_WORD_RE.findall(desc)}), 3)
        self.assertEqual(HINDI_URDU_WORD_RE.findall("Honest reviews of phones, laptops and earbuds."), [])
        self.assertTrue(tagged_hindi_urdu("Google Fitbit Air Unboxing & Complete Setup | Hindi"))
        self.assertFalse(tagged_hindi_urdu("Snowflake के CEO: AI एजेंट कैसे बदल देंगे काम करने का तरीका | (Hindi version)"))

    def test_owner_match(self):
        self.assertTrue(owner_match("vaylenstudios", ("Vaylen Tech Studios", "@vaylentechstudios")))
        self.assertTrue(owner_match("smarthomeuk70", ("Smart Home UK", "@smarthomeuk70")))
        self.assertFalse(owner_match("fiverr", ("Br8 Future", "@br8future")))
        self.assertFalse(owner_match("toptechtubers", ("Mark's Tech", "@markstech")))

    def test_guest_email_on_contact_line_is_ignored(self):
        owner = ("Chris Bussing", "@chris.bussing")
        self.assertEqual(pick_creator_email("", ["Contact Justin: justin@larsonadvisors.com"], owner=owner), (None, None))
        email, _ = pick_creator_email("", ["Business inquiries: chris@bussingventures.com"], owner=owner)
        self.assertEqual(email, "chris@bussingventures.com")

    def test_at_sign_obfuscation(self):
        self.assertEqual(extract_emails("Press inquiries: info(at-sign)hubwood.de"), ["info@hubwood.de"])

    def test_new_hard_filters(self):
        self.assertTrue(any("no service pitches" in r for r in hard_filter_reasons(tech_record(no_pitch="sell any form of service"), CFG)))
        self.assertIn("videos appear to be in Hindi/Urdu", hard_filter_reasons(tech_record(hindi_urdu_titles=True), CFG))


class FeatureTests(unittest.TestCase):
    def test_weekly_tech_reviewer(self):
        rec = tech_record()
        self.assertEqual(rec["longform_90d"], 12)
        self.assertEqual(rec["shorts_90d"], 2)
        self.assertAlmostEqual(rec["longform_per_week"], 12 / 90 * 7, places=2)
        self.assertEqual(rec["regularity"], 1.0)
        # The newest video (2 days old) is too young for view stats; the next 10 are used.
        self.assertEqual(rec["median_views"], 10750)
        self.assertEqual(rec["email"], "hello@gadgetguy.com")
        self.assertEqual(rec["contacts"]["x"], "https://x.com/gadgetguy")
        self.assertEqual(rec["contacts"]["instagram"], "https://instagram.com/gadgetguy")
        self.assertEqual(rec["log_cameras"], ["fx3"])
        self.assertFalse(rec["editor_credited"])
        self.assertEqual(rec["niche"], "tech")
        self.assertEqual(rec["latest_video"]["id"], "vid0")

    def test_podcast_with_live_vods(self):
        vids = [video(i, 3 + 7 * i, 2 * 3600, 3000, title=f"Live Q&A | Founder Talk Podcast Ep. {40 - i}",
                      desc="Edited by @podeditor", live=True, category="22") for i in range(8)]
        ch = channel(desc="The Founder Talk podcast. Weekly interviews.")
        feats = compute_features(ch, vids, CFG, NOW, truncated=False)
        self.assertEqual(feats["live_vods_90d"], 8)
        self.assertTrue(feats["podcast_strong"])
        self.assertTrue(feats["editor_credited"])
        self.assertEqual(assign_niche({"tech": 2}, feats["podcast_ok"], feats["podcast_strong"], feats["tech_ok"]), "podcast")

    def test_niche_needs_supporting_content(self):
        self.assertEqual(assign_niche({"tech": 3}, podcast_ok=True, podcast_strong=False, tech_ok=False), None)
        self.assertEqual(assign_niche({"podcast": 1}, podcast_ok=False, podcast_strong=False, tech_ok=True), "tech")


class ScoringTests(unittest.TestCase):
    def test_size_curve(self):
        self.assertAlmostEqual(size_fraction(5_000, CFG), 0.3)
        self.assertEqual(size_fraction(10_000, CFG), 1.0)
        self.assertEqual(size_fraction(60_000, CFG), 1.0)
        self.assertAlmostEqual(size_fraction(150_000, CFG), 0.3)
        self.assertEqual(size_fraction(200_000, CFG), 0.0)
        self.assertEqual(size_fraction(None, CFG), 0.0)

    def test_good_channel_passes_and_scores_high(self):
        rec = tech_record()
        self.assertEqual(hard_filter_reasons(rec, CFG), [])
        points = score_channel(rec, CFG)
        self.assertAlmostEqual(points["total"], sum(points[k] for k in CFG["scoring"]["weights"]), places=1)
        self.assertGreater(points["total"], 70)
        self.assertIn("fx3", pitch_angle(rec))

    def test_hard_filters(self):
        self.assertEqual(hard_filter_reasons({"status": "out_of_band"}, CFG), ["subscribers outside the band"])
        # Lots of Shorts is fine as long as long-form keeps coming; the rate covers truncated upload lists.
        self.assertEqual(hard_filter_reasons(tech_record(shorts_90d=40), CFG), [])
        self.assertEqual(hard_filter_reasons(tech_record(longform_90d=2, longform_per_week=0.9, coverage_days=15), CFG), [])
        self.assertTrue(hard_filter_reasons(tech_record(longform_per_week=0.15), CFG))
        self.assertIn(
            "off-target content, e.g. English lessons (content blocklist)",
            hard_filter_reasons(tech_record(description_snippet="Listening is the best way to improve your English!"), CFG),
        )
        self.assertIn("brand/media/clips channel (blocklist)", hard_filter_reasons(tech_record(title="Tech News Daily"), CFG))
        self.assertIn("already in the sheet", hard_filter_reasons(tech_record(), CFG, existing_ids={"UCtech"}))
        self.assertTrue(hard_filter_reasons(tech_record(english_share=0.1), CFG))
        self.assertTrue(hard_filter_reasons(tech_record(days_since_longform=45), CFG))

    def test_management_email_and_credited_editor_score_lower(self):
        base = score_channel(tech_record(), CFG)["total"]
        self.assertLess(score_channel(tech_record(management_email=True), CFG)["total"], base)
        self.assertLess(score_channel(tech_record(editor_credited=True), CFG)["total"], base)

    def test_sheet_row_follows_header_order(self):
        rec = tech_record()
        lead = dict(lead_row(rec, score_channel(rec, CFG), 1, True), date_added="2026-10-16")
        header = ["Channel ID", "My own column", "Channel", "Status"]
        self.assertEqual(to_sheet_row(lead, header), ["UCtech", "", "Gadget Guy", "Not contacted"])
        self.assertEqual(len(to_sheet_row(lead, LEAD_HEADERS)), len(LEAD_HEADERS))


def report_lead(**overrides):
    rec = tech_record()
    lead = lead_row(rec, score_channel(rec, CFG), 1, True)
    lead.update(overrides)
    return lead


def fake_claude(body: str) -> str:
    """A stand-in `claude` command: a shell script with the given body."""
    path = Path(tempfile.mkdtemp()) / "claude"
    path.write_text("#!/bin/sh\ncat > /dev/null\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


class AutomatedReviewTests(unittest.TestCase):
    def test_checklist_comes_from_the_workflow(self):
        text = checklist_text(review_with_claude.WORKFLOW_PATH.read_text())
        self.assertIn("Exclude, with a short reason", text)
        self.assertNotIn("Quota math", text)

    def test_merge_keeps_old_entries_and_ignores_unknown_ids(self):
        exclusions, verify = {"old": "brand channel"}, {}
        answer = {
            "exclusions": [{"channel_id": "a", "reason": "media company"}, {"channel_id": "zzz", "reason": "x"},
                           {"channel_id": "old", "reason": "changed"}],
            "verify": [{"channel_id": "b", "note": "English audio?"}, {"channel_id": "a", "note": "also excluded"}],
        }
        self.assertEqual(merge_answer(answer, {"a", "b", "old"}, exclusions, verify), (1, 1))
        self.assertEqual(exclusions, {"old": "brand channel", "a": "media company"})
        self.assertEqual(verify, {"b": "English audio?"})

    def test_unreviewed_rows(self):
        shortlist = {"tech": [{"channel_id": "a"}, {"channel_id": "b"}], "podcast": [{"channel_id": "c"}]}
        batch = unreviewed_rows(shortlist, {"a", "c"})
        self.assertEqual(batch, {"tech": [{"channel_id": "b"}], "podcast": []})

    def test_failing_claude_raises(self):
        stub = fake_claude('echo "OAuth token has expired" >&2\nexit 1')
        with mock.patch.object(review_with_claude, "find_claude", return_value=stub):
            with self.assertRaises(ClaudeCodeError) as ctx:
                ask_claude("prompt", "sonnet")
        self.assertIn("expired", str(ctx.exception))

    def test_claude_answer_is_read_from_structured_output(self):
        result = {"type": "result", "is_error": False, "structured_output": {"exclusions": [], "verify": []}}
        stub = fake_claude(f"echo '{json.dumps(result)}'")
        with mock.patch.object(review_with_claude, "find_claude", return_value=stub):
            self.assertEqual(ask_claude("prompt", "sonnet"), {"exclusions": [], "verify": []})

    def test_missing_claude_raises(self):
        with mock.patch.object(review_with_claude, "find_claude", return_value=None):
            with self.assertRaises(ClaudeCodeError):
                ask_claude("prompt", "sonnet")


class ScheduledRunTests(unittest.TestCase):
    def test_review_notes_for_new_rows(self):
        leads = [{"channel_id": "a"}, {"channel_id": "b"}, {"channel_id": "c"}]
        self.assertEqual(unreviewed_ids(leads, None, set()), set())  # reviewed by hand
        self.assertEqual(unreviewed_ids(leads, {"status": "done"}, set()), set())
        missed = unreviewed_ids(leads, {"status": "failed"}, {"c"})
        self.assertEqual(missed, {"a", "b"})
        notes = review_notes(leads, {"a": "English audio?"}, missed)
        self.assertEqual(notes["a"], "Verify: English audio?")
        self.assertTrue(notes["b"].startswith("Unreviewed"))
        self.assertNotIn("c", notes)

    def test_notes_column_is_filled_only_from_the_lead(self):
        lead = dict(report_lead(), notes="Verify: English audio?")
        row = to_sheet_row(lead, ["Notes", "Status"])
        self.assertEqual(row, ["Verify: English audio?", "Not contacted"])

    def test_last_run_skips_failures_and_empty_runs(self):
        rows = [
            ["Date", "Keywords searched"],  # stray header row
            ["2026-10-16", "40", "5200", "1427", "260", "tech 50 · podcast 50", ""],
            ["2026-10-20", "", "0", "", "", "0", "FAILED: enrich: quota"],
            ["2026-10-25", "40", "5000", "1300", "200", "0", ""],
        ]
        last = last_run_date(rows)
        self.assertEqual(last, date(2026, 10, 16))
        self.assertLess((date(2026, 11, 1) - last).days, 45)  # skip November
        self.assertGreaterEqual((date(2027, 1, 1) - last).days, 45)
        self.assertIsNone(last_run_date([]))

    def test_service_account_login_never_opens_a_browser(self):
        key = {"type": "service_account", "client_email": "robot@proj.iam.gserviceaccount.com"}
        with mock.patch.dict(os.environ, {"GOOGLE_SERVICE_ACCOUNT_JSON": json.dumps(key)}), \
                mock.patch("google.oauth2.service_account.Credentials.from_service_account_info") as robot, \
                mock.patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file") as flow:
            creds = get_credentials()
        robot.assert_called_once_with(key, scopes=SERVICE_ACCOUNT_SCOPES)
        self.assertIs(creds, robot.return_value)
        flow.assert_not_called()


if __name__ == "__main__":
    unittest.main()
