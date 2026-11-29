"""Builds the moderation workflow (App Store Guideline 1.2: report offensive content, block abusive users, accept terms).

  python3 build_moderation.py   → writes ../workflows/v2/moderation.json

POST v2/moderation {op, ...}   (logged-in app user)
  report        {target_type: TOURNAMENT|TEAM|USER, code? (tournament/team code), user_id?, reason, details?}
                reason: OFFENSIVE, FAKE, SPAM, ABUSE, OTHER. One open report per person per target (a repeat updates it).
  block         {user_id}   hide that player's profile and the tournaments he organises from you
  unblock       {user_id}
  blocks        {}          the players you blocked: [{user_id, name, blocked_at}]
  accept_terms  {}          records that you agreed to the terms (no offensive content)
MyPaltan staff see open reports on mypaltan.com/approvals.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'build_web_registration.py')).read().split('\nout = {}\n')[0])  # node helpers
APP_AUTH = open(os.path.join(HERE, '_app_auth.js')).read()
OUT = os.path.join(HERE, '..', 'workflows', 'v2')

CHECK_JS = APP_AUTH + r"""
const auth = verifyToken($json.headers);
if (!auth.ok) return [{ json: { ok: false, status: 401, body: { success: false, message: auth.error } } }];
const b = $json.body || {};
const bad = m => [{ json: { ok: false, status: 422, body: { success: false, message: m } } }];
const op = String(b.op || '');
if (!['report', 'block', 'unblock', 'blocks', 'accept_terms'].includes(op)) return bad('Unknown request.');
const p = {};
const uid = v => { const x = Number(v); return Number.isInteger(x) && x > 0 ? x : null; };
if (op === 'report') {
  p.type = String(b.target_type || '').toUpperCase();
  if (!['TOURNAMENT', 'TEAM', 'USER'].includes(p.type)) return bad('What are you reporting?');
  if (p.type === 'USER') { p.user_id = uid(b.user_id); if (!p.user_id) return bad('Player not found.'); }
  else { p.code = String(b.code || '').trim().toUpperCase(); if (!/^[A-Z0-9]{6}$/.test(p.code)) return bad('Not found.'); }
  p.reason = String(b.reason || '').toUpperCase();
  if (!['OFFENSIVE', 'FAKE', 'SPAM', 'ABUSE', 'OTHER'].includes(p.reason)) return bad('Pick a reason.');
  p.details = String(b.details || '').trim().slice(0, 1000) || null;
}
if (op === 'block' || op === 'unblock') { p.user_id = uid(b.user_id); if (!p.user_id) return bad('Player not found.'); }
return [{ json: { ok: true, op, phone: auth.phone, p: JSON.stringify(p) } }];
"""

# $1 op, $2 phone, $3 payload JSON. Each step runs only for its op.
SQL = r"""
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @op = $1, @p = CAST($3 AS JSON), @n = 0, @err = NULL;
SET @me = (SELECT id FROM app_users WHERE phone = $2 LIMIT 1);
SET @type = JSON_VALUE(@p, '$.type');
SET @target = CASE @type
  WHEN 'TOURNAMENT' THEN (SELECT id FROM tournaments WHERE code = JSON_VALUE(@p, '$.code') LIMIT 1)
  WHEN 'TEAM' THEN (SELECT id FROM teams WHERE code = JSON_VALUE(@p, '$.code') LIMIT 1)
  WHEN 'USER' THEN (SELECT id FROM app_users WHERE id = JSON_VALUE(@p, '$.user_id' RETURNING SIGNED) LIMIT 1)
  ELSE NULL END;
SET @err = IF(@op = 'report' AND @target IS NULL, 'Not found.', @err);
SET @err = IF(@op = 'report' AND @type = 'USER' AND @target = @me, 'You cannot report yourself.', @err);
SET @open = (SELECT id FROM reports WHERE reporter_user_id = @me AND target_type = @type AND target_id = @target AND status <> 'RESOLVED' LIMIT 1);
UPDATE reports SET reason = JSON_VALUE(@p, '$.reason'), details = COALESCE(JSON_VALUE(@p, '$.details'), details), created_at = NOW()
  WHERE id = @open AND @op = 'report' AND @err IS NULL;
