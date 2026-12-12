"""Offline tests for check_shared.py. Run from the skill folder:
python3 -m unittest discover -s scripts -p "test_*.py"
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_shared import to_url, verdict  # noqa: E402

FID = "1AbCdEfGhIjKlMnOpQrStUv"


class UrlTests(unittest.TestCase):
    def test_bare_id_is_a_folder(self):
        self.assertEqual(to_url(FID), f"https://drive.google.com/drive/folders/{FID}")

    def test_folder_and_file_links(self):
        self.assertEqual(to_url(f"https://drive.google.com/drive/folders/{FID}?usp=sharing"),
                         f"https://drive.google.com/drive/folders/{FID}")
        self.assertEqual(to_url(f"https://drive.google.com/file/d/{FID}/view?usp=sharing"),
                         f"https://drive.google.com/file/d/{FID}")

    def test_junk_is_rejected(self):
        self.assertIsNone(to_url("hello world"))


class VerdictTests(unittest.TestCase):
    def test_public_folder(self):
        out = "<html><title>Client delivery - Google Drive</title></html>\n200 https://drive.google.com/drive/folders/x"
        self.assertEqual(verdict(out), ("OK", "Client delivery"))

    def test_sign_in_redirect_means_not_shared(self):
        out = "<html><title>Sign in</title></html>\n200 https://accounts.google.com/v3/signin/identifier?x"
        self.assertEqual(verdict(out)[0], "NOT SHARED")

    def test_missing_folder_is_not_shared(self):
        self.assertEqual(verdict("<html></html>\n404 https://drive.google.com/drive/folders/x")[0], "NOT SHARED")

    def test_offline_is_no_answer(self):
        self.assertEqual(verdict(""), ("NO ANSWER", ""))
        self.assertEqual(verdict("\n000 "), ("NO ANSWER", ""))


if __name__ == "__main__":
    unittest.main()
