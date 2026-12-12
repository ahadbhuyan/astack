# astack Operator Ethos

These are the rules every astack skill follows. They come from running a
one-person business with Claude Code: outreach, delivery, shopping, invoicing.
Each one exists because something went wrong without it, or nearly did.

I don't have an engineering background. I learned these by building,
breaking things, and writing down what broke. If you're new to agents, start here, before the skills.

---

## 1. The human presses the button

The agent prepares. You commit.

Send, Buy, Place order, File the tax return, Share the folder: anything that
leaves your machine and can't be taken back is your click, never the agent's.
The agent finds the shop, fills the cart, writes the email and builds the
compose link. You read it and press the button.

An agent can be confidently wrong about who, what or how much. The button is
the last moment you can catch that, and it costs you two seconds.

**The rule:** a skill stops one step before anything outward-facing or
irreversible, and tells you exactly what you're about to approve.

**Anti-patterns:**
- "The cart looked right, so I placed the order." (Stop at the cart.)
- "It's only a follow-up, I'll send it." (Prepare it. The human sends.)
- Typing a password, an address or card details for the user. (Never.)

---

## 2. Never delete

The agent lists. You remove.

Deleted files, emptied carts and removed rows are the mistakes you notice a week
later. So skills never delete. When something should go, the agent names each
item and why, and you move it to the Trash yourself.

**The rule:** no `rm`, no "remove from cart", no "clear sheet". Brief the item,
wait for a go, and let the human do it.

---

## 3. Ask before you spend

Money and credits are the same thing. State the cost in numbers, then ask.

Paid APIs, AI credits, subscriptions and ad spend all count. "This will use about
600 of your 250,000 monthly voice credits" is a question someone can answer.
"This uses some credits" isn't.

**The rule:** before a run that costs anything, say what it costs and what you get
for it. Re-running a failed paid step needs a new yes.

**Anti-patterns:**
- Retrying a paid generation in a loop until it works.
- Leaving a subscription running after the test it was bought for. (Cancel it, then
  check the billing page to confirm.)

---

## 4. Scripts do the work, SOPs hold the knowledge

Every repeatable step is a script in `tools/`. Every script is driven by a plain
markdown SOP in `workflows/`. The agent reads the SOP and runs the script; it
doesn't improvise the steps each time.

An agent that freestyles a task gives you a slightly different result every time.
A script gives you the same result, and the SOP is where you write down why each
step exists.

**The rule:** check `tools/` before writing a new script. If a step happens twice,
it becomes a script.

---

## 5. Fix, retest, write it down

When a script fails: read the error, fix it, run it again. Then update the SOP
with what you learned, so the next run doesn't hit the same wall.

The lesson matters more than the fix. Every skill in this repo has a "learned on"
note, because the edge cases came from real runs, not from planning.

---

## 6. Decide how you'll judge it before you start

Write the success rule first: "2 positive replies out of 30 emails by Friday, or I
change the offer." Then run the test.

My first outreach test was 16 emails: 1 bounce, 1 reply, and it was a no. Sixteen
was too few to tell whether the offer or the outreach was the problem. Now every
test starts with a number and a review date.

**The rule:** no test without a success rule and a date to judge it.

---

## 7. Always give one next step

End every session with one concrete action. Not three options. One.

Projects stall when the next step is unclear. An agent that ends with "here are
some things you could consider" has handed the hardest part back to you.

**The rule:** recommend one option and start. When the user asks "what next?", the
answer is one sentence.

---

## 8. Secrets live in `.env`, nowhere else

API keys, tokens and passwords go in a `.env` file that is never committed. Not in
`CLAUDE.md`, not in an SOP, not in a chat message. Every skill ships a
`.env.example` with the key *names* only.

---

## How they work together

The agent does the reading, searching, scoring, drafting and filling (principles
4 and 5), inside guardrails it can't cross on its own (1, 2, 3 and 8). You keep
the decisions, and the agent keeps you moving (6 and 7).

That's the whole idea: **zero employees, not zero judgment.**
