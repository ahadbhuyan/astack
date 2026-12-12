---
name: buy
description: A shopping agent that never pays. Turns "I need X for Y" into the right item in your cart. It searches Amazon (amazon.nl by default) and other shops, checks unknown shops for fake-shop signs, backs its pick with ratings, delivery and evidence, adds only the item you picked, and logs it. You press Buy. Works with any Amazon store; fully tested in the Netherlands. Use when the user asks to buy, order or find a product ("I need X", "find me a good X", "add it to my cart"), says they ordered or paid, or asks what they spent on shopping.
---

# Buy something

Shopping takes an hour of tabs: comparing ratings, delivery dates and prices, and wondering whether a cheap shop is real. This skill does that hour. It stops at the cart.

## Needs
- **The [Aside](https://aside.com) browser** (macOS), signed in to your Amazon account. The scripts drive it with `aside repl`. If Aside isn't running, open it and rerun.
- Python 3.9+, standard library only, so there's nothing to install.
- Optional: `AMAZON_SITE` picks the store, e.g. `amazon.com` or `amazon.co.uk` (default `amazon.nl`). The currency follows the store, and `BUY_CURRENCY` overrides it. `BUY_DIR` sets the work folder, which defaults to `./buy/`. Your purchase log and raw results live there, never in the skill.

## Where it works
| | Netherlands | Other EU | US, UK and elsewhere |
|---|---|---|---|
| Amazon search, check, cart, add | tested | should work (same page layout), untested | should work, untested |
| Reading your orders (`orders`) | tested (English and Dutch pages) | English pages only | English pages, US and UK date formats |
| Shop check: domain age, Trustpilot, return policy | tested | yes | yes |
| Shop check: company and VAT number | KvK and VAT | VAT (DE, BE, NL formats) | not required: these rules don't apply there |
| Known-shop list | Dutch and EU retailers | partly | Amazon's own stores only |

If you use it outside the Netherlands, run `check` and `show` (read-only) first. Please report what breaks.

## Hard rules
1. **Never pay.** Never open the checkout, press Buy / Place order / Bestelling plaatsen, type an address, payment details or a password, or create an account. The user does all of that (astack ETHOS, rule 1).
2. **Nothing goes into a cart until the user picks it.** Their pick is the yes for that one add.
3. **Never remove items** the user put in a cart. Mention them; the user removes them.
4. **Unknown shops get checked.** Offer only shops that `shop_check.py` rates OK, or big known retailers. Offer a CAUTION shop only with its reasons shown and the user's clear OK. Never use an AVOID shop.
5. **Budget: 50 per task** (in the store's currency) including delivery, unless the user sets another. Ask before going above it, and before anything recurring (subscriptions, "subscribe & save").

## Tools
Run them from the project folder, with `S=~/.claude/skills/buy/scripts`.

| Tool | What it does |
|---|---|
| `python3 $S/amazon_search.py "<words>" --max 50 --no-ads` | Top results: price, rating, number of ratings, delivery. Read-only. |
| `python3 $S/amazon_cart.py check <ASIN>` | One product: price, seller, who ships, stock, delivery. Read-only. |
| `python3 $S/amazon_cart.py show` | What's in the basket now, sign-in status, and how far it is from free delivery. Read-only. |
| `python3 $S/amazon_cart.py add <ASIN> --max <budget left> --task "<task>"` | Re-reads the price on the product page, adds **one** item only if it's within `--max`, reads the basket back and logs it. Only after the user's pick. |
| `python3 $S/amazon_cart.py orders [--n 3] [--mark]` | The latest orders. `--mark` sets matching `in_cart` log rows to `bought`. `--year YYYY --page N` reads older ones. |
| `python3 $S/shop_check.py <domain or link>` | Is another webshop safe? It checks domain age, Trustpilot and the return policy, plus company and VAT numbers for EU shops, then gives OK / CAUTION / AVOID with reasons. Read-only. |
| `python3 $S/purchase_log.py add / status / month` | The purchase log (`buy/purchases.csv`) and monthly totals. |

## Steps
1. **Understand the task.** If something important is unclear (what it's for, must-haves, deadline), ask at most two questions. If the user can't answer right now, decide, and say which assumptions you made. Restate the task in one line, with the budget.
2. **Search Amazon.** Try 1-3 searches, in English and the local language. The top line says whether the user is signed in to Amazon in Aside. If not, tell them early: they sign in themselves, or the cart ends up as a guest cart.
3. **Look outside Amazon when it can matter.** Always do this for electronics and anything over €20:
   - check the same model on a price comparison site (Tweakers in the Netherlands, idealo in Germany, PriceSpy in the UK), a big retailer, or a specialist shop;
   - compare the **total with delivery** and the **delivery date**, not just the price;
   - run `shop_check.py` on every shop that isn't a big known retailer (rule 4).

   For skin, health or food items, first find what the evidence says matters (an ingredient or a spec), pick products that have it, and cite the sources.
4. **Shortlist and recommend.** Pick 2-3 options, or 5 when asked for a list. A good pick has:
   - 4.3★ or more from 200+ ratings (fewer is fine for niche items, so say so);
   - a seller that is Amazon, the shop itself, or a well-rated marketplace seller;
   - a total within budget, delivered before the deadline;
   - no "sponsored" label, unless it's clearly the best.

   Run `amazon_cart.py check` on each Amazon option. Show a small table: option, size and price per unit, total with delivery, rating (number of ratings), delivery date, shop or seller, link, and one line on why. **Recommend one.** Wait for the pick.
5. **Add to cart.**
   - First run `amazon_cart.py show`. It gives the sign-in status, what's already there (don't add it twice) and the free-delivery line. If a small add-on would cross the free-delivery threshold, suggest it.
   - **Amazon:** `amazon_cart.py add <ASIN> --max <budget left> --task "<task>"`, once per item, with the budget that's left.
   - **Another shop:** in Aside, open the product page, click "add to cart", read the cart back, and stop there. Then run `purchase_log.py add --task ... --item ... --id <short-id> --price ... --shop <domain>`.
6. **Hand over.** Tell the user what's in the cart, the total, and where it is. Mention any other items already in the cart. Then: "Check it and press Buy when you're happy."
7. **Check it went through.** When the user says they ordered: run `amazon_cart.py orders --mark`. For other shops, look for the order confirmation in their email, then run `purchase_log.py status <id> bought`. If they decided not to buy: `status <id> skipped`.
8. **Monthly review:** `purchase_log.py month` shows this month's spending.

## When things go wrong
- **Robot check:** ask the user to open Amazon in Aside and solve it once, then rerun.
- **`add` says the price is above the limit:** the price changed since the search. Tell the user the new price and ask.
- **No "Add to basket" button:** the item is out of stock, or only other sellers have it. Pick another option.
- **"FREE ... (1st order)" in the delivery column:** that's the signed-out first-order offer. After the user signs in, check the delivery cost again.
- **Marketplaces (Amazon, bol.com):** check the seller. Prefer "sold by Amazon" or "verkoop door bol".

## Learnings
- Aside shows Amazon.nl in English, so prices look like "€1,299.00". The parser handles both Dutch and English formats.
- The number of ratings is in a label like "47,168 ratings"; the visible text is "(47.1K)".
- `whois` for .nl prints the date the .nl extension was created (1986), not the shop's. Use RDAP (rdap.org) for the domain's real registration date. .de domains don't publish one.
- Beauty and fashion results carry two titles (brand, then product name); the search joins them.
- A "(€X/100 ml)" found anywhere on a product page can belong to a "customers also viewed" item. Read the unit price from the main price box only.
- The cart subtotal moved to `#sc-subtotal-amount-buybox` on the current cart page; the tool reads both places.
- `orders` reads one page (10 orders) at a time. Use `--year` and `--page` for older ones.

## Tests
`cd ~/.claude/skills/buy && python3 -m unittest discover -s scripts -p "test_*.py"`: 18 offline tests (price parsing, order matching, shop verdicts, the log). The browser tools are read-only except `add`, so test them live with `check` and `show` first.
