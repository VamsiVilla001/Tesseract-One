import json
import os

import frappe

no_cache = 1


def get_context(context):
    """Serve the built SPA shell. Unauthenticated visitors are sent to the login page."""
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/tc-login?redirect-to=/tc"
        raise frappe.Redirect
    context.csrf_token = frappe.sessions.get_csrf_token()
    manifest = os.path.join(os.path.dirname(__file__), "..", "public", "frontend", ".vite", "manifest.json")
    context.js, context.css = None, []
    if os.path.exists(manifest):
        with open(manifest, encoding="utf-8") as fh:
            entry = json.load(fh).get("index.html", {})
        base = "/assets/tesseract_central/frontend/"
        context.js = base + entry.get("file", "")
        context.css = [base + c for c in entry.get("css", [])]
    context.no_header = context.no_footer = 1
