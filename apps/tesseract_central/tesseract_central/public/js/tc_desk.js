// Desk white-label: browser title, About dialog and any remaining Frappe wording. Presentation only.
(function () {
  const PRODUCT = "Tesseract Central";
  // Only write when the title actually changes: writing document.title fires the observer again,
  // so an unconditional write loops forever and freezes the page.
  const retitle = () => {
    const cur = document.title || "";
    const next = !cur.trim() || /^\s*frappe(\s|$)/i.test(cur)
      ? PRODUCT
      : cur.replace(/\s*[-|–]\s*Frappe.*$/i, " - " + PRODUCT);
    if (next !== cur) document.title = next;
  };
  new MutationObserver(retitle).observe(document.querySelector("title") || document.head, { childList: true, subtree: true, characterData: true });
  retitle();

  // App switcher / workspace labels that come from Frappe's own app metadata.
  const rename = (o) => { if (!o) return; for (const k of Object.keys(o)) { const v = o[k]; if (typeof v === "string") o[k] = v.replace(/^Frappe Framework$/i, "System").replace(/^Frappe$/i, "System"); } };
  document.addEventListener("startup", function () {
    try { (frappe.boot.app_data || []).forEach(rename); (frappe.boot.apps_data || []).forEach(rename); } catch (e) { /* cosmetic only */ }
  });
  if (window.$) window.$(document).on("startup", function () {
    try { (frappe.boot.app_data || []).forEach(rename); } catch (e) { /* cosmetic only */ }
  });

  document.addEventListener("DOMContentLoaded", function () {
    if (window.frappe && frappe.ui && frappe.ui.misc) {
      frappe.ui.misc.about = function () {
        const d = new frappe.ui.Dialog({ title: __("About {0}", [PRODUCT]) });
        d.$body.html(
          `<div style="padding:8px 0"><p><b>${PRODUCT}</b></p>` +
            `<p class="text-muted">Everything-as-a-Ticket organisational operating system.</p>` +
            `<p class="text-muted">Built on open-source software; licences are listed in the project documentation.</p></div>`
        );
        d.show();
      };
    }
  });
})();
