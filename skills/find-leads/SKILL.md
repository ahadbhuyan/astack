---
name: find-leads
description: Find and score YouTube channels worth pitching a service to (editing, design, thumbnails, sponsorship, any creator-facing offer). Searches the free YouTube Data API for active channels in your niches, scores each 0-100 on size, reachability, need and budget, has Claude review the shortlist, and exports leads with email, evidence and a pitch angle to a CSV or Google Sheet. Never contacts anyone. Use when the user says "find leads", "find YouTube channels to pitch", "who should I email", "refresh my leads", or "score these channels". Feeds the cold-email skill.
---

# Find leads

Turns "I need clients" into a ranked list of YouTube creators who are the right size, active, reachable and visibly in need of what you sell, each with the evidence behind its score.

Built and used for a real podcast-editing outreach: 1,427 channels searched → 100 leads, for about 5,500 free API units. The full steps, quota math, edge cases and lessons are in [workflow.md](workflow.md). Read it before the first run.

## Hard rules
1. **Never contact anyone.** This skill finds and scores. Outreach is the user's decision (see the `cold-email` skill, where the user presses Send).
2. **Ask before a full run** (about 5,500 units) or a second discovery pass. The quota is free, but it's the user's daily budget.
3. **The user's data stays in the work folder** (`./find-leads/`, or `FIND_LEADS_DIR`), never in the skill folder. Remind them to add `find-leads/` to their project's `.gitignore`.
4. **Don't pad a short list.** If a niche comes up short, run a reserve pass or report the shortfall.

## Quick run
```bash
S=~/.claude/skills/find-leads; PY=find-leads/.venv/bin/python
# one-time: python3 -m venv find-leads/.venv && find-leads/.venv/bin/pip install -r $S/requirements.txt
#           then put YOUTUBE_API_KEY in find-leads/.env (see workflow.md, "One-time setup")
$PY $S/scripts/discover_channels.py --limit-keywords 1   # smoke test, ~100 units per niche
$PY $S/scripts/enrich_channels.py
$PY $S/scripts/score_channels.py                          # free
$PY $S/scripts/review_with_claude.py                      # optional, uses your Claude login
$PY $S/scripts/export_csv.py                              # or export_to_sheets.py
```
The first run copies `config.example.json` to `find-leads/config.json`. Help the user change its niches and keywords to match their offer before the full run.

## Steps for the agent
1. **Check setup:** the work folder, `.venv` and `YOUTUBE_API_KEY` in `find-leads/.env`. If any is missing, walk the user through "One-time setup" in workflow.md, one step at a time.
2. **Fit the config to the offer.** Ask what they sell and to whom, then edit `niches`, `keywords` and the `detection` lists. Keep 15-20 long-tail keywords per niche.
3. **Smoke test** with `--limit-keywords 1`, then show 3 channels for the user to check on YouTube.
4. **Full run on the user's yes:** discover → enrich → score.
5. **Review:** apply the checklist in workflow.md to `.tmp/review.md`, or run `review_with_claude.py`.
6. **Export,** then tell the user: leads per niche, how many have an email, and the top 3 with their pitch angles. End with one next step, usually: "Pick 10 leads and run `/cold-email`."

## Exit codes
0 done · 2 stopped on quota: re-run the same command after midnight Pacific (finished calls are cached) · 3 (review only) Claude Code couldn't run.

## Tests
`cd ~/.claude/skills/find-leads && FIND_LEADS_DIR=$(mktemp -d) <python> -m unittest discover -s scripts -p "test_*.py"`: 37 offline tests, no API calls.
