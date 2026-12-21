"""What the test suite (tests/e2e.py) leaves in the live demo while it checks the app, and its removal.

The suite works against the deployed app, so some of what it does stays behind: the vegetation work packages it issues and takes through
a full cycle, the photos it uploads and reviews, the field reports it files, the fusion decisions it makes and takes back, the reasons it
gives on alerts, the notices it creates and sends, and the wording it tries on a notice. Every one of these carries the suite's marker ("E2E" in a title, note, reason or
message; "e2e" in a review rationale), so after a run the demo can be put back to its own data. Nothing without the marker is touched.
Run by the suite when it finishes and by Reset demo; dry=True only counts.
"""
import json

from core import pg, _pcache

E2E = "E2E%"
RUN = "%% (test run %%"   # how a test run's own actions are recorded (core.who)
# the suite's work packages and their tasks (a task's photos, exceptions, completions, audits and reissues hang off it)
_PKG = f"SELECT package_id FROM rm.veg_work_package WHERE title ILIKE %(m)s OR notes ILIKE %(m)s OR issued_by LIKE '{RUN}'"
_TASK = f"SELECT task_id FROM rm.veg_bay_task WHERE package_id IN ({_PKG})"
_PHOTO = f"SELECT photo_id FROM atlas.asset_photo WHERE note ILIKE %(m)s OR submitted_by LIKE '{RUN}'"
# the suite's notices (what refers to a notice goes first, as notify.delete_notices does it)
_NOTICE = f"SELECT notice_id FROM atlas.notice WHERE title ILIKE %(m)s OR created_by LIKE '{RUN}'"
# (what, table, condition) in the order they go: what refers to a row goes before it
STEPS = [
    ("vegetation task photo images", "media.photo_bytes", f"photo_id IN (SELECT photo_id FROM rm.veg_task_photo WHERE task_id IN ({_TASK}))"),
    ("vegetation task photos", "rm.veg_task_photo", f"task_id IN ({_TASK})"),
    ("vegetation reissues", "rm.veg_reissue", f"task_id IN ({_TASK})"),
    ("vegetation audits", "rm.veg_audit", f"task_id IN ({_TASK})"),
    ("vegetation completions", "rm.veg_completion", f"task_id IN ({_TASK})"),
    ("vegetation exceptions", "rm.veg_exception", f"task_id IN ({_TASK})"),
    ("vegetation tasks", "rm.veg_bay_task", f"package_id IN ({_PKG})"),
    ("vegetation work packages", "rm.veg_work_package", f"package_id IN ({_PKG})"),
    ("current-photo choices", "atlas.asset_current_photo", f"photo_id IN ({_PHOTO})"),
    ("asset photo images", "media.photo_bytes", f"photo_id IN ({_PHOTO})"),
    ("asset photos", "atlas.asset_photo", f"photo_id IN ({_PHOTO})"),
    ("field reports", "rm.field_report", f"notes ILIKE %(m)s OR reported_by LIKE '{RUN}'"),
    ("fusion decisions", "atlas.fusion_decision", f"rationale ILIKE 'e2e%%' OR rationale ILIKE %(m)s OR decided_by LIKE '{RUN}'"),
    ("alert events", "atlas.situation_event", f"detail ->> 'reason' ILIKE %(m)s OR actor LIKE '{RUN}'"),
    ("notice messages", "atlas.notification_outbox", f"rec_id IN ({_NOTICE})"),
    ("notice exclusions", "atlas.notice_exclusion", f"notice_id IN ({_NOTICE})"),
    ("notice drafting runs", "app.notice_run", f"notice_id IN ({_NOTICE})"),
    ("notices", "atlas.notice", f"notice_id IN ({_NOTICE})"),
]


def purge(dry=False):
    """Remove (or with dry, count) what the suite left; one transaction, so it is all or nothing. Returns the count per kind of row."""
    out = {}
    if pg.pool is None:
        pg.q("SELECT 1")
    with pg.pool.connection() as c, c.transaction(), c.cursor() as cur:
        if not dry:   # a works plan that names one of the suite's notices keeps its outage, with no notice
            cur.execute(f"UPDATE atlas.planning_selection SET notice_id = NULL, updated_at = now() WHERE notice_id IN ({_NOTICE})", {"m": E2E})
            cur.execute(f"UPDATE atlas.planning_release_item SET notice_id = NULL WHERE notice_id IN ({_NOTICE})", {"m": E2E})
        for what, table, cond in STEPS:
            cur.execute(f"{'SELECT count(*) FROM' if dry else 'DELETE FROM'} {table} WHERE {cond}", {"m": E2E})
            n = cur.fetchone()[0] if dry else cur.rowcount
            if n:
                out[what] = out.get(what, 0) + n
        # a notice the suite reworded and then took back: back to the wording and audience it was generated with
        cur.execute("""SELECT rec_id, payload FROM atlas.recommendation WHERE kind = 'notify' AND payload ->> 'body' ILIKE %(m)s""", {"m": E2E})
        recs = cur.fetchall()
        for rec_id, payload in recs:
            orig = (payload or {}).get("_orig")
            fixed = orig["payload"] if orig else {k: v for k, v in (payload or {}).items() if k not in ("body", "_orig")} | {"audience": "affected"}
            if not dry:
                cur.execute("UPDATE atlas.recommendation SET payload = %s::jsonb WHERE rec_id = %s", (json.dumps(fixed, default=str), rec_id))
        if recs:
            out["notice wording restored"] = len(recs)
    if not dry:
        _pcache.clear()
    return out
