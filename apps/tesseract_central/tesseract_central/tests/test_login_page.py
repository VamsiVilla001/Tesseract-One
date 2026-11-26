"""Branded sign-in page: the post-login redirect target must stay on this site."""
import importlib

from frappe.tests.utils import FrappeTestCase

page = importlib.import_module("tesseract_central.www.tc_login")


class TestLoginPage(FrappeTestCase):
    def test_redirect_target_is_same_site_only(self):
        self.assertEqual(page._safe_target("/tc"), "/tc")
        self.assertEqual(page._safe_target("/tc#/tickets"), "/tc#/tickets")
        for bad in (None, "", "https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", "tc"):
            self.assertEqual(page._safe_target(bad), "/tc", msg=bad)
