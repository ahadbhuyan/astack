# Workflow: find YouTube channels worth pitching

## Objective
Produce a ranked list of YouTube channels that are the most likely to reply to a cold pitch for your service, with contact info, the evidence behind each score, and a suggested pitch angle. The example config looks for **50 English-language tech-review channels and 50 podcasts** for a **video-editing, podcast-editing or color-grading** offer. Change the niches, keywords and detection lists in `config.json` to fit yours.

Reply rate can't be measured before pitching, so the score uses signals that predict replies: right size, active, reachable, visibly in need of help, and able to pay. Once outreach starts, your Status column is the ground truth for re-tuning the weights (see "Tuning after outreach").

## Where things live
- **Skill:** `~/.claude/skills/find-leads/` holds the scripts, this workflow and `config.example.json`. Never put your data here.
- **Work folder:** `./find-leads/` in the project you run from, or wherever `FIND_LEADS_DIR` points. It holds your `config.json`, `.env`, Google login files, `leads.csv` and `.tmp/`. Add `find-leads/` to that project's `.gitignore`.

## One-time setup (~15 min)
1. **Python packages.** `python3 -m venv find-leads/.venv && find-leads/.venv/bin/pip install -r ~/.claude/skills/find-leads/requirements.txt`
2. **YouTube API key (free).** In [Google Cloud Console](https://console.cloud.google.com/), create a project. Go to *APIs & Services → Library*, enable **YouTube Data API v3**, then *Credentials → Create credentials → API key*. Copy `.env.example` to `find-leads/.env` and paste the key as `YOUTUBE_API_KEY=...`. Optional: restrict the key to the YouTube Data API v3.
3. **Config.** The first run copies `config.example.json` to `find-leads/config.json`. Edit the niches and keywords there.
4. **Google Sheets (optional).** Skip this to use `leads.csv` instead. In the same Cloud project, enable **Google Sheets API**. Open *OAuth consent screen*, choose External, and add your own Google account under **Test users**. Then *Credentials → Create credentials → OAuth client ID → Desktop app*, download the JSON and save it as `find-leads/credentials.json`. The first export opens a browser for you to approve access, creates the sheet and saves its ID to `.env` as `LEADS_SHEET_ID`.

## Inputs: `config.json`
| Setting | Example | Meaning |
|---|---|---|
| `niches.*.keywords` | 20 per niche | Seed searches. Long-tail phrases find small and mid-size creators; broad ones return giants. Refresh product names (phones, laptops) each quarter. |
| `niches.*.reserve_keywords` | 15 per niche | Used for a second pass when a niche comes up short (`--reserve --append`). |
| `niches.*.target_leads` | 50 / 50 | Leads per niche in the final list. |
| `discovery.published_within_days` | 30 | Only videos this recent count, so every candidate is active. |
| `filters.min/max_subscribers` | 5,000–150,000 | Hard band. Below it they rarely pay; above it they usually have a team. |
| `scoring.size_sweet_spot` | 10K–60K | Full size points here, tapering to the band edges. |
| `scoring.weights` | size 20 · reach 25 · need 20 · activity 15 · momentum 10 · budget 10 | Points per component (sum to 100). |
| `detection.log_cameras` | Sony FX3/A7, Lumix S5, BMPCC, "S-Log"... | Gear that implies log footage, which suggests a color-grading pitch. |
| `detection.brand_blocklist` | news, clips, official, outlets... | Channel-title words that rule a channel out. |
| `detection.content_blocklist` | "improve your english", "ielts"... | Phrases in the title or description that rule a channel out (English-lesson "podcasts"). |

## Steps
Set `S=~/.claude/skills/find-leads` and `PY=find-leads/.venv/bin/python`, then run from your project folder. Every API step prints the quota it used.

0. **Repeat runs only:** `$PY $S/scripts/export_to_sheets.py --sync-ids` pulls the channel IDs already in the sheet, so no lead repeats. With the CSV export this is automatic.
1. **Discover:** `$PY $S/scripts/discover_channels.py` searches each keyword for videos from the last 30 days and collects the channels.
2. **Enrich:** `$PY $S/scripts/enrich_channels.py` gets subscriber counts, then, for each channel inside the band, the last 50 uploads and a comment check.
3. **Score:** `$PY $S/scripts/score_channels.py` applies the hard filters, scores 0–100 and keeps the top of each niche. It writes `.tmp/shortlist.json`, `.tmp/review.md` and `.tmp/scored.csv` (every channel with its filter reasons). Free: no API calls.
4. **Review (agent):** read `.tmp/review.md` and apply the checklist below. Write exclusions to `.tmp/review_exclusions.json` as `{"<channel id>": "<reason>"}`, re-run step 3, and repeat until each niche's top list is clean. Or run `$PY $S/scripts/review_with_claude.py`, which does the same through Claude Code on your Claude subscription (no API key). It reads the checklist from this file, so edit the checklist here, not in the script.
5. **Export:** `$PY $S/scripts/export_csv.py` appends to `find-leads/leads.csv`. Or, with Sheets set up, run `$PY $S/scripts/export_to_sheets.py --dry-run` to preview, then without `--dry-run`.

**Smoke test before a full run:** `discover_channels.py --limit-keywords 1` (~100 units per niche) → enrich → score. Check 3 channels by hand on YouTube: subscribers, last upload and email should match the data. Ask the user before the full run.

### Review checklist
Already automatic (no need to check): "don't pitch me" descriptions, Hindi/Urdu written in English letters, guests' one-off emails, and affiliate links posing as websites.

Exclude, with a short reason:
- Brands, companies, media outlets, networks, or a creator's secondary channel (keep the main one). This is the most common miss in podcasts: newspapers, company podcasts, VC firms and podcast networks. A company-domain email is a quick tell.
- Clip, highlight, re-upload or compilation channels.
- Wrong niche: gaming streams, music, vlogs found by accident, kids' content.
- Non-English content the language check missed.
- Anything that looks like a scam, adult content or politics-bait.

Also check that the email looks like the creator's own address and not a sponsor's. Open the channel in a browser only when it's unclear from the review file.

## Quota math (free tier: 10,000 units a day, resets at midnight Pacific)
| Call | Units | Full run (example config) |
|---|---|---|
| search.list (per keyword) | 100 | 40 keywords ≈ 4,000 |
| channels.list (50 channels per call) | 1 | ≈ 25 |
| playlistItems + videos + commentThreads (per in-band channel) | ~3 | ≈ 1,200–1,500 |
| **Total** | | **≈ 5,500** |

- `--max-units N` caps a single run. The scripts also refuse to pass the daily ledger in `.tmp/quota_ledger.json`.
- If a step stops on quota (exit code 2), re-run the same command later. Every finished call is cached for 7 days in `.tmp/cache/` and costs nothing to replay. `--refresh` ignores the cache.
- The quota costs no money. Still ask the user before a full run or a second discovery pass.

## The lead columns
| Column | Meaning |
|---|---|
| Rank / Score | Rank within its niche for that run; score 0–100 (see Score breakdown). |
| Long-form uploads (90d), Last upload | Activity. Shorts (≤3 min) are excluded from these. |
| Median views, Views/sub, Trend | Last 10 long-form videos older than 7 days. Trend = recent 5 ÷ the 10 before. Below ~0.6 is a real dip, since older videos have had longer to collect views. |
| Email | The creator's own address: from the channel description, repeated in video footers, or on a "business inquiries" line. |
| Best contact route | Email if found. Otherwise check the About tab's "View email address" by hand (YouTube requires a captcha, so it isn't automated), then socials. |
| Replies to comments? | Whether the creator replied to comments on a recent video. People who answer comments tend to answer email. |
| Editor credited?, Log camera?, Raw live VODs (90d), Sponsors? | The evidence behind the pitch angle and budget score. |
| Pitch angle | The two strongest reasons to reach out, as "signal → offer". |
| Latest video (+ URL) | Use it for a personalised first line, or a free 30–60 s sample. |
| Status, Date contacted, Follow-up, Notes | Yours. Never overwritten. |