INSERT INTO reports (reporter_user_id, target_type, target_id, reason, details)
  SELECT @me, @type, @target, JSON_VALUE(@p, '$.reason'), JSON_VALUE(@p, '$.details')
  FROM DUAL WHERE @op = 'report' AND @err IS NULL AND @me IS NOT NULL AND @open IS NULL;
SET @n = IF(@op = 'report', 1, @n);

SET @who = JSON_VALUE(@p, '$.user_id' RETURNING SIGNED);
SET @err = IF(@op = 'block' AND @who = @me, 'You cannot block yourself.', @err);
SET @err = IF(@op = 'block' AND NOT EXISTS (SELECT 1 FROM app_users WHERE id = @who), 'Player not found.', @err);
INSERT IGNORE INTO user_blocks (blocker_user_id, blocked_user_id) SELECT @me, @who FROM DUAL WHERE @op = 'block' AND @err IS NULL AND @me IS NOT NULL;
DELETE FROM user_blocks WHERE blocker_user_id = @me AND blocked_user_id = @who AND @op = 'unblock';
UPDATE app_users SET terms_accepted_at = COALESCE(terms_accepted_at, NOW()) WHERE id = @me AND @op = 'accept_terms';

SELECT @me AS me, @err AS error,
  IF(@op = 'blocks', (SELECT JSON_ARRAYAGG(JSON_OBJECT('user_id', u.id, 'name', u.name, 'blocked_at', DATE_FORMAT(b.created_at, '%Y-%m-%d')))
    FROM user_blocks b JOIN app_users u ON u.id = b.blocked_user_id WHERE b.blocker_user_id = @me), NULL) AS blocks
"""

RESULT_JS = r"""
const req = $('Check Request').first().json;
const r = $input.all().map(i => i.json).find(x => x && 'me' in x);
if (!r) return [{ json: { status: 500, body: { success: false, message: 'Could not save. Please try again.' } } }];
if (!r.me) return [{ json: { status: 401, body: { success: false, message: 'Please log in again.' } } }];
if (r.error) return [{ json: { status: 422, body: { success: false, message: r.error } } }];
const msg = { report: 'Thanks. MyPaltan will review this within 24 hours.', block: 'Blocked. You will no longer see this player or their tournaments.',
  unblock: 'Unblocked.', accept_terms: 'Thanks.', blocks: '' }[req.op];
const blocks = typeof r.blocks === 'string' ? JSON.parse(r.blocks) : r.blocks;
return [{ json: { status: 200, body: { success: true, message: msg, ...(req.op === 'blocks' ? { blocks: blocks || [] } : {}) } } }];
"""

n, c = [], {}
n.append(webhook("v2/moderation", "POST"))
n.append(code("Check Request", CHECK_JS, [220, 0]))
n.append(iff("Valid?", "={{ $json.ok }}", [440, 0]))
n.append(mysql("Save", " ".join(l for l in SQL.strip().splitlines() if l.strip() and not l.strip().startswith('--')),
               "={{ [$json.op, $json.phone, $json.p] }}", [660, -100], always=True, continue_on_error=True))
n.append(code("Result", RESULT_JS, [880, -100]))
n.append(respond([1100, 0]))
link(c, "Webhook", "Check Request"); link(c, "Check Request", "Valid?")
link(c, "Valid?", "Save", 0); link(c, "Valid?", "Respond", 1)
link(c, "Save", "Result"); link(c, "Result", "Respond")
w = workflow("Moderation026mPx", "MyPaltan v2 - Moderation", n, c)
json.dump(w, open(os.path.join(OUT, 'moderation.json'), 'w'), indent=2)
print('moderation', w['id'], len(w['nodes']), 'nodes')
