"""Offline tests for the buy skill: the parts that guard money and the log (no browser, no network).
Run from the skill folder:  python3 -m unittest discover -s scripts -p "test_*.py"
"""
import csv
import datetime as dt
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from amazon_cart import match_orders, order_date, parse_orders  # noqa: E402
from common import parse_count, parse_eur, parse_rating, signed_in  # noqa: E402
from shop_check import domain_of, site_facts, verdict  # noqa: E402

TODAY = dt.date(2026, 12, 12)
NO_FACTS = {"kvk": None, "vat": None, "returns": False, "waarborg_mention": False, "pages_read": []}
GOOD_FACTS = {"kvk": "12345678", "vat": "NL123456789B01", "returns": True, "waarborg_mention": False, "pages_read": []}


class ParseTests(unittest.TestCase):
    def test_prices_in_dutch_and_english_formats(self):
        cases = {"€ 12,99": 12.99, "1.299,00 €": 1299.0, "€1,299.00": 1299.0, "€5.74": 5.74, "€ 1.299": 1299.0,
                 "EUR 7": 7.0, "": None, None: None, "gratis": None}
        for text, want in cases.items():
            self.assertEqual(parse_eur(text), want, text)

    def test_ratings_and_counts(self):
        self.assertEqual(parse_rating("4,5 van 5 sterren"), 4.5)
        self.assertEqual(parse_rating("4.5 out of 5 stars"), 4.5)
        self.assertEqual(parse_count("(1.234)"), 1234)
        self.assertEqual(parse_count("1,2K"), 1200)
        self.assertEqual(parse_count("87 beoordelingen"), 87)

    def test_sign_in_greeting(self):
        self.assertFalse(signed_in("Hallo, inloggen"))
        self.assertFalse(signed_in("Hello, sign in"))
        self.assertTrue(signed_in("Hello, Sam"))
        self.assertIsNone(signed_in(None))


ORDERS_PAGE = """Your Orders
Order placed
3 December 2026
Total
€18.98
Delivered 5 December
Example USB-C Cable 2m, braided
Buy it again
Order placed
20 November 2026
Total
€9.99
Arriving tomorrow
Example Desk Lamp
Return or replace items: Eligible until 20 Dec
Buy it again
"""


class OrderTests(unittest.TestCase):
    def test_order_dates_in_english_and_dutch(self):
        self.assertEqual(order_date("3 December 2026"), dt.date(2026, 12, 3))
        self.assertEqual(order_date("3 december 2026"), dt.date(2026, 12, 3))
        self.assertEqual(order_date("12 mei 2026"), dt.date(2026, 5, 12))
        self.assertEqual(order_date("December 3, 2026"), dt.date(2026, 12, 3))  # amazon.com
        self.assertIsNone(order_date("no date here"))

    def test_parse_orders(self):
        orders = parse_orders(ORDERS_PAGE, 5)
        self.assertEqual(len(orders), 2)
        self.assertEqual(orders[0]["date"], dt.date(2026, 12, 3))
        self.assertEqual(orders[0]["total"], "€18.98")
        self.assertEqual(orders[0]["items"], ["Example USB-C Cable 2m, braided"])
        self.assertEqual(orders[1]["items"], ["Example Desk Lamp"])  # skips the return-window line

    def test_only_open_rows_added_before_the_order_are_matched(self):
        orders = parse_orders(ORDERS_PAGE, 5)
        rows = [
            {"date": "2026-12-01", "item": "Example USB-C Cable 2m, braided", "status": "in_cart"},
            {"date": "2026-12-10", "item": "Example USB-C Cable 2m, braided", "status": "in_cart"},  # added after the order
            {"date": "2026-11-19", "item": "Example Desk Lamp", "status": "bought"},  # already closed
            {"date": "2026-11-19", "item": "Something never ordered", "status": "in_cart"},
        ]
        hits = match_orders(orders, rows)
        self.assertEqual(hits, [rows[0]])


