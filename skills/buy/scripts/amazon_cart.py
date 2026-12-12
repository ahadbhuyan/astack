#!/usr/bin/env python3
"""amazon_cart: check an Amazon product, read the basket, or add one item to it (Aside browser).

Usage:
  amazon_cart.py check B07PLSDPYN                      read-only: title, price, seller, delivery, stock
  amazon_cart.py show                                  read-only: what is in the basket + subtotal + free-delivery line
  amazon_cart.py orders [--n 3] [--mark]              read-only: latest orders (date, total, status, items);
                                                       --mark sets matching in_cart log rows to bought
  amazon_cart.py orders --year 2025 --page 2 --n 10    read-only: older orders (10 per page, page 1 = newest)
  amazon_cart.py add B07PLSDPYN --max 50 --task "phone cable"
                                                       adds ONE of the item, then reads the basket back

`add` runs only after the user picked the item. It re-reads the price on the product page first and
refuses when the price is missing or above --max, when there is no "Add to basket" button, or when
Amazon shows a robot check. It logs the add in purchases.csv (status in_cart). It never opens the
checkout and never presses Buy: the user does that.
Exit codes: 0 ok, 1 refused or not found, 2 Aside not available.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (AMAZON, CUR, SITE, AsideError, money, log_add, log_rows, log_write, parse_count, parse_eur,  # noqa: E402
                    parse_rating, run_js, signed_in)

BASE = AMAZON
CART_URL = BASE + "/gp/cart/view.html"
ORDERS_URL = BASE + "/gp/css/order-history"

READ_PRODUCT = r"""() => {
  const q = s => document.querySelector(s);
  const txt = el => el ? el.textContent.trim().replace(/\s+/g, " ") : null;
  const first = (...sels) => { for (const s of sels) { const t = txt(q(s)); if (t) return t; } return null; };
  const pop = q("#acrPopover");
  return {
    url: location.href,
    captcha: !!q("form[action*='validateCaptcha']"),
    greet: txt(q("#nav-link-accountList-nav-line-1")),
    title: txt(q("#productTitle")),
    price: first("#corePrice_feature_div .a-price .a-offscreen", "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
                 "#apex_desktop .a-price .a-offscreen", "#price_inside_buybox", "#newBuyBoxPrice"),
    availability: txt(q("#availability")),
    seller: first("#merchantInfoFeature_feature_div .offer-display-feature-text-message", "#sellerProfileTriggerId", "#merchant-info"),
    shipper: first("#fulfillerInfoFeature_feature_div .offer-display-feature-text-message"),
    delivery: first("#mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE", "#mir-layout-DELIVERY_BLOCK", "#deliveryBlockMessage"),
    rating: (pop && pop.getAttribute("title")) || txt(q("#acrPopover .a-icon-alt")),
    reviews: txt(q("#acrCustomerReviewText")),
    canAdd: !!q("#add-to-cart-button"),
  };
}"""

READ_CART = r"""() => {
  const txt = el => el ? el.textContent.trim().replace(/\s+/g, " ") : null;
  const root = document.querySelector("#sc-active-cart") || document;
  const items = [...root.querySelectorAll("div.sc-list-item[data-asin]")]
    .filter(d => !d.closest("#sc-saved-cart"))
    .map(d => ({
      asin: d.getAttribute("data-asin"),
      title: txt(d.querySelector(".sc-product-title .a-truncate-full")) || txt(d.querySelector(".sc-product-title")),
      price: d.getAttribute("data-price"),
      qty: d.getAttribute("data-quantity"),
    }));
  return {
    captcha: !!document.querySelector("form[action*='validateCaptcha']"),
    greet: txt(document.querySelector("#nav-link-accountList-nav-line-1")),
    subtotal: txt(document.querySelector("#sc-subtotal-amount-activecart, #sc-subtotal-amount-buybox")),
    freeShip: ((document.querySelector("#sc-buy-box") || document.body).innerText
      .match(/[^\n]*(free delivery|free shipping|gratis bezorging|gratis verzending)[^\n]*/i) || [""])[0].trim().slice(0, 140) || null,
    items,
  };
}"""

HEAD = """
const A = __ARGS__;
const wait = ms => new Promise(r => setTimeout(r, ms));
const pg = await openTab("about:blank");
"""
TAIL = """
try { await closeTab(pg); } catch (e) { console.log("CLOSE_WARN=" + e.message); }
console.log("GSTACK_STEP_OK");
"""

CHECK = HEAD + """
await pg.goto(A.base + "/dp/" + A.asin);
await wait(A.wait);
console.log("OUT_JSON=" + await pg.evaluate(() => JSON.stringify((__READ__)())));
""" + TAIL

SHOW = HEAD + """
await pg.goto(A.cart);
await wait(A.wait);
console.log("OUT_JSON=" + await pg.evaluate(() => JSON.stringify((__CART__)())));
""" + TAIL

ORDERS = HEAD + """
await pg.goto(A.orders);
await wait(A.wait);
console.log("OUT_JSON=" + await pg.evaluate(() => JSON.stringify({
  url: location.href,
  captcha: !!document.querySelector("form[action*='validateCaptcha']"),
  text: document.body.innerText.slice(0, 30000),
})));
""" + TAIL

# One script, so the price that is checked is the price on the page where the button is pressed.
ADD = HEAD + """
const eur = s => {
  let t = (s || "").replace(/[^\\d,.]/g, "");
  if (!t) return null;
  if (t.includes(",") && t.includes(".")) {
    const dec = t.lastIndexOf(",") > t.lastIndexOf(".") ? "," : ".";
    t = t.split(dec === "," ? "." : ",").join("").replace(dec, ".");
  } else if (t.includes(",")) {
    t = /,\\d{1,2}$/.test(t) ? t.replace(",", ".") : t.split(",").join("");
  } else if (/\\.\\d{3}$/.test(t)) {
    t = t.split(".").join("");
  }
  const v = parseFloat(t);
  return isNaN(v) ? null : v;
};
await pg.goto(A.base + "/dp/" + A.asin);
await wait(A.wait);
const product = await pg.evaluate(() => (__READ__)());
const price = eur(product.price);
let added = false, reason = "", cart = null;
if (product.captcha) reason = "Amazon showed a robot check";
else if (!product.canAdd) reason = "no 'Add to basket' button (out of stock, or only other sellers)";
else if (price === null) reason = "price not found on the page";
else if (price > A.max) reason = "price " + price + " is above the limit " + A.max;
else {
  await pg.locator("#add-to-cart-button").click();
  await wait(3500);
  added = true;
  await pg.goto(A.cart);
  await wait(A.wait);
  cart = await pg.evaluate(() => (__CART__)());
}
console.log("OUT_JSON=" + JSON.stringify({ product, price, added, reason, cart }));
""" + TAIL


def js_args(**kw) -> dict:
    return {"base": BASE, "cart": CART_URL, "orders": ORDERS_URL, "wait": 4000, **kw}


def run(script: str, **kw) -> dict:
    return run_js(script, js_args(**kw), read=READ_PRODUCT, cart=READ_CART)


def sign_in_line(greet: str | None) -> str:
    si = signed_in(greet)
    return {True: "Amazon sign-in: yes", False: "Amazon sign-in: NO (the basket is a guest basket in Aside)"}.get(si, "Amazon sign-in: unknown")


def print_product(p: dict) -> None:
    print(f"Title:     {p.get('title') or '-'}")
    print(f"Price:     {parse_eur(p.get('price')) if p.get('price') else '-'}  ({p.get('price') or 'not found'})")
    rating, reviews = parse_rating(p.get("rating")), parse_count(p.get("reviews"))
    print(f"Rating:    {rating if rating is not None else '-'} from {reviews if reviews is not None else '-'} ratings")
    stock = re.split(r"\s*\{", p.get("availability") or "-")[0]  # drop the page's inline JSON
    delivery = re.split(r"Order within|Bestel binnen", p.get("delivery") or "-")[0].strip()
    print(f"Stock:     {stock}")
    print(f"Sold by:   {p.get('seller') or '-'}   Ships from: {p.get('shipper') or '-'}")
    print(f"Delivery:  {delivery}")
    print(f"Basket:    {'Add to basket available' if p.get('canAdd') else 'no Add to basket button'}")
    print(f"Link:      {p.get('url', '').split('?')[0]}")
    print(sign_in_line(p.get("greet")))


def print_cart(c: dict) -> None:
    items = c.get("items") or []
    print(sign_in_line(c.get("greet")))
    if not items:
        print("Basket is empty.")
        return
    for it in items:
        print(f"  {it.get('qty') or '?'} x  {CUR}{it.get('price') or '?':>7}  {it['asin']}  {(it.get('title') or '')[:70]}")
    print(f"Subtotal: {c.get('subtotal') or '?'}")
    if c.get("freeShip"):
        print(f"Delivery: {c['freeShip']}")


MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}
MONTHS.update({m: i + 1 for i, m in enumerate(
    "januari februari maart april mei juni juli augustus september oktober november december".split())})


def order_date(s: str) -> dt.date | None:
    """'3 December 2026' (UK, NL) or 'December 3, 2026' (US) -> a date."""
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s or "")
    if m and m.group(2).lower() in MONTHS:
        return dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", s or "")
    if m and m.group(1).lower() in MONTHS:
        return dt.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    return None


def parse_orders(text: str, n: int) -> list[dict]:
    """Split the order-history page text into orders: date, total, status line, item titles."""
    out = []
    for chunk in re.split(r"(?i)order placed|bestelling geplaatst", text)[1:n + 1]:
        lines = [l.strip() for l in chunk.splitlines() if l.strip()]
        total = next((l for l in lines if re.match(r"^(?:[€$£¥₹]|R\$|kr|zł)\s?[\d.,]+$", l)), None)
        status = next((l for l in lines if re.match(
            r"(?i)^(arriving|now arriving|delivered|dispatched|out for delivery|cancelled|refunded|return|"
            r"bezorgd|verwacht|onderweg|verzonden|geannuleerd)", l)), None)
        items = []
        for i, l in enumerate(lines):
            if re.match(r"(?i)^(buy it again|opnieuw kopen)$", l):
                j = i - 1  # the title sits above "Buy it again", sometimes behind a return-window line
                while j > 0 and re.match(r"(?i)^(return|retour|eligible|in aanmerking|view your item)", lines[j]):
                    j -= 1
                items.append(lines[j])
        out.append({"date": order_date(" ".join(lines[:3])), "total": total, "status": status, "items": items})
    return out


def match_orders(orders: list[dict], rows: list[dict]) -> list[dict]:
    """Open log rows (in_cart / add_unconfirmed) whose item shows up in an order placed on or after the add."""
    hits = []
    for r in rows:
        if r["status"] not in ("in_cart", "add_unconfirmed"):
            continue
        key = r["item"][:40].lower()
        added = dt.date.fromisoformat(r["date"])
        if any((o["date"] is None or o["date"] >= added) and any(key in it.lower() for it in o["items"])
               for o in orders):
            hits.append(r)
    return hits


def show_orders(o: dict, n: int, mark: bool) -> int:
    if o.get("captcha"):
        print(f"Amazon showed a robot check. Open {SITE} in Aside, solve it once, then rerun.")
        return 1
    if "/ap/signin" in (o.get("url") or ""):
        print(f"Not signed in: sign in to {SITE} in Aside yourself, then rerun.")
        return 1
    orders = parse_orders(o.get("text") or "", n)
    if not orders:
        print("No orders found on the order-history page.")
        return 1
    for od in orders:
        print(f"{od['date'] or '?'}  {od['total'] or '?':>8}  {od['status'] or '-'}")
        for it in od["items"]:
            print(f"    - {it[:80]}")
    rows = log_rows()
    hits = match_orders(orders, rows)
    if not hits:
        print("No open (in_cart) log rows in these orders.")
        return 0
    for r in hits:
        if mark:
            r["status"] = "bought"
        print(f"{'Marked bought' if mark else 'Ordered, still in_cart in the log'}: {r['id']}  {r['item'][:60]}")
    if mark:
        log_write(rows)
    else:
        print("Rerun with --mark to set them to bought.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("asin")
    sub.add_parser("show")
    a_ord = sub.add_parser("orders")
    a_ord.add_argument("--n", type=int, default=3, help="how many recent orders to show")
    a_ord.add_argument("--mark", action="store_true", help="mark matching in_cart log rows as bought")
    a_ord.add_argument("--year", type=int, help="orders placed in this year (Amazon's year filter)")
    a_ord.add_argument("--page", type=int, default=1, help="page of the order history, 10 orders each (default 1)")
    a_add = sub.add_parser("add")
    a_add.add_argument("asin")
    a_add.add_argument("--max", type=float, required=True, help="refuse if the price is above this (euros)")
    a_add.add_argument("--task", required=True, help="what the task was, for the purchase log")
    a = ap.parse_args(argv)
    asin = getattr(a, "asin", "")
    if asin and not re.fullmatch(r"[A-Z0-9]{10}", asin):
        print(f"'{asin}' doesn't look like an ASIN (10 letters/digits, e.g. B07PLSDPYN).")
        return 1

    try:
        if a.cmd == "check":
            p = run(CHECK, asin=asin)
            if p.get("captcha"):
                print(f"Amazon showed a robot check. Open {SITE} in Aside, solve it once, then rerun.")
                return 1
            print_product(p)
            return 0 if p.get("title") else 1
        if a.cmd == "show":
            c = run(SHOW)
            print_cart(c)
            return 0
        if a.cmd == "orders":
            url = ORDERS_URL
            if a.year or a.page > 1:
                q = [f"timeFilter=year-{a.year}"] if a.year else []
                q += [f"startIndex={(a.page - 1) * 10}"] if a.page > 1 else []
                url += "?" + "&".join(q)
            return show_orders(run(ORDERS, orders=url), a.n, a.mark)
        r = run(ADD, asin=asin, max=a.max)
    except AsideError as e:
        print(e)
        return 2

    p = r["product"]
    if not r["added"]:
        print(f"NOT added: {r['reason']}.")
        print_product(p)
        return 1
    in_cart = any(it["asin"] == asin for it in (r["cart"] or {}).get("items", []))
    log_add(a.task, p.get("title") or asin, asin, r["price"], "in_cart" if in_cart else "add_unconfirmed")
    print(f"Added: {p.get('title')}  ({money(r['price'])})" if in_cart else
          "Clicked 'Add to basket', but the item is not in the basket read-back. Check the basket in Aside.")
    print_cart(r["cart"] or {})
    return 0 if in_cart else 1


if __name__ == "__main__":
    sys.exit(main())
