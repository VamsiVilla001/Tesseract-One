import json
import os

import frappe

no_cache = 1


def _safe_target(value: str | None) -> str:
    """Only same-site paths: never an absolute or protocol-relative URL (open-redirect guard)."""
    v = (value or "").strip()
    return v if v.startswith("/") and not v.startswith("//") and "\\" not in v else "/tc"


def get_context(context):
    """Tesseract-branded sign-in. Signing in still goes through Frappe's own /api/method/login."""
    target = _safe_target(frappe.form_dict.get("redirect-to"))
    if frappe.session.user != "Guest":
        frappe.local.flags.redirect_location = target
        raise frappe.Redirect
    context.target = target
    manifest = os.path.join(os.path.dirname(__file__), "..", "public", "frontend", ".vite", "manifest.json")
    context.css = []
    if os.path.exists(manifest):
        with open(manifest, encoding="utf-8") as fh:
            entry = json.load(fh).get("index.html", {})
        context.css = ["/assets/tesseract_central/frontend/" + c for c in entry.get("css", [])]
    context.no_header = context.no_footer = 1

