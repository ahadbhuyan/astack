"""Find a store's published contact emails and who runs it (Shopify-style sites).
Usage: python3 scripts/find_contacts.py <domain> [domain ...]
Checks the home page, /pages/contact(-us), /pages/faq and /policies/* pages. Decodes Cloudflare-hidden
emails ([email protected]). Prints any company/owner lines (LLC, Inc., parent company) and
postal addresses: these tell you US vs non-US and whether a big corporation owns the brand.
Use only addresses the business itself publishes. Note which page you found it on (contact_src)."""
import html, re, subprocess, sys

PAGES = ["", "/pages/contact", "/pages/contact-us", "/pages/faq", "/policies/privacy-policy",
         "/policies/terms-of-service", "/policies/contact-information"]
SKIP = re.compile(r"sentry|example|wixpress|\.(png|jpg|webp|svg)$|shopify|you@|@email\.com|domain\.com")
OWNER = re.compile(r".{0,90}(parent company|operated by|owned by|LLC|Inc\.|Ltd\b|Limited|Corporation|GmbH|B\.V\.).{0,90}")
ADDR = re.compile(r".{0,80}([A-Za-z]+,? [A-Z]{2},? \d{5}(?:-\d{4})?\b|\b[A-Z]\d[A-Z] ?\d[A-Z]\d\b).{0,40}")
NOISE = re.compile(r'cookie|[{}]|":|#[0-9A-Fa-f]{6}|DoubleClick|OpenBorder|Stodge|Postscript')

def mx_warning(email):
    """A domain with no mail server (or a 'null MX' of '0 .') bounces everything, e.g. cleanreach.com."""
    mx = subprocess.run(["dig", "+short", "MX", email.split("@")[1].lower()], capture_output=True, text=True).stdout.split()
    return "   !! NO MAIL SERVER: this address will bounce" if not mx or mx[-1] == "." else ""

def get(url):
    return subprocess.run(["curl", "-sL", "-m", "20", "-A", "Mozilla/5.0", url], capture_output=True, text=True).stdout

for dom in sys.argv[1:]:
    emails, owners, addrs = {}, set(), set()
    for p in PAGES:
        s = get(f"https://{dom}{p}")
        found = set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", s))
        for h in set(re.findall(r'data-cfemail="([0-9a-f]+)"', s) + re.findall(r"email-protection#([0-9a-f]+)", s)):
            k = int(h[:2], 16); found.add("".join(chr(int(h[i:i+2], 16) ^ k) for i in range(2, len(h), 2)))
        for e in found:
            if not SKIP.search(e):
                emails.setdefault(e, p or "/")
        vis = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s)  # page text only, not code
        t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", vis)))
        owners |= {m.group(0).strip()[:200] for m in OWNER.finditer(t) if "Shopify" not in m.group(0) and not NOISE.search(m.group(0))}
        addrs |= {m.group(0).strip()[:160] for m in ADDR.finditer(t) if not NOISE.search(m.group(0))}
    print(f"=== {dom}")
    for e, p in sorted(emails.items()):
        print(f"  email: {e}   (on {dom}{p}){mx_warning(e)}")
    for o in sorted(owners)[:5]:
        print(f"  owner?: {o}")
    for a in sorted(addrs)[:4]:
        print(f"  address?: {a}")
