# Build story: buy

## The problem
Small purchases eat time: a cable, a lotion, a desk lamp. Each one means an hour of tabs comparing ratings, delivery dates and prices, and wondering whether a cheap shop is even real. I wanted to hand that hour to an agent without handing it my bank card.

## What I built
```
task → search → check shops → shortlist + one pick → YOU pick → add to cart → YOU press Buy → confirm + log
```
- `amazon_search.py` and `amazon_cart.py` read Amazon in my own signed-in browser (Aside): results, product details, the basket and my orders.
- `amazon_cart.py add` is the only script that changes anything. It re-reads the price on the same page where it clicks "Add to basket", refuses if the price is above my limit, then reads the basket back to prove the item is there.
- `shop_check.py` judges an unknown webshop the way I would, only faster. It looks at domain age, Trustpilot, the company and VAT numbers on the site, and whether there's a return policy, then says OK, CAUTION or AVOID with the reasons.
- `purchase_log.py` keeps every add in a CSV, so "what did I spend this month?" is one command.

I've used it for my own purchases since November 2026.

## The safety design
Money is where an agent mistake actually costs something, so the guardrails are part of the code, not just a polite request in the prompt:
- **No checkout, ever.** The agent can fill a cart. It can't open the checkout, press Buy or type an address or card number.
- **My pick is the yes for one add.** Nothing goes into a cart before I choose it.
- **The price is checked at the moment of the click,** not from the search 10 minutes earlier. If the price went up, the add is refused and I'm told the new price.
- **A budget per task** (€50 including delivery by default), and a question before anything recurring.
- **The agent never removes cart items.** If I put something there, it mentions it, and I remove it.

## What broke, and what I changed
- **Prices in the wrong format.** My browser shows Amazon.nl in English, so "€1,299.00" instead of "€ 1.299,00". The price parser now reads both, and the tests cover both.
- **A shop "registered in 1986".** `whois` for a .nl domain prints when the .nl extension itself was created. Domain age now comes from RDAP, the registry's own record.
- **The wrong unit price.** A "(€X/100 ml)" on a product page can belong to a "customers also viewed" item further down. The unit price is now read from the main price box only.
- **Titles cut in half.** Beauty and fashion results split the brand and the product name into two titles. The search joins them.
- **Amazon moved the cart total** to a new element. The tool reads both the old and the new place.
- **Only the last 10 orders were visible.** Added year and page options to read older orders.
- **It only worked in the Netherlands.** The shop check counted a missing Dutch company number against every shop, so a good US or UK shop looked suspicious. Now company details only count on EU domains, where the law requires them. A shop anywhere with no details and no reviews still fails. Prices show in the store's own currency, and US-style order dates are read too.
- **It only ran on new Python.** While packaging it for this repo, a test run on the Python that ships with macOS found one line that only works on Python 3.12+. Fixed, and the tests now run on both.

## What I learned
- **Put the guardrail where the risk is.** The price check sits inside the same browser script that clicks the button, because that's the only moment the price matters.
- **Read it back.** "I clicked Add" isn't "it's in the basket". The tool checks the basket every time.
- **Test on the oldest machine you support.** My Mac had a new Python. A stranger's might not.
