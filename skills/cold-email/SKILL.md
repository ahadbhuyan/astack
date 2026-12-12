---
name: cold-email
description: Plan and run a small, honest cold-email outreach from the user's own Gmail to businesses or creators. Finds the contact address a business publishes (and checks it can receive mail), writes emails with an honest sender line, postal address and opt-out, turns them into Gmail compose links plus a send-queue page so the user checks and schedules every send, verifies what went out, and runs day-3 and day-7 follow-ups. Never sends anything itself. Use when the user says "cold email", "outreach", "email these leads", "find their contact email", "follow up", or "did my emails go out". Works with any lead list, including find-leads' leads.csv.
---

# Cold email outreach

A small outreach run, done properly: 30-50 emails to people who might buy, each one checked and sent by you.

Learned the hard way. The first run was 16 emails to small online shops: 1 bounce, 1 reply, and that reply was a no from a support inbox. Every rule below comes from that run or the next one. The story is in `docs/cold-email.md` in the astack repo.

## Hard rules
1. **The user presses Send.** This skill writes emails and builds Gmail compose links. It never sends, schedules or replies, even when asked to. Opening the link and clicking Send or Schedule send is the user's job (astack ETHOS, rule 1).
2. **Only addresses the business publishes.** Never guess an address (name@domain) or buy a list.
3. **"No" or "delete" ends it.** Never email that person again. On "delete", erase their contact from every file.
4. **Show the first email of every new template** and get an OK before making links.

## 0. Before the first email
- **Write the success rule and the review date first**, for example: "2 positive replies out of 30 by the 20th, or I change the offer." Save it at the top of the tracker.
- **Plan 30-50 emails.** 16 was too few to tell whether the offer or the emails were the problem.
- **Sender details.** Ask the user for: their real name, a one-line role ("video editor"), the Gmail account to send from, and a **postal address** for the footer. US law (CAN-SPAM) and Canada (CASL) require a valid postal address in commercial email, and most EU countries expect the sender to be identifiable. A PO box or virtual mailbox works. Never invent one. Rules differ by country, so this isn't legal advice: check the recipient's country if unsure.

## 1. Find the contact
- **Leads from find-leads:** use the `Email` column of `find-leads/leads.csv`. When it's empty, the "Best contact route" column says where to look by hand.
- **Businesses with a website:** `python3 ~/.claude/skills/cold-email/scripts/find_contacts.py <domain> [...]` checks the home, contact, FAQ and policy pages. It also decodes Cloudflare-hidden emails and prints owner and address lines.
- **"NO MAIL SERVER" means the address will bounce.** Skip it, and don't guess another.
- The owner and address lines show the country, and whether a big company owns the brand.
- **Support inboxes treat sales email as noise.** One replied "this inbox is strictly for customer service." Look for a founder, marketing or partnerships address first.
- Record where you found each address (`contact_src`). The email says so.

## 2. Write the emails
Every email needs:
- the sender's real name and role (honest sender, honest subject line);
- one specific, personal first line, such as their latest video, product or episode;
- one clear offer, ideally with something free and small to look at;
- the postal address;
- one line saying where the contact was found and that it's used only for this offer;
- an easy opt-out, for example: Reply "delete" and I'll erase your address. For Canadian recipients, add: or "unsubscribe".

Keep it under 120 words. Don't name a weekday or say "today" or "tomorrow": a scheduled send can land on a different day in their time zone.

Write `emails.json` as `[{"name", "to", "subject", "body"}]`, then:
```bash
python3 ~/.claude/skills/cold-email/scripts/compose_links.py emails.json send_queue.html --account <sender gmail>
```
It stops on missing fields or bad addresses, and warns about a missing opt-out, a weekday or a duplicate address. Give the user `send_queue.html`, or the links.

## 3. Hand-off: the user sends
For each email, the user:
1. Opens the link and reads the email.
2. Clicks the arrow next to Send, then **Schedule send**.
3. Picks a weekday time that's morning for the recipient (US East Coast: 14:00-16:00 in Central Europe).
4. Keeps the tab open until Gmail says "Send scheduled". Closing it early lost sends.

## 4. Verify, don't trust
With a Gmail connector or the Gmail website, check:
- `in:scheduled` and `in:sent`: match each `to`. Read metadata only; there's no need to open other mail.
- **Duplicates:** the same email scheduled twice happened once. Give the user the scheduled email so they can cancel the extra one.
- `from:mailer-daemon` for bounces. Mark those leads `no-contact`.

## 5. Follow-ups
- **Day 3:** a short follow-up adding one new piece of value, such as a second sample or a quick idea for them.
- **Day 7:** a last note that says it's the last one. Then stop.
- Move a follow-up that lands on a weekend to Monday.
- **Always check for replies first.** Automatic tickets ("[Request received]", helpdesk auto-replies) aren't replies. A person replied: stop following up and answer them.
- Check `in:sent` before a follow-up round, in case another session already sent it.
- A compose link starts a new thread, so give the subject "Re: <original subject>".

## 6. Track it
One row per lead in `outreach.csv`: copy `outreach.example.csv` to start, or use a spreadsheet with the same columns.

Statuses: `new`, `contacted`, `follow-up-1`, `follow-up-2`, `replied`, `call`, `client`, `declined`, `no-contact`, `no-reply`.

On the review date, compare the result with the success rule. If it's short, change one thing (the niche, the offer or the first line), not everything.

## Tests
`cd ~/.claude/skills/cold-email && python3 -m unittest discover -s scripts -p "test_*.py"`: 7 offline tests.
