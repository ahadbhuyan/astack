#!/usr/bin/env python3
"""shop_check: is a webshop other than Amazon safe to buy from? Read-only. Built for Dutch and EU shops.

Usage:
  shop_check.py megekko.nl
  shop_check.py https://www.some-shop.com/product/123      (the domain is taken from the link)

Checks, then gives a verdict (OK / CAUTION / AVOID) with the reasons:
  1. Known shop: big retailers on the list below (mostly Dutch/EU, plus Amazon's stores) pass straight away.
  2. Domain age from the registry (RDAP). Brand-new domains are the classic fake-shop sign.
  3. Trustpilot score and number of reviews (trustpilot.com/review/<domain>, read in Aside).
  4. The shop's own pages (home + contact/about/terms pages it links to, read in Aside): KvK number,
     VAT (BTW) number, a return/withdrawal policy, and whether it mentions Thuiswinkel Waarborg.
     A Waarborg logo is easy to fake, so a mention alone never makes a shop OK.
     Missing company details only count against shops on EU country domains, where the law
     requires them; shops elsewhere aren't penalised for rules that don't apply to them.
Saves the raw findings to .tmp/shop_<domain>_<time>.json.
Exit codes: 0 OK, 1 CAUTION, 3 AVOID, 2 Aside not available.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import TMP, AsideError, run_js  # noqa: E402

KNOWN = {
    "amazon.nl", "amazon.de", "bol.com", "coolblue.nl", "mediamarkt.nl", "ah.nl", "jumbo.com", "ikea.com",
    "hema.nl", "zalando.nl", "decathlon.nl", "kruidvat.nl", "etos.nl", "alternate.nl", "megekko.nl",
    "azerty.nl", "thomann.de", "bax-shop.nl", "gamma.nl", "praxis.nl", "karwei.nl", "blokker.nl",
    "wehkamp.nl", "action.com", "apple.com", "bcc.nl", "expert.nl", "lidl.nl", "hornbach.nl",
    "intertoys.nl", "bever.nl", "dille-kamille.nl", "bijenkorf.nl", "otto.nl",
    # Amazon's own stores elsewhere
    "amazon.com", "amazon.co.uk", "amazon.fr", "amazon.it", "amazon.es", "amazon.se", "amazon.pl", "amazon.ca",
    "amazon.com.be", "amazon.com.au",
}
# EU country domains. EU law requires a webshop to show its company registration and VAT number,
# so missing company details only count against shops on these. Elsewhere the rules differ
# (a US shop shows no VAT number at all), so the check doesn't hold it against them.
EU_TLDS = {"nl", "be", "de", "fr", "at", "lu", "it", "es", "pt", "ie", "dk", "se", "fi", "pl", "cz", "sk", "hu",
           "si", "hr", "ro", "bg", "gr", "cy", "mt", "ee", "lv", "lt", "eu"}


def in_eu(domain: str) -> bool:
    return domain.rsplit(".", 1)[-1] in EU_TLDS
# Real companies, but worth a warning: slow shipping from China, possible import costs, mixed quality.
FAR_MARKETS = {"aliexpress.com", "temu.com", "shein.com", "wish.com", "banggood.com"}

SCRIPT = r"""
const A = __ARGS__;
const wait = ms => new Promise(r => setTimeout(r, ms));
const out = { trustpilot: null, pages: [] };
const pg = await openTab("about:blank");
try {
  await pg.goto("https://www.trustpilot.com/review/" + A.domain);
  await wait(3500);
  out.trustpilot = await pg.evaluate(() => {
    let bu = null;
    try { bu = JSON.parse(document.getElementById("__NEXT_DATA__").textContent).props.pageProps.businessUnit; } catch (e) {}
    return {
      url: location.href,
      score: bu ? bu.trustScore : null,
      reviews: bu ? bu.numberOfReviews : null,
      name: bu ? bu.displayName : null,
      text: document.body.innerText.slice(0, 1500),
    };
  });
} catch (e) { out.trustpilot = { error: String(e.message || e) }; }
const visit = async url => {
  try {
    await pg.goto(url);
    await wait(3000);
    return await pg.evaluate(() => ({
      url: location.href,
      text: document.body.innerText.slice(0, 20000),
      links: [...document.querySelectorAll("a[href]")].map(a => [a.textContent.trim().slice(0, 40), a.href]).slice(0, 400),
    }));
  } catch (e) { return { url, error: String(e.message || e), text: "", links: [] }; }
};
const home = await visit("https://" + A.domain);
out.pages.push(home);
const want = /contact|klantenservice|customer-service|over-ons|about|impressum|voorwaarden|terms|retour|return|herroep/i;
const host = (() => { try { return new URL(home.url).hostname; } catch (e) { return A.domain; } })();
const extra = [...new Set((home.links || []).map(l => l[1]).filter(h => {
  try { return new URL(h).hostname === host && want.test(h); } catch (e) { return false; }
}))].slice(0, A.maxPages);
for (const u of extra) { const p = await visit(u); p.links = []; out.pages.push(p); }
out.pages[0].links = [];
console.log("OUT_JSON=" + JSON.stringify(out));
try { await closeTab(pg); } catch (e) { console.log("CLOSE_WARN=" + e.message); }
console.log("GSTACK_STEP_OK");
"""


def domain_of(s: str) -> str:
    s = s.strip().lower()
    host = urllib.parse.urlparse(s if "://" in s else "https://" + s).hostname or s
    host = re.sub(r"^www\d?\.", "", host)
    # Keep two labels (shop.nl), or three for co.uk-style endings.
    parts = host.split(".")
    keep = 3 if len(parts) > 2 and parts[-2] in {"co", "com", "org"} and len(parts[-1]) == 2 else 2
    return ".".join(parts[-keep:])


def registered(domain: str) -> dt.date | None:
    """Registration date from RDAP (rdap.org forwards to the right registry). None when not published (e.g. .de)."""
    try:
        req = urllib.request.Request(f"https://rdap.org/domain/{domain}", headers={"Accept": "application/rdap+json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
    except Exception:
        return None
    for ev in data.get("events", []):
        if ev.get("eventAction") == "registration" and ev.get("eventDate"):
            return dt.date.fromisoformat(ev["eventDate"][:10])
    return None


def site_facts(pages: list[dict]) -> dict:
    text = "\n".join(p.get("text", "") for p in pages)
    kvk = re.search(r"(?i)(?:kvk|kamer van koophandel|chamber of commerce|coc)[^0-9]{0,25}(\d{8})\b", text)
    vat = re.search(r"\b(NL\s?\d{9}\s?B\s?\d{2}|DE\s?\d{9}|BE\s?0?\d{9,10})\b", text)
    return {
        "kvk": kvk.group(1) if kvk else None,
        "vat": re.sub(r"\s", "", vat.group(1)) if vat else None,
        "returns": bool(re.search(r"(?i)retour|herroep|bedenktijd|return polic|right of withdrawal|14 dagen|30 dagen|14 days|30 days", text)),
        "waarborg_mention": bool(re.search(r"(?i)thuiswinkel\s*waarborg", text)),
        "pages_read": [p.get("url") for p in pages if p.get("text")],
    }


def verdict(domain: str, reg: dt.date | None, tp: dict | None, facts: dict, today: dt.date) -> tuple[str, list[str]]:
    if domain in KNOWN:
        return "OK", ["known retailer"]
    why, red, strong = [], 0, False
    if domain in FAR_MARKETS:
        why.append("ships from far away: slow delivery, maybe import costs, quality varies")
        red += 1
    if reg:
        age_days = (today - reg).days
        why.append(f"domain registered {reg} ({age_days // 365} y {age_days % 365 // 30} m ago)")
        if age_days < 183:
            why.append("RED FLAG: domain is less than 6 months old")
            strong = True
        elif age_days < 365:
            red += 1
    else:
        why.append("domain age unknown (registry doesn't publish it)")
    score, n = (tp or {}).get("score"), (tp or {}).get("reviews")
    if score is not None and n:
        why.append(f"Trustpilot {score} from {n} reviews")
        if n >= 20 and score < 2.5:
            why.append("RED FLAG: very poor Trustpilot score")
            strong = True
        elif score < 3.5:
            red += 1
    else:
        why.append("no Trustpilot profile found")
        red += 1
    eu = in_eu(domain)
    if facts["kvk"]:
        why.append(f"KvK {facts['kvk']}")
    elif domain.endswith(".nl"):
        why.append("no KvK number found on the site")
    if facts["vat"]:
        why.append(f"VAT {facts['vat']}")
    if not facts["kvk"] and not facts["vat"]:
        if eu:
            why.append("no company or VAT number found (EU webshops must show them)")
            red += 1
        elif score is not None and n:
            why.append("company details not checked (outside the EU, or a .com: rules differ by country)")
        else:
            why.append("no company details and no reviews: nothing to verify this shop by")
            red += 1
    if not facts["returns"]:
        why.append("no return / withdrawal policy found")
        red += 1
    if facts["waarborg_mention"]:
        why.append("mentions Thuiswinkel Waarborg (verify on thuiswinkel.org before relying on it)")
    if strong or red >= 3:
        return "AVOID", why
    good_reviews = score is not None and n and score >= 3.8 and n >= 100
    old_enough = reg is None or (today - reg).days >= 730
    company_ok = facts["kvk"] or facts["vat"] or not eu
    if red == 0 and good_reviews and old_enough and company_ok:
        return "OK", why
    return "CAUTION", why


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shop", help="domain or any link on the shop")
    ap.add_argument("--max-pages", type=int, default=2, help="extra contact/about/terms pages to read")
    a = ap.parse_args(argv)
    domain = domain_of(a.shop)
    today = dt.date.today()

    if domain in KNOWN:
        print(f"{domain}: OK (known retailer)")
        print("If it's a marketplace (bol.com, Amazon), also check who the seller is.")
        return 0
    reg = registered(domain)
    try:
        raw = run_js(SCRIPT, {"domain": domain, "maxPages": a.max_pages})
    except AsideError as e:
        print(e)
        return 2
    tp = raw.get("trustpilot") or {}
    facts = site_facts(raw.get("pages", []))
    result, why = verdict(domain, reg, tp, facts, today)

    TMP.mkdir(parents=True, exist_ok=True)
    out = TMP / f"shop_{domain.replace('.', '-')}_{dt.datetime.now():%Y%m%d-%H%M}.json"
    out.write_text(json.dumps({"domain": domain, "verdict": result, "why": why, "registered": str(reg) if reg else None,
                               "trustpilot": {k: tp.get(k) for k in ("url", "score", "reviews", "name")},
                               "facts": facts}, indent=1, ensure_ascii=False))
    print(f"{domain}: {result}")
    for w in why:
        print(f"  - {w}")
    print(f"  pages read: {', '.join(facts['pages_read']) or 'none (site did not load)'}")
    return {"OK": 0, "CAUTION": 1, "AVOID": 3}[result]


if __name__ == "__main__":
    sys.exit(main())
