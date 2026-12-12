# astack

astack turns Claude Code into the back office of a one-person business. It finds clients, writes the outreach, delivers the work, buys what you need, and keeps the records. The agent does the searching, scoring, drafting and checking. You press every button that matters: Send, Share, Buy.

I'm Ahad Bhuyan. I build AI-agent workflows with Claude Code, and I use them to run my own freelance work. I don't have an engineering background: I learned by building, breaking things on real tasks, and writing down every fix. This repo is that work, cleaned up so you can use it. The rules behind it are in [ETHOS.md](ETHOS.md), and what broke along the way is in [docs/](docs/).

**Who this is for:**
- **Freelancers and solo operators** who sell a service and need clients, without hiring anyone
- **First-time Claude Code users** who want working examples of skills that do real tasks, not demos
- **Anyone who wants agents with guardrails**: these skills stop one step before anything you can't undo

## Quick start

1. Install astack (one paste, see below).
2. Ask Claude Code to **find leads** for what you sell. It finds active YouTube creators in your niche and scores them 0-100, using the free YouTube API.
3. Ask it to **write cold emails** to the top 10. You get Gmail drafts to check, and you press Send.

Stop there. You'll know if this is for you.

## Install: about a minute

**Needs:** [Claude Code](https://docs.anthropic.com/en/docs/claude-code), [Git](https://git-scm.com/), and Python 3.9+ (the one that ships with macOS works). Some skills drive your own signed-in browser: `drive-share` uses [gstack](https://github.com/garrytan/gstack)'s browser, and `buy` uses [Aside](https://aside.com).

Open Claude Code and paste this:

> Install astack: run **`git clone --depth 1 https://github.com/ahadbhuyan/astack.git ~/astack && cd ~/astack && ./setup`**, then tell me which skills were installed and what each one needs to be set up.

Or run it yourself:

```bash
git clone --depth 1 https://github.com/ahadbhuyan/astack.git ~/astack
cd ~/astack && ./setup              # copies the skills into ~/.claude/skills
./setup --dry-run                   # see what it would install first
./setup --only cold-email           # just one skill
```

`setup` never overwrites a skill you already have unless you pass `--force`, and even then it keeps a backup.

## See it work

An example session, shortened:

```
You:    I edit podcasts. Find me YouTube podcasts that might hire an editor.

Claude: [reads find-leads, asks what you sell and to whom]
        [edits the niches and keywords in find-leads/config.json]
        Smoke test first: 1 keyword, about 100 free API units.
        [47 channels found → 12 in the 5K–150K subscriber band → scored]
        Check these 3 on YouTube before I run all 20 keywords: ...

You:    Looks right. Go.

Claude: [full run: about 5,500 of your 10,000 free daily units]
        [Claude review pass: removes 2 networks, 1 clip channel]
        50 podcast leads in find-leads/leads.csv. 31 have an email.
        Top 3: ... "No editor credited, 2-hour raw episodes → offer a cut-down Short"
        Next step: pick 10 and run cold-email.

You:    Write to the top 10.

Claude: [asks for your name, role and postal address for the footer]
        [drafts one email, waits for your OK on the wording]
        [writes 10 emails, makes Gmail compose links + a send-queue page]
        warning: email 7 names a day ('Tuesday'); it may land on another day for them
        Fixed. Open each link, check it, and Schedule send.

You:    [opens 10 tabs, reads, presses Schedule send]

Claude: [checks Gmail: 10 scheduled, 0 duplicates, 0 bounces]
        Follow-up 1 is due on the 15th. I'll check for replies first.
```

The agent searched, scored, wrote and checked. You decided who to email, what it said, and when it went.

## The loop

astack is a process, not a pile of scripts. The skills follow the order a freelance business runs in:

**Find leads → Reach out → Deliver → Get paid → Run the admin**

| Skill | Use it when | What it does |
|-------|-------------|--------------|
| [`find-leads`](skills/find-leads/SKILL.md) | You need clients | Searches YouTube for active creators in your niche. Scores each 0-100 on size, reachability, need and budget, with the evidence and a pitch angle. Claude reviews the shortlist. Exports to CSV or Google Sheets. Never contacts anyone. |
| [`cold-email`](skills/cold-email/SKILL.md) | You have leads to email | Finds contact addresses a business publishes (and checks they can receive mail). Writes honest emails with your postal address and an opt-out. Turns them into Gmail compose links and a send queue. You press Send. Then it verifies what went out and runs day-3 and day-7 follow-ups. |
| [`drive-share`](skills/drive-share/SKILL.md) | You're delivering files | Uploads files and folders to Google Drive through your own signed-in browser, with no API key. You share. Then it opens every link as a stranger would, so a client never hits "request access". |
| [`buy`](skills/buy/SKILL.md) | You need to buy something | A shopping agent that never pays. It compares Amazon and other shops on total price, delivery and ratings, and checks unknown shops for fake-shop signs. It adds only the item you picked, re-checking the price at the click, and logs it. You press Buy. Works with any Amazon store; fully tested in the Netherlands ([where it works](skills/buy/SKILL.md#where-it-works)). |

Coming next: `freelance-admin` (hours, invoices, expenses) with made-up example data.

## The rules every skill follows

From [ETHOS.md](ETHOS.md):

1. **The human presses the button.** Send, Buy, Share, File: the agent prepares, you commit.
2. **Never delete.** The agent lists; you remove.
3. **Ask before you spend.** State the cost in numbers, then ask.
4. **Scripts do the work, SOPs hold the knowledge.**
5. **Fix, retest, write it down.**
6. **Decide how you'll judge it before you start.**
7. **Always give one next step.**
8. **Secrets live in `.env`, nowhere else.**

What the skills never do is in [SECURITY.md](SECURITY.md).

## Build stories

Every skill has a story: the problem, what I built, what broke, and what I learned.

- [find-leads](docs/find-leads.md): 1,427 channels searched → 100 leads, and why YouTube's language tags can't be trusted
- [cold-email](docs/cold-email.md): what 16 emails and one "no" taught me about outreach
- [drive-share](docs/drive-share.md): getting past a native file picker, and why sharing stays manual
- [buy](docs/buy.md): putting the guardrail where the money is

## Tests

Each skill ships offline tests, with no API calls, browser or network: 69 in total.

```bash
cd ~/astack/skills/find-leads && FIND_LEADS_DIR=$(mktemp -d) python3 -m unittest discover -s scripts -p "test_*.py"
cd ~/astack/skills/cold-email && python3 -m unittest discover -s scripts -p "test_*.py"
cd ~/astack/skills/drive-share && python3 -m unittest discover -s scripts -p "test_*.py"
cd ~/astack/skills/buy && python3 -m unittest discover -s scripts -p "test_*.py"
```

`find-leads` needs its packages first: `pip install -r skills/find-leads/requirements.txt`.

## Credits

The format follows [gstack](https://github.com/garrytan/gstack) by Garry Tan and Lauren Tan's pstack ([standalone mirror](https://github.com/backnotprop/pstack)): skills as plain Markdown, a process rather than a toolbox, and the principles written down.

## License

MIT. See [LICENSE](LICENSE). Fork it, change it, make it yours.
