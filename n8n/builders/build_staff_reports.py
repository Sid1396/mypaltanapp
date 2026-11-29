"""Builds the staff Reports workflow (mypaltan.com/approvals → Reports): what users reported in the app, and the action taken.

  python3 build_staff_reports.py   → writes ../workflows/v2/staff_reports.json

POST v2/staff/reports {action: 'list'}                       open reports, newest first
POST v2/staff/reports {action: 'resolve', id, outcome, note?}
  outcome NONE    no action needed
          HIDE    a tournament is taken off public lists (visibility PRIVATE)
          SUSPEND the person is suspended (app_users.is_active = 0); for a tournament or team, its organiser / captain
Superadmin only (same gate as the other approvals).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'build_web_registration.py')).read().split('\nout = {}\n')[0])  # node helpers
STAFF_AUTH = open(os.path.join(HERE, '_staff_auth.js')).read()
OUT = os.path.join(HERE, '..', 'workflows', 'v2')


def staff_gate(n, c, after, x):
    """Re-reads the staff account on every request; only an active superadmin may continue."""
    n.append(mysql("Load Staff", "SELECT id, name, role, is_active FROM users WHERE id = $1", "={{ [$json.sid] }}", [x, -100], always=True))
    n.append(code("Is Superadmin", r"""
const s = $json;
if (!s.id || Number(s.is_active) !== 1) return [{ json: { ok: false, status: 401, body: { success: false, message: 'Please log in again.' } } }];
if (s.role !== 'superadmin') return [{ json: { ok: false, status: 403, body: { success: false, message: 'Only the MyPaltan owner can review reports.' } } }];
return [{ json: { ok: true, sid: s.id } }];""", [x + 220, -100]))
    n.append(iff("Allowed?", "={{ $json.ok }}", [x + 440, -100]))
    link(c, after, "Load Staff"); link(c, "Load Staff", "Is Superadmin"); link(c, "Is Superadmin", "Allowed?")


CHECK_JS = STAFF_AUTH + r"""
const b = $json.body || {};
const bad = m => [{ json: { ok: false, status: 422, body: { success: false, message: m } } }];
const action = String(b.action || 'list');
if (!['list', 'resolve'].includes(action)) return bad('Invalid request.');
const id = Number(b.id);
const outcome = String(b.outcome || 'NONE').toUpperCase();
if (action === 'resolve' && (!(Number.isInteger(id) && id > 0) || !['NONE', 'HIDE', 'SUSPEND'].includes(outcome))) return bad('Invalid request.');
const note = String(b.note || '').trim().slice(0, 200);
return [{ json: { ok: true, sid: auth.sid, action, id: id || 0, outcome, note } }];
"""

# $1 action, $2 report id, $3 outcome, $4 note, $5 staff id
SQL = r"""
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @act = $1, @rid = $2, @out = $3, @note = $4, @sid = $5;
SELECT target_type, target_id INTO @tt, @tid FROM reports WHERE id = @rid AND @act = 'resolve' LIMIT 1;
SET @person = CASE @tt WHEN 'USER' THEN @tid WHEN 'TOURNAMENT' THEN (SELECT organizer_user_id FROM tournaments WHERE id = @tid)
  WHEN 'TEAM' THEN (SELECT captain_user_id FROM teams WHERE id = @tid) ELSE NULL END;
UPDATE tournaments SET visibility = 'PRIVATE' WHERE id = @tid AND @tt = 'TOURNAMENT' AND @out = 'HIDE' AND @act = 'resolve';
UPDATE app_users SET is_active = 0 WHERE id = @person AND @out = 'SUSPEND' AND @act = 'resolve';
UPDATE reports SET status = 'RESOLVED', resolved_by = @sid, resolved_at = NOW(),
  resolution = CONCAT(CASE @out WHEN 'HIDE' THEN 'Tournament hidden' WHEN 'SUSPEND' THEN 'Account suspended' ELSE 'No action needed' END, IF(@note = '', '', CONCAT(': ', @note)))
  WHERE @act = 'resolve' AND (id = @rid OR (target_type = @tt AND target_id = @tid AND status <> 'RESOLVED'));
SELECT r.id, r.target_type, r.target_id, r.reason, r.details, DATE_FORMAT(r.created_at, '%d %b %Y, %h:%i %p') AS at,
  ru.name AS reporter, ru.phone AS reporter_phone,
  CASE r.target_type WHEN 'TOURNAMENT' THEN (SELECT CONCAT(t.name, ' (', t.code, ')') FROM tournaments t WHERE t.id = r.target_id)
    WHEN 'TEAM' THEN (SELECT CONCAT(tm.name, ' (', tm.code, ')') FROM teams tm WHERE tm.id = r.target_id)
    WHEN 'USER' THEN (SELECT CONCAT(u.name, ' · ', u.phone) FROM app_users u WHERE u.id = r.target_id)
    WHEN 'ORGANIZER' THEN (SELECT CONCAT(u.name, ' · ', u.phone) FROM app_users u WHERE u.id = r.target_id) END AS target,
  (SELECT COUNT(*) FROM reports x WHERE x.target_type = r.target_type AND x.target_id = r.target_id AND x.status <> 'RESOLVED') AS reports_on_target
FROM reports r JOIN app_users ru ON ru.id = r.reporter_user_id
WHERE r.status <> 'RESOLVED' ORDER BY r.created_at DESC LIMIT 200
"""

RESULT_JS = r"""
const req = $('Check Request').first().json;
const rows = $input.all().map(i => i.json).filter(x => x && x.id);
return [{ json: { status: 200, body: { success: true, message: req.action === 'resolve' ? 'Report resolved.' : undefined, reports: rows } } }];
"""

n, c = [], {}
n.append(webhook("v2/staff/reports", "POST"))
n.append(code("Check Request", CHECK_JS, [220, 0]))
n.append(iff("Request OK?", "={{ $json.ok }}", [440, 0]))
staff_gate(n, c, "Request OK?", 660)
c["Request OK?"]["main"] = [[{"node": "Load Staff", "type": "main", "index": 0}], [{"node": "Respond", "type": "main", "index": 0}]]
n.append(mysql("Reports", " ".join(l for l in SQL.strip().splitlines() if l.strip()),
               "={{ [$('Check Request').first().json.action, $('Check Request').first().json.id, $('Check Request').first().json.outcome, "
               "$('Check Request').first().json.note, $('Check Request').first().json.sid] }}", [1320, -200], always=True))
n.append(code("Build Response", RESULT_JS, [1540, -200]))
n.append(respond([1760, 0]))
link(c, "Webhook", "Check Request")
link(c, "Allowed?", "Reports", 0); link(c, "Allowed?", "Respond", 1)
link(c, "Reports", "Build Response"); link(c, "Build Response", "Respond")
w = workflow("StaffReports026m", "MyPaltan v2 - Staff Reports", n, c)
json.dump(w, open(os.path.join(OUT, 'staff_reports.json'), 'w'), indent=2)
print('staff_reports', w['id'], len(w['nodes']), 'nodes')
