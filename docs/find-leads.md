# Build story: find-leads

## The problem
I was testing a service for YouTube creators. The hard part wasn't doing the work. It was knowing who to email. Searching YouTube by hand gives you giant channels with teams, dead channels, or channels with no way to contact them.

## What I built
A five-step pipeline that Claude Code runs from a written workflow:

```
discover → enrich → score → review → export
  search    subs,     0–100    Claude     CSV or
  keywords  uploads,  score    checks     Google
            emails    + why    the list   Sheet
```

- **Discover:** search 40 long-tail keywords for videos from the last 30 days, so every channel is active.
- **Enrich:** subscriber counts, the last 50 uploads, the creator's email, and whether they reply to comments.
- **Score:** hard filters (size band, activity, language), then points for size, reachability, need, activity, momentum and budget.
- **Review:** Claude reads the shortlist against a checklist and removes brands, clip channels and wrong niches. It gets no tools, only text in and JSON out, so a channel description can't tell it to do anything.
- **Export:** each lead gets its email, the evidence behind its score and a suggested pitch angle.

The whole run uses the free YouTube API tier (about 5,500 of 10,000 daily units) and costs nothing.

## What broke, and what I changed
- **A filter killed good leads.** I dropped channels that post "mostly Shorts". It turned out weekly one-hour podcasts post lots of Short clips too. Now only the long-form rate counts.
- **"Podcasts" that aren't.** Podcast searches return many English-lesson channels. I added a content blocklist.
- **YouTube's language tags are wrong.** Hindi and Urdu channels were tagged as English. I added a detector for Hindi and Urdu written in English letters. It still can't hear the audio, so checking by hand stays in the workflow.
- **Guests' emails looked like the creator's.** Podcast descriptions list their guests' contact details. Now an email must repeat across videos or match the channel's name.
- **Some creators say no up front:** "Not looking for an editor". Those are now filtered automatically.
- **Automating the review.** Claude's review kept 92 of the same 100 leads as my review by hand. That was close enough to automate, with a "verify before pitching" note on anything it wasn't sure of.

## What I learned
- **Write the lesson into the workflow, not your memory.** Every fix above is a line in `workflow.md`, so the next run doesn't hit the same wall.
- **Scores are guesses until people reply.** The weights started as educated guesses. The workflow ends with a feedback loop: after 50+ pitches, compare reply rates by signal and move the weights.
- **Cache everything that costs quota.** Every API answer is saved for 7 days. When a run stops on quota, the re-run picks up where it left off for free.
