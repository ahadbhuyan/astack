"""Offline tests for compose_links.py. Run from the skill folder:
python3 -m unittest discover -s scripts -p "test_*.py"
"""
import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compose_links as cl  # noqa: E402

GOOD = {
    "name": "Example Podcast",
    "to": "hello@example-podcast.com",
    "subject": "A sample cut of your latest episode",
    "body": "Hi Sam,\n\nI cut a 45-second Short from your latest episode...\n\n"
            "I found your address on your YouTube About page and use it only for this offer. "
            "Reply \"delete\" and I'll erase it.\n\nAlex Doe, video editor\n1 Example Street, Springfield",
}


class CheckTests(unittest.TestCase):
    def test_good_email_has_no_errors_or_warnings(self):
        self.assertEqual(cl.check([GOOD]), ([], []))

    def test_missing_fields_and_bad_address_are_errors(self):
        errors, _ = cl.check([{"to": "not-an-address", "subject": ""}])
        self.assertTrue(any("missing 'subject'" in e for e in errors))
        self.assertTrue(any("missing 'body'" in e for e in errors))
        self.assertTrue(any("doesn't look like an email" in e for e in errors))

    def test_empty_list_is_an_error(self):
        self.assertTrue(cl.check([])[0])

    def test_warnings_for_no_opt_out_weekday_and_duplicates(self):
        no_opt = dict(GOOD, body="Hi, are you free on Tuesday?")
        _, warnings = cl.check([no_opt, dict(GOOD)])
        self.assertTrue(any("no opt-out" in w for w in warnings))
        self.assertTrue(any("names a day ('Tuesday')" in w for w in warnings))
        self.assertTrue(any("appears twice" in w for w in warnings))


class OutputTests(unittest.TestCase):
    def test_compose_url_round_trips_text(self):
        url = cl.compose_url(GOOD, "me@example.com")
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(q["to"], [GOOD["to"]])
        self.assertEqual(q["su"], [GOOD["subject"]])
        self.assertEqual(q["body"], [GOOD["body"]])
        self.assertEqual(q["authuser"], ["me@example.com"])

    def test_main_writes_links_and_page_and_refuses_bad_input(self):
        d = Path(tempfile.mkdtemp())
        src, out = d / "emails.json", d / "queue.html"
        src.write_text(json.dumps([GOOD]))
        self.assertEqual(cl.main([str(src), str(out)]), 0)
        self.assertIn("url", json.loads(src.read_text())[0])
        self.assertIn("Open email in Gmail", out.read_text())

        src.write_text(json.dumps([{"to": "x"}]))
        out.unlink()
        self.assertEqual(cl.main([str(src), str(out)]), 2)
        self.assertFalse(out.exists())

    def test_page_escapes_html(self):
        e = dict(GOOD, name="<script>x</script>", url="https://mail.google.com/?a=1&b=2")
        page = cl.queue_page([e])
        self.assertNotIn("<script>x", page)
        self.assertIn("&amp;b=2", page)


if __name__ == "__main__":
    unittest.main()