class ShopCheckTests(unittest.TestCase):
    def test_domain_of(self):
        self.assertEqual(domain_of("https://www.shop.example.nl/product/1?x=2"), "example.nl")
        self.assertEqual(domain_of("www.example.co.uk"), "example.co.uk")
        self.assertEqual(domain_of("Example.NL"), "example.nl")

    def test_known_shop_passes(self):
        self.assertEqual(verdict("bol.com", None, None, NO_FACTS, TODAY)[0], "OK")

    def test_brand_new_domain_is_avoid(self):
        reg = TODAY - dt.timedelta(days=40)
        status, why = verdict("new-deals.example", reg, {"score": 4.8, "reviews": 300}, GOOD_FACTS, TODAY)
        self.assertEqual(status, "AVOID")
        self.assertTrue(any("less than 6 months" in w for w in why))

    def test_very_poor_reviews_are_avoid(self):
        reg = TODAY - dt.timedelta(days=3000)
        self.assertEqual(verdict("old.example", reg, {"score": 1.6, "reviews": 120}, GOOD_FACTS, TODAY)[0], "AVOID")

    def test_established_shop_with_good_reviews_is_ok(self):
        reg = TODAY - dt.timedelta(days=3000)
        self.assertEqual(verdict("solid.example", reg, {"score": 4.4, "reviews": 900}, GOOD_FACTS, TODAY)[0], "OK")

    def test_middling_shop_is_caution(self):
        reg = TODAY - dt.timedelta(days=3000)
        self.assertEqual(verdict("meh.example", reg, {"score": 3.9, "reviews": 40}, GOOD_FACTS, TODAY)[0], "CAUTION")

    def test_no_company_details_no_returns_no_reviews_is_avoid(self):
        self.assertEqual(verdict("ghost.example", None, None, NO_FACTS, TODAY)[0], "AVOID")  # outside the EU
        self.assertEqual(verdict("ghost.nl", None, None, NO_FACTS, TODAY)[0], "AVOID")

    def test_foreign_shop_is_not_penalised_for_missing_eu_company_details(self):
        reg = TODAY - dt.timedelta(days=3000)
        no_company = dict(GOOD_FACTS, kvk=None, vat=None)
        status, why = verdict("solid-shop.com", reg, {"score": 4.4, "reviews": 900}, no_company, TODAY)
        self.assertEqual(status, "OK")
        self.assertTrue(any("not checked" in w for w in why))
        self.assertEqual(verdict("solid-shop.co.uk", reg, {"score": 4.4, "reviews": 900}, no_company, TODAY)[0], "OK")

    def test_eu_shop_without_company_details_is_not_ok(self):
        reg = TODAY - dt.timedelta(days=3000)
        no_company = dict(GOOD_FACTS, kvk=None, vat=None)
        status, why = verdict("solid-shop.nl", reg, {"score": 4.4, "reviews": 900}, no_company, TODAY)
        self.assertEqual(status, "CAUTION")
        self.assertTrue(any("EU webshops must show them" in w for w in why))
        self.assertEqual(verdict("solid-shop.de", reg, {"score": 4.4, "reviews": 900}, no_company, TODAY)[0], "CAUTION")

    def test_site_facts_reads_kvk_vat_and_returns(self):
        facts = site_facts([{"url": "https://x.example/contact",
                             "text": "KvK-nummer: 12345678. BTW NL 123456789 B 01. 30 dagen bedenktijd. Thuiswinkel Waarborg"}])
        self.assertEqual((facts["kvk"], facts["vat"], facts["returns"], facts["waarborg_mention"]),
                         ("12345678", "NL123456789B01", True, True))


class StoreTests(unittest.TestCase):
    def currency(self, site, override=None):
        env = {**os.environ, "AMAZON_SITE": site}
        env.pop("BUY_CURRENCY", None)
        if override:
            env["BUY_CURRENCY"] = override
        out = subprocess.run([sys.executable, "-c", "from common import CUR, AMAZON; print(repr(CUR), AMAZON)"],
                             cwd=HERE, env=env, capture_output=True, text=True).stdout.strip()
        return out

    def test_currency_and_url_follow_the_store(self):
        self.assertEqual(self.currency("amazon.nl"), "'€' https://www.amazon.nl")
        self.assertEqual(self.currency("www.amazon.co.uk"), "'£' https://www.amazon.co.uk")
        self.assertEqual(self.currency("amazon.com"), "'$' https://www.amazon.com")
        self.assertEqual(self.currency("amazon.com.au"), "'$' https://www.amazon.com.au")
        self.assertEqual(self.currency("amazon.de"), "'€' https://www.amazon.de")
        self.assertEqual(self.currency("amazon.ch", "CHF "), "'CHF ' https://www.amazon.ch")


class PurchaseLogTests(unittest.TestCase):
    def test_log_lives_in_the_work_folder_and_status_closes_the_latest_open_row(self):
        work = Path(tempfile.mkdtemp()) / "buy"
        env = {**os.environ, "BUY_DIR": str(work)}

        def run(*args):
            return subprocess.run([sys.executable, str(HERE / "purchase_log.py"), *args], env=env,
                                  capture_output=True, text=True)

        self.assertEqual(run("add", "--task", "lamp", "--item", "Example Lamp", "--id", "lamp-1", "--price", "24.99",
                             "--shop", "example-shop.nl").returncode, 0)
        self.assertTrue((work / "purchases.csv").exists())
        self.assertFalse((HERE.parent / "purchases.csv").exists())
        self.assertEqual(run("status", "lamp-1", "bought").returncode, 0)
        self.assertEqual(run("status", "lamp-1", "bought").returncode, 1)  # nothing open any more
        with open(work / "purchases.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([(r["id"], r["status"], r["price"]) for r in rows], [("lamp-1", "bought", "24.99")])
        self.assertIn("[example-shop.nl]", rows[0]["item"])


if __name__ == "__main__":
    unittest.main()
