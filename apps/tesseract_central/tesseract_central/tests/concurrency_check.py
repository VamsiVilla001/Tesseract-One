"""Real multi-connection concurrency check (needs committed data, so it is a script, not a unit test).

    bench --site tc.localhost execute tesseract_central.seed.synthetic.seed_dev      # once
    bench --site tc.localhost execute tesseract_central.tests.concurrency_check.run

Asserts: with N parallel identical-version transitions exactly one commits, others get a conflict;
parallel identical create requests with one request_key produce exactly one ticket.
"""
import threading

import frappe

from tesseract_central.permissions import access
from tesseract_central.seed.synthetic import DOMAIN
from tesseract_central.tc_ticketing import service
from tesseract_central.utils.common import TCConflict


def _in_thread(site, user, fn, out):
    frappe.init(site=site)
    frappe.connect()
    try:
        frappe.set_user(user)
        out.append(("ok", fn()))
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        out.append(("err", e))
    finally:
        frappe.destroy()


def _race(site, calls):
    out, threads = [], []
    for user, fn in calls:
        t = threading.Thread(target=_in_thread, args=(site, user, fn, out))
        threads.append(t)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def run():
    site = frappe.local.site
    users = lambda k: f"{k}@{DOMAIN}"  # noqa: E731
    name = lambda k: frappe.db.get_value("TC Person", {"user": users(k)}, "name")  # noqa: E731
    org = frappe.db.get_value("TC Organisation", {"org_code": "TESSERACT"})
    scope = frappe.db.sql("select s.name from `tabTC Unit Scope` s join `tabTC Organisation Unit` u on u.name=s.unit where u.unit_label='Engineering' and s.organisation=%s", org)[0][0]
    frappe.set_user(users("content_a"))
    access.invalidate()
    t = service.create_ticket({"ticket_type": "task", "subject": "concurrency probe", "responsible_org": org, "responsible_unit_scope": scope})["ticket"]
    frappe.db.commit()
    v = frappe.db.get_value("TC Ticket", t, "version")
    eng_a, eng_b = name("eng_a"), name("eng_b")
    res = _race(site, [
        (users("hod_eng_t"), lambda: service.assign(t, eng_a, v)),
        (users("hod_eng_t"), lambda: service.assign(t, eng_b, v)),
        (users("hod_eng_t"), lambda: service.assign(t, eng_a, v)),
    ])
    ok = [r for r in res if r[0] == "ok"]
    conflicts = [r for r in res if r[0] == "err" and isinstance(r[1], TCConflict)]
    print("results:", [(k, type(x).__name__ if k == "err" else x["status"]) for k, x in res])
    assert len(ok) == 1 and len(conflicts) == len(res) - 1, "exactly one commit expected"
    frappe.db.rollback()
    active = frappe.db.count("TC Ticket Assignment", {"ticket": t, "assignment_role": "Owner", "state": ["in", ["Pending Acceptance", "Accepted"]]})
    assert active == 1, active
    seqs = frappe.db.get_all("TC Ticket Event", {"ticket": t}, pluck="sequence", order_by="sequence")
    assert seqs == list(range(1, len(seqs) + 1)), seqs

    data = {"ticket_type": "task", "subject": "idem race", "responsible_org": org, "responsible_unit_scope": scope}
    res = _race(site, [(users("content_a"), lambda: service.create_ticket(data, request_key="race-1")) for _ in range(4)])
    print("create results:", [(k, x["ticket"] if k == "ok" else type(x).__name__) for k, x in res])
    created = {x["ticket"] for k, x in res if k == "ok"}
    assert len(created) == 1, created
    assert frappe.db.count("TC Ticket", {"subject": "idem race"}) == 1
    print("CONCURRENCY OK")
