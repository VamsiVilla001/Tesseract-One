"""Product branding, applied on install and on every migrate (idempotent).

Replaces the Frappe-branded defaults that users can see: login page, desk splash and title, navbar logo, favicon,
email/web footer and the help menu. This only changes presentation settings; licence notices in the source are untouched.
"""
from __future__ import annotations

import frappe

PRODUCT = "Tesseract Central"
BRAND_DIR = "/assets/tesseract_central/brand/"
LOGO = BRAND_DIR + "logomark.svg"
FAVICON = BRAND_DIR + "favicon.svg"
# Help-menu entries that point users at Frappe's own support / docs / community.
FRAPPE_HELP_MARKERS = ("frappe.io", "frappeframework", "github.com/frappe", "frappecloud", "discuss.frappe")
FRAPPE_HELP_LABELS = {"documentation", "user forum", "report an issue", "frappe support", "frappe school"}


def _set_if_field(doc, fieldname: str, value) -> None:
    if doc.meta.has_field(fieldname):
        doc.set(fieldname, value)


def apply() -> dict:
    """Idempotent: safe to run repeatedly."""
    changed = []

    ws = frappe.get_doc("Website Settings")
    for field, value in {
        "app_name": PRODUCT,
        "app_logo": LOGO,
        "splash_image": LOGO,
        "favicon": FAVICON,
        "title_prefix": PRODUCT,
        "brand_html": PRODUCT,
        "footer_powered": PRODUCT,
        "copyright": PRODUCT,
        "hide_footer_signup": 1,
        "show_footer_on_login": 0,
    }.items():
        _set_if_field(ws, field, value)
    ws.flags.ignore_permissions = True
    ws.save()
    changed.append("Website Settings")

    nav = frappe.get_doc("Navbar Settings")
    nav.app_logo = LOGO
    for row in nav.help_dropdown or []:  # standard items cannot be deleted, only hidden
        target = f"{row.get('route') or ''} {row.get('action') or ''}".lower()
        if (row.get("item_label") or "").strip().lower() in FRAPPE_HELP_LABELS or any(m in target for m in FRAPPE_HELP_MARKERS):
            row.hidden = 1
    nav.flags.ignore_permissions = True
    nav.save()
    changed.append("Navbar Settings")

    frappe.clear_cache()
    return {"branded": changed}
