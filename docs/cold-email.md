# Build story: cold-email

## The problem
I tested a small service: re-cutting the hooks of small online shops' video ads. I made a free sample for each shop, and then had to get it in front of someone who decides. That meant finding a real contact address, writing an email that's honest and legal, sending it at a sensible time, and following up without being annoying. All of that from my own Gmail, on evenings after work.

## What I built
A skill that does everything except press Send:

```
find contact → write email → compose links → YOU send → verify → follow up → track
 published      honest        Gmail links +   schedule    sent,      day 3,       one row
 addresses      footer,       send-queue      send in     bounces,   day 7,       per lead
 only           opt-out       page            Gmail       duplicates then stop
```

- `find_contacts.py` reads a business's own contact and policy pages for the addresses it publishes. It also checks that the domain can receive mail at all.
- `compose_links.py` turns the drafted emails into Gmail compose links and one page to work through. It refuses broken input, and warns when an email has no opt-out or names a weekday.
- The skill tells Claude how to verify what went out, catch bounces and duplicates, and when to stop following up.

## What broke, and what I changed
- **16 emails told me nothing.** 1 bounced, 1 replied, and that reply was a no. With so few, I couldn't tell whether the offer or the emails were the problem. Now every run starts with 30-50 emails and a written success rule.
- **The one reply came from a support inbox:** "this inbox is strictly for customer service." Sales emails to support are noise. Now the skill looks for a founder, marketing or partnerships address first.
- **A bounce from a domain with no mail server.** The contact finder now checks that a domain can receive mail and flags anything that will bounce. It never guesses another address.
- **Sends went missing.** Closing the Gmail tab before "Send scheduled" appeared lost the email. In another round, one email got scheduled twice. Now the hand-off says to keep the tab open, and a verify step matches every scheduled and sent email against the list.
- **Time zones move the day.** A send scheduled for early morning in Europe arrives the previous evening in the US, so "this Tuesday" can be wrong by the time it's read. Emails now never name a day, and the script warns if one does.

## Why the agent never presses Send
It could have been automated. I chose not to. A cold email goes out under your name, to a stranger, and can't be taken back. Claude finds, writes, checks and tracks. I read each email and press the button. That costs about ten seconds an email, and it's the cheapest quality check there is.

## What I learned
- **The hard part is finding buyers, not making the work.** "Make money with AI" videos sell the easy part.
- **Pay for tools after the first yes, not before.** I paid for a tool before anyone replied, and never used it.
- **Reach someone who decides.** One founder's address is worth ten support inboxes.
- **Custom samples don't scale on a few hours a week.** Pick an offer where the free sample takes minutes, not an evening.
