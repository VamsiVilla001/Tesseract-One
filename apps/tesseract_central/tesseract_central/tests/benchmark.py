"""Scale benchmark for the ticket scope predicate (synthetic data, throw-away site only).

    bench --site bench.localhost execute tesseract_central.tests.benchmark.prepare
    bench --site bench.localhost execute tesseract_central.tests.benchmark.load --kwargs "{'n': 100000}"
    bench --site bench.localhost execute tesseract_central.tests.benchmark.run

Never run on a site holding real data (it bulk-inserts synthetic tickets).
"""
import random
import statistics
import time

import frappe

from tesseract_central.permissions import access
from tesseract_central.seed.synthetic import build_world
from tesseract_central.tc_ticketing import queries

USERS = ["ceo", "hod_eng_t", "tmgr", "auditor", "mgr", "eng_a", "shared", "outsider", "reviewer"]


def prepare():
    w = build_world()
    frappe.db.commit()
    return len(w.people)


def load(n=100000, seed=7):
    if frappe.conf.get("tc_environment") == "production":
        raise RuntimeError("refusing")
    rnd = random.Random(seed)
    people = frappe.db.sql("select name from `tabTC Person` where status='Active'", pluck=True)
    scopes = frappe.db.sql("select name, organisation from `tabTC Unit Scope`", as_dict=True)
    projects = frappe.db.get_all("TC Project", pluck="name")
    wf = "tc-standard-v1"
    states = [("open", "Open", 25), ("assigned", "Assigned", 10), ("in_progress", "In Progress", 20), ("review", "Review", 5),
              ("resolved", "Resolved", 5), ("closed", "Closed", 30), ("cancelled", "Cancelled", 5)]
    vis = [("Unit", 55), ("Organisation", 10), ("Project", 10), ("Participants", 20), ("Restricted", 5)]
    pick = lambda table: rnd.choices([t[:2] for t in table], [t[-1] for t in table])[0]  # noqa: E731
    start = int(frappe.db.sql("select ifnull(max(cast(substr(name,4) as unsigned)),0) from `tabTC Ticket`")[0][0]) + 1
    now = frappe.utils.now_datetime()
    cols = ["name", "creation", "modified", "modified_by", "owner", "docstatus", "idx", "subject", "ticket_type", "type_version", "workflow",
            "status", "state_group", "lifecycle_segment", "version", "event_seq", "requester", "requesting_org", "responsible_org",
            "responsible_unit_scope", "project", "accountable_owner", "priority", "visibility", "client_visible", "current_due_at", "source_channel"]
    rows, assigns = [], []
    for i in range(n):
        name = f"TC-{start + i:07d}"
        sc = rnd.choice(scopes)
        st, grp = pick(states)
        owner = rnd.choice(people) if st not in ("open",) else None
        req = rnd.choice(people)
        v = pick(vis)[0] if False else rnd.choices([x[0] for x in vis], [x[1] for x in vis])[0]
        proj = rnd.choice(projects) if rnd.random() < 0.2 else None
        rows.append([name, now, now, "Administrator", "Administrator", 0, 0, f"Bench ticket {start + i}", "task", 1, wf, st, grp, 1, 1, 1, req,
                     sc.organisation, sc.organisation, sc.name, proj, owner, rnd.choice(["Low", "Medium", "High"]), v, 0, now, "Web"])
        if owner:
            assigns.append([f"TCA-B{start + i:08d}", now, now, "Administrator", "Administrator", 0, 0, name, "Owner", "Person", owner, "Accepted", 1, now,
                            name if st != "closed" and st != "cancelled" else None])
    frappe.db.bulk_insert("TC Ticket", cols, rows, ignore_duplicates=True)
    frappe.db.bulk_insert("TC Ticket Assignment", ["name", "creation", "modified", "modified_by", "owner", "docstatus", "idx", "ticket", "assignment_role",
                                                  "target_kind", "person", "state", "lifecycle_segment", "assigned_at", "owner_slot"], assigns, ignore_duplicates=True)
    frappe.db.commit()
    return {"tickets": n, "assignments": len(assigns)}


def _time(fn, reps=5):
    fn()  # warm
    xs = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(xs), 1)


def run():
    total = frappe.db.count("TC Ticket")
    print(f"tickets in table: {total}")
    w = {k: frappe.db.get_value("User", {"email": f"{k}@tc-synth.example"}) for k in USERS}
    print(f"{'user':10} {'visible':>9} {'list p1':>9} {'count':>9} {'mine':>9} {'search':>9} {'doc chk':>9}")
    for k in USERS:
        frappe.set_user(w[k])
        access.invalidate()
        ctx = access.get_context()
        if not ctx.internal:
            continue
        vis = queries.list_tickets({}, "all", None, "modified desc", 1, 25)["total"]
        sample = frappe.db.sql(f"select t.name from `tabTC Ticket` t where {access.ticket_scope_sql(ctx)} limit 1")
        doc = sample[0][0] if sample else "TC-0000001"
        print(f"{k:10} {vis:>9} "
              f"{_time(lambda: queries.list_tickets({}, 'all', None, 'modified desc', 1, 25)):>9} "
              f"{_time(lambda: queries.list_tickets({'state_group': 'Open'}, 'all', None, 'modified desc', 1, 1)):>9} "
              f"{_time(lambda: queries.list_tickets({}, 'mine', None, 'due asc', 1, 25)):>9} "
              f"{_time(lambda: queries.list_tickets({}, 'all', '4567', 'modified desc', 1, 25)):>9} "
              f"{_time(lambda: access.can_view_ticket(ctx, doc), 20):>9}")
    frappe.set_user("Administrator")


def explain(user="eng_a"):
    frappe.set_user(f"{user}@tc-synth.example")
    access.invalidate()
    ctx = access.get_context()
    where = access.ticket_scope_sql(ctx, "t")
    for row in frappe.db.sql(f"explain select t.name from `tabTC Ticket` t where {where} order by t.modified desc limit 25", as_dict=True):
        print(row)
    frappe.set_user("Administrator")


def verify_search():
    """Committed-data check of the FULLTEXT search path and its scoping."""
    from tesseract_central.tc_ticketing import service

    org = frappe.db.get_value("TC Organisation", {"org_code": "TESSERACT"})
    scope = frappe.db.sql("select s.name from `tabTC Unit Scope` s join `tabTC Organisation Unit` u on u.name=s.unit where u.unit_label='Engineering' and s.organisation=%s", org)[0][0]
    frappe.set_user("content_a@tc-synth.example")
    access.invalidate()
    t = service.create_ticket({"ticket_type": "task", "subject": "Zebrafish playout rehearsal checklist", "responsible_org": org, "responsible_unit_scope": scope})["ticket"]
    frappe.db.commit()
    find = lambda q: {r.name for r in queries.list_tickets({}, "all", q)["rows"]}  # noqa: E731
    frappe.set_user("eng_a@tc-synth.example")
    assert t in find("zebrafish rehearsal") and t in find("zebraf"), "fulltext search failed"
    assert t in find("+zebrafish* -rehearsal @@@")
    frappe.set_user("outsider@tc-synth.example")
    assert t not in find("zebrafish"), "search leaked outside scope"
    frappe.set_user("Administrator")
    print("SEARCH OK", t)