## Edge cases and known quirks
- **A niche short of its target:** run `discover_channels.py --niche <niche> --reserve --append`, then enrich and score again. If it's still short, report the shortfall. Don't pad the list with weak leads.
- **Hidden subscriber counts** are dropped. The API rounds counts to 3 significant figures, which is fine for banding.
- **Shorts** are inferred as videos ≤3 minutes, because the API has no Shorts flag. Posting lots of Shorts doesn't disqualify a channel: only the long-form rate counts.
- **Live VODs:** premieres also carry live-stream metadata, so a video only counts as a raw stream if its title sounds live or it runs 90+ minutes.
- **Niche overlap:** a channel found under both niches becomes "podcast" if its titles and branding say podcast. Otherwise it takes the niche that found it most, provided its content backs that up.
- **Google sign-in:** OAuth tokens for apps in "Testing" mode expire after 7 days, and the export re-opens the browser to sign in again. To avoid that, put a service account key in the work folder as `service_account.json` and share the sheet with its email.
- **Columns:** sheet rows are written by header name, so columns can be reordered or added. Keep the "Channel ID" header; it prevents duplicates.

## Tuning after outreach (the feedback loop)
After 2–3 weeks of pitching, with Status filled in for 50+ leads:
1. Compare reply rates by niche, subscriber range, Best contact route, Replies to comments?, Editor credited? and score band.
2. Move weight toward the signals that predicted replies and away from the ones that didn't. Edit `scoring.weights` or the bands, re-run `score_channels.py` (free), and note the change below.
3. In `.tmp/keyword_yield.csv`, swap keywords with 0–1 final leads for reserve or new ones.

## Learnings log
- **First smoke run** (1 keyword per niche, 269 units): 84 channels found, 27 in the 5K–150K band (32%), 13 passed.
  - Dropped a "mostly Shorts" filter. It rejected good channels, e.g. weekly 1-hour podcasts that also post clips.
  - Added `content_blocklist`: podcast searches return many English-lesson "podcast" channels.
  - Email was found for 6 of 8 tech channels but 0 of 5 podcasts, so expect more manual About-tab lookups for podcasts.
- **First full run** (40 keywords, ~5,200 units): 1,427 channels → 431 in band → 136 tech / 160 podcast passed. The review pass excluded 29 by hand and taught us:
  - **The API's language codes can't be trusted.** Hindi and Urdu channels were tagged `en`/`en-IN`. Added a detector for Hindi/Urdu written in English letters. It still can't hear audio, so check before pitching.
  - **Some creators say "no pitches" in their About text**, e.g. "Not looking for an editor". Now filtered automatically.
  - **Podcast descriptions list guests' contact details**, so a one-off email or website must now match the channel's name or handle.
  - Company-domain emails (`…media.com`, `…productions.tv`) now count as agency or company addresses.
- **Automated review:** `review_with_claude.py` (Claude Code, no tools, JSON answer). Against the hand review it kept 92 of the same 100 leads. Gotcha: `score_channels.py` skips channels already exported, so a re-score after an export no longer reproduces the exported shortlist. To compare against an old review, empty `.tmp/sheet_channel_ids.json` first.
