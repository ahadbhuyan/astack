# Changelog

## 2026-12-13
- `buy` moved to its own repo, [shop-agent](https://github.com/ahadbhuyan/shop-agent), so astack stays focused on freelance work: find leads, reach out, deliver. astack now has 3 skills and 51 offline tests.

## Unreleased: v0.1
- ETHOS: the 8 operator rules every skill follows.
- SECURITY: what astack skills never do.
- `setup`: installs the skills into `~/.claude/skills/`.
- `find-leads`: find and score YouTube channels to pitch (discover → enrich → score → review → export to CSV or Google Sheets). 37 offline tests.
- `cold-email`: honest cold outreach from your own Gmail. It finds published contacts (with a bounce check), writes emails with a legal footer and opt-out, makes compose links and a send queue (you press Send), then verifies and follows up. 7 offline tests.
- `drive-share`: upload files and folders to Google Drive through your own signed-in browser (no API key), you share, then it checks every link as a stranger would. 7 offline tests.
- `buy`: a shopping agent that never pays. It searches Amazon and other shops, checks unknown shops for fake-shop signs, adds only your pick (with the price re-checked at the click) and logs it. You press Buy. Works with any Amazon store (currency follows the store); fully tested in the Netherlands. Shop checks only ask for EU company details on EU shops. 18 offline tests.
