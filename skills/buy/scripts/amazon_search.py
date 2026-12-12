#!/usr/bin/env python3
"""amazon_search: search Amazon (amazon.nl unless AMAZON_SITE says otherwise) in the Aside browser (read-only) and print the top results.

Usage:
  amazon_search.py "usb c kabel"                    top 10 results, any price
  amazon_search.py "usb c kabel" --max 50            hide results above 50 (in the store's currency)
  amazon_search.py "bureaulamp" --top 15 --no-ads    also hide sponsored results
  amazon_search.py "bureaulamp" --sort reviews       Amazon's "best reviewed" order (or: price)

Prints a numbered table (ASIN, price, rating, reviews, Prime, ad, delivery, title) and saves all
results to .tmp/search_<query>_<time>.json. It opens one search page in its own tab and only reads
it; it never clicks anything. Exit codes: 0 ok, 1 no results or blocked, 2 Aside not available.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import AMAZON, CUR, SITE, TMP, AsideError, parse_count, parse_eur, parse_rating, run_js, signed_in  # noqa: E402

SORTS = {"relevance": "", "reviews": "review-rank", "price": "price-asc-rank"}
SCRIPT = """
const A = __ARGS__;
const pg = await openTab("about:blank");
await pg.goto(A.url);
await new Promise(r => setTimeout(r, A.wait));
const data = await pg.evaluate(() => {
  const txt = el => el ? el.textContent.trim().replace(/\\s+/g, " ") : null;
  const items = [...document.querySelectorAll("div[data-component-type='s-search-result'][data-asin]")]
    .filter(d => d.getAttribute("data-asin"))
    .map(d => {
      // The count is a label like "47,168 ratings" / "47.168 beoordelingen" (the visible text is "(47.1K)").
      const rev = [...d.querySelectorAll("[aria-label]")].find(e => /^[\\d.,]+\\s*(ratings?|beoordeling)/i.test(e.getAttribute("aria-label")));
      // Beauty/fashion results have two h2s: the brand and the product name. Keep both.
      const hs = [...d.querySelectorAll("h2")].map(txt).filter(Boolean).sort((a, b) => b.length - a.length);
      return {
        asin: d.getAttribute("data-asin"),
        title: hs.length ? hs.slice(1).filter(h => !hs[0].includes(h)).concat(hs[0]).join(" ") : null,
        price: txt(d.querySelector(".a-price:not([data-a-strike='true']) .a-offscreen")),
        rating: txt(d.querySelector(".a-icon-alt")),
        reviews: rev ? rev.getAttribute("aria-label") : null,
        sponsored: /Gesponsord|Sponsored/.test(d.innerText),
        prime: !!d.querySelector("i.a-icon-prime, [aria-label='Amazon Prime']"),
        delivery: txt(d.querySelector("[data-cy='delivery-recipe']")),
      };
    });
  return JSON.stringify({
    url: location.href,
    captcha: !!document.querySelector("form[action*='validateCaptcha']"),
    greet: txt(document.querySelector("#nav-link-accountList-nav-line-1")),
    items,
  });
});
console.log("OUT_JSON=" + data);
try { await closeTab(pg); } catch (e) { console.log("CLOSE_WARN=" + e.message); }
console.log("GSTACK_STEP_OK");
"""


def search_url(query: str, sort: str) -> str:
    url = AMAZON + "/s?k=" + urllib.parse.quote_plus(query)
    return url + (f"&s={SORTS[sort]}" if SORTS[sort] else "")


def clean(raw: list[dict]) -> list[dict]:
    out = []
    for r in raw:
        out.append({
            "asin": r["asin"],
            "title": (r.get("title") or "").strip(),
            "price": parse_eur(r.get("price")),
            "rating": parse_rating(r.get("rating")),
            "reviews": parse_count(r.get("reviews")),
            "prime": bool(r.get("prime")),
            "sponsored": bool(r.get("sponsored")),
            "delivery": (r.get("delivery") or "").strip(),
            "link": f"{AMAZON}/dp/{r['asin']}",
        })
    return out


def pick(items: list[dict], max_price: float | None, no_ads: bool, top: int) -> list[dict]:
    seen, out = set(), []
    for it in items:
        if it["asin"] in seen:
            continue
        seen.add(it["asin"])
        if no_ads and it["sponsored"]:
            continue
        if max_price is not None and (it["price"] is None or it["price"] > max_price):
            continue
        out.append(it)
    return out[:top]


def short_delivery(text: str) -> str:
    """'FREE delivery Fri 6 Nov on your first order shipped by Amazon.Or fastest ...' -> 'FREE Fri 6 Nov (1st order)'."""
    t = re.split(r"\.?\s*Or fastest|\.?\s*Of snelste", text)[0]
    t = re.sub(r"on your first order.*|bij je eerste bestelling.*", "(1st order)", t)
    return re.sub(r"\s*(delivery|bezorging|levering)\s*", " ", t).strip()


def table(rows: list[dict]) -> str:
    lines = [f"{'#':>2}  {'ASIN':<10}  {CUR.strip():>7}  {'★':>3}  {'reviews':>7}  {'P':1}  {'ad':2}  {'delivery':<30}  title"]
    for i, r in enumerate(rows, 1):
        price = f"{r['price']:.2f}" if r["price"] is not None else "-"
        rating = f"{r['rating']:.1f}" if r["rating"] is not None else "-"
        reviews = str(r["reviews"]) if r["reviews"] is not None else "-"
        lines.append(f"{i:>2}  {r['asin']:<10}  {price:>7}  {rating:>3}  {reviews:>7}  {'P' if r['prime'] else ' '}  "
                     f"{'ad' if r['sponsored'] else '  '}  {short_delivery(r['delivery'])[:30]:<30}  {r['title'][:70]}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query")
    ap.add_argument("--max", type=float, help="hide results above this price in euros")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--no-ads", action="store_true", help="hide sponsored results")
    ap.add_argument("--sort", choices=SORTS, default="relevance")
    ap.add_argument("--wait", type=int, default=4000, help="ms to let the page load")
    a = ap.parse_args(argv)

    try:
        data = run_js(SCRIPT, {"url": search_url(a.query, a.sort), "wait": a.wait})
    except AsideError as e:
        print(e)
        return 2
    if data.get("captcha"):
        print(f"Amazon showed a robot check. Open {SITE} in Aside, solve it once, then rerun.")
        return 1

    items = clean(data.get("items", []))
    TMP.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", a.query.lower()).strip("-")[:40]
    out = TMP / f"search_{slug}_{dt.datetime.now():%Y%m%d-%H%M}.json"
    out.write_text(json.dumps({"query": a.query, "url": data.get("url"), "items": items}, indent=1, ensure_ascii=False))

    rows = pick(items, a.max, a.no_ads, a.top)
    si = signed_in(data.get("greet"))
    print(f"Query: {a.query}  |  {len(items)} results on the page, {len(rows)} shown"
          + (f" (≤ {CUR}{a.max:g})" if a.max is not None else "")
          + f"  |  Amazon sign-in: {'yes' if si else 'no' if si is False else 'unknown'}")
    if not rows:
        print("Nothing matched. Try other words (Dutch and English), or a higher --max.")
        return 1
    print(table(rows))
    print(f"Saved: {out.relative_to(Path.cwd()) if out.is_relative_to(Path.cwd()) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
