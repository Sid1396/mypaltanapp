"""Builds the player-auction workflows. One engine (_auction_engine.js) for every screen: the app, the auctioneer's web
dashboard, the projector big screen and the stream overlay.

  python3 build_auction.py   → writes ../workflows/v2/auction_state.json, auction_action.json

GET  v2/auction/state?code=TOURNAMENT  everything a screen needs: settings, categories, teams (purse left, squad, max bid),
     the player pool with photos, the player up now, last bids. Public; with a login it also says what you may do.
POST v2/auction/action {code, type, entry_id?, amount?, player_id?, message?, client_id, seq}  the auctioneer's buttons
     (START, NEXT, BID, SOLD, UNSOLD, UNDO, AVAILABLE, ROUND, BREAK, RESUME, END). Organiser or an AUCTIONEER official;
     an owner may BID for his own team when remote bidding is on. `seq` is the auction's event_seq the screen last saw:
     if someone else acted first, the action is refused ("changed") instead of both counting. Saved changes are pushed to
     every screen through the live service (server/live).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'build_web_registration.py')).read().split('\nout = {}\n')[0])  # node helpers
APP_AUTH = open(os.path.join(HERE, '_app_auth.js')).read()
ENGINE = open(os.path.join(HERE, '_auction_engine.js')).read().split("\nif (typeof module !== 'undefined')")[0]
STATE = open(os.path.join(HERE, '_auction_state.js')).read()
OUT = os.path.join(HERE, '..', 'workflows', 'v2')
LIVE_PUBLISH = "http://mypaltan-live:8080/publish"

# One row: the auction with categories, approved teams, the approved player pool and the last 80 events, plus who is
# asking ($2 = phone, may be empty). $1 = tournament code.
LOAD_SQL = (
    "SELECT a.*, t.code, t.name AS tname, t.logo_key AS tlogo, t.organizer_user_id, "
    "(SELECT id FROM app_users WHERE phone = $2 LIMIT 1) AS viewer_id, "
    "(SELECT JSON_ARRAYAGG(JSON_OBJECT('id', c.id, 'name', c.name, 'base_price', c.base_price, 'sort_order', c.sort_order)) "
    " FROM auction_categories c WHERE c.auction_id = a.id) AS cats, "
    "(SELECT JSON_ARRAYAGG(JSON_OBJECT('entry_id', e.id, 'name', tm.name, 'short', tm.short_name, 'logo', tm.logo_key, "
    "   'owners', (SELECT JSON_ARRAYAGG(JSON_OBJECT('user_id', o.user_id, 'name', COALESCE(o.name, u.name), 'plays', o.plays, 'role', o.role)) "
    "              FROM auction_owners o LEFT JOIN app_users u ON u.id = o.user_id WHERE o.entry_id = e.id))) "
    " FROM tournament_entries e JOIN teams tm ON tm.id = e.team_id "
    " WHERE e.tournament_id = a.tournament_id AND e.division_id = a.division_id AND e.status = 'APPROVED') AS teams, "
    "(SELECT JSON_ARRAYAGG(JSON_OBJECT('id', p.id, 'no', p.player_no, 'name', COALESCE(p.name, u.name), "
    "   'role', COALESCE(p.role, (SELECT us.role FROM app_user_sports us WHERE us.user_id = u.id AND us.sport = 'CRICKET' LIMIT 1)), "
    "   'photo', COALESCE(p.photo_key, u.photo_key), 'category_id', p.category_id, 'sale_status', p.sale_status, "
    "   'entry_id', p.entry_id, 'price', p.price, 'sold_round', p.sold_round, 'sequence_no', p.sequence_no)) "
    " FROM auction_players p LEFT JOIN app_users u ON u.id = p.user_id WHERE p.auction_id = a.id AND p.reg_status = 'APPROVED') AS players, "
    "(SELECT JSON_ARRAYAGG(JSON_OBJECT('seq', x.seq, 'type', x.type, 'player_id', x.player_id, 'entry_id', x.entry_id, 'amount', x.amount, 'data', x.data)) "
    " FROM (SELECT seq, type, player_id, entry_id, amount, data FROM auction_events WHERE auction_id = a.id ORDER BY seq DESC LIMIT 80) x) AS events, "
    "(SELECT COUNT(*) FROM tournament_officials o WHERE o.tournament_id = t.id AND o.role = 'AUCTIONEER' "
    "   AND (o.user_id = (SELECT id FROM app_users WHERE phone = $2 LIMIT 1) OR o.phone = $2)) AS is_auctioneer, "
    "(SELECT JSON_ARRAYAGG(o.entry_id) FROM auction_owners o JOIN tournament_entries e ON e.id = o.entry_id "
    "   WHERE e.tournament_id = t.id AND (o.user_id = (SELECT id FROM app_users WHERE phone = $2 LIMIT 1) OR o.phone = $2)) AS owns "
    "FROM auctions a JOIN tournaments t ON t.id = a.tournament_id WHERE t.code = $1 ORDER BY a.id LIMIT 1"
)

# Who is asking: organiser and auctioneers run the auction; owners see their team (and bid when remote bidding is on).
ROLE_JS = r"""
const viewerId = Number(r.viewer_id) || null;
const owns = (parseJ(r.owns) || []).map(Number);
// Owners and auctioneers are matched by their account or by the phone number the organiser typed in.
const role = viewerId && Number(r.organizer_user_id) === viewerId ? 'ORGANISER' : Number(r.is_auctioneer) > 0 ? 'AUCTIONEER' : owns.length ? 'OWNER' : 'VIEWER';
"""

# ── State ──
STATE_CHECK = APP_AUTH + r"""
const q = $json.query || {};
const code = String(q.code || '').trim().toUpperCase();
if (!/^[A-Z0-9]{6}$/.test(code)) return [{ json: { ok: false, status: 422, body: { success: false, message: 'Tournament not found.' } } }];
const auth = verifyToken($json.headers);   // optional: a logged-in screen also learns what it may do
return [{ json: { ok: true, code, phone: auth.ok ? auth.phone : '' } }];
"""

STATE_BUILD = ENGINE + "\n" + STATE + r"""
const r = $('Load').all().map(i => i.json).find(x => x && x.id);
if (!r) return [{ json: { status: 404, body: { success: false, message: 'This tournament has no auction.' } } }];
const b2 = __$('Authorize B2').isExecuted ? __$('Authorize B2').first().json : {};
const dl = b2?.apiInfo?.storageApi?.downloadUrl;
const tokenOf = node => { try { return __$(node).isExecuted ? __$(node).first().json.authorizationToken : null; } catch { return null; } };
const tokens = { 'tournament_assets/': tokenOf('Assets Link'), 'team_assets/': tokenOf('Team Link'), 'profile_photos/': tokenOf('Photo Link'),
  'event_registrations/': tokenOf('Registration Link') };
const sign = k => {
  const tok = k && tokens[Object.keys(tokens).find(p => k.startsWith(p))];
  return dl && tok ? `${dl}/file/mypaltan-profile-photos/${k.split('/').map(encodeURIComponent).join('/')}?Authorization=${tok}` : null;
};
""" + ROLE_JS + r"""
const s = buildState(r);
const sum = summary(s);
const cat = Object.fromEntries(s.categories.map(c => [c.id, c]));
const body = {
  success: true,
  tournament: { code: r.code, name: r.tname, logo_url: sign(r.tlogo) },
  you: { role, owns },
  auction: { ...s.auction, remote_bidding: s.auction.remote_bidding, next_bid: sum.next_bid, counts: sum.counts },
  categories: s.categories,
  teams: sum.teams.map(t => ({ entry_id: t.entry_id, name: t.name, short: t.short, logo_url: sign(t.logo), owners: t.owners.map(o => ({ name: o.name, plays: !!Number(o.plays) })),
    spent: t.spent, left: t.left, count: t.count, max_bid: t.max_bid, full: t.full })),
  players: s.players.map(p => ({ id: p.id, no: p.player_no, name: p.name, role: p.role, photo_url: sign(p.photo), category_id: p.category_id,
    category: cat[p.category_id]?.name || null, base_price: cat[p.category_id]?.base_price ?? null, sale_status: p.sale_status,
    entry_id: p.entry_id, price: p.price, sold_round: p.sold_round, sequence_no: p.sequence_no })),
  last_bids: lastBids(s),
  live_url: `https://n8n.sippzy.com/live/auction/${s.auction.id}/stream`,
};
return [{ json: { status: 200, body } }];
"""

# ── Action ──
ACTION_CHECK = APP_AUTH + r"""
const auth = verifyToken($json.headers);
if (!auth.ok) return [{ json: { ok: false, status: 401, body: { success: false, message: auth.error } } }];
const b = $json.body || {};
const code = String(b.code || '').trim().toUpperCase();
if (!/^[A-Z0-9]{6}$/.test(code)) return [{ json: { ok: false, status: 422, body: { success: false, message: 'Tournament not found.' } } }];
const type = String(b.type || '').toUpperCase();
if (!['START', 'NEXT', 'BID', 'SOLD', 'UNSOLD', 'UNDO', 'AVAILABLE', 'ROUND', 'BREAK', 'RESUME', 'END'].includes(type))
  return [{ json: { ok: false, status: 422, body: { success: false, message: 'Unknown action.' } } }];
const clientId = String(b.client_id || '');
if (!/^[A-Za-z0-9-]{8,36}$/.test(clientId)) return [{ json: { ok: false, status: 422, body: { success: false, message: 'Invalid request.' } } }];
const int = v => (v === undefined || v === null || v === '' ? null : Number.isInteger(Number(v)) ? Number(v) : NaN);
const action = { type, entry_id: int(b.entry_id), amount: int(b.amount), player_id: int(b.player_id), message: String(b.message || '').slice(0, 120) };
if ([action.entry_id, action.amount, action.player_id].some(Number.isNaN)) return [{ json: { ok: false, status: 422, body: { success: false, message: 'Invalid request.' } } }];
return [{ json: { ok: true, phone: auth.phone, code, action, client_id: clientId, seq: int(b.seq) } }];
"""

ACTION_DECIDE = ENGINE + "\n" + STATE + r"""
const req = $('Check Request').first().json;
const r = $('Load').all().map(i => i.json).find(x => x && x.id);
if (!r) return [{ json: { go: false, status: 404, body: { success: false, message: 'This tournament has no auction.' } } }];
""" + ROLE_JS + r"""
const s = buildState(r);
const act = req.action;
const ownerBid = role === 'OWNER' && act.type === 'BID' && s.auction.remote_bidding && owns.includes(act.entry_id);
if (role !== 'ORGANISER' && role !== 'AUCTIONEER' && !ownerBid)
  return [{ json: { go: false, status: 403, body: { success: false, message: 'Only the organiser or an auctioneer can run the auction.' } } }];
const dup = Number(r.dup_seq) || 0;
if (dup) return [{ json: { go: false, status: 200, body: { success: true, duplicate: true, live: liveView(s) } } }];
// The screen acted on an older view: someone else changed the auction first (e.g. two bids at once).
if (req.seq !== null && req.seq !== s.auction.event_seq)
  return [{ json: { go: false, status: 409, body: { success: false, code: 'CHANGED', message: 'The auction just changed. Check the new bid and try again.', live: liveView(s) } } }];
const d = decide(s, act);
if (d.error) return [{ json: { go: false, status: 422, body: { success: false, message: d.error, live: liveView(s) } } }];
// The auction after this action (all live fields, so the save sets every one of them).
const after = { ...s.auction, ...d.auction };
const seq = s.auction.event_seq + 1;
const ev = d.event;
// What the screens will show: apply the change here too (the save is all-or-nothing on event_seq).
after.event_seq = seq;
s.auction = after;
for (const p of d.players) Object.assign(s.players.find(x => x.id === p.id) || {}, p);
for (const t of s.teams) {
  const mine = s.players.filter(p => p.entry_id === t.entry_id && ['SOLD', 'RETAINED', 'OWNER'].includes(p.sale_status));
  t.spent = mine.reduce((x, p) => x + (p.price || 0), 0); t.count = mine.length;
}
if (d.undo_seq) { const e = s.events.find(x => x.seq === d.undo_seq); if (e) e.data.undone = true; }
s.events.push({ seq, type: ev.type, player_id: ev.player_id ?? null, entry_id: ev.entry_id ?? null, amount: ev.amount ?? null, data: ev.data || {} });
return [{ json: {
  go: true, auction_id: s.auction.id, expected: seq - 1, seq,
  status: after.status, current_player_id: after.current_player_id ?? null, current_bid: after.current_bid ?? null,
  current_entry_id: after.current_entry_id ?? null, round_no: after.round_no, break_message: after.break_message ?? null,
  ev_type: ev.type, ev_player: ev.player_id ?? null, ev_entry: ev.entry_id ?? null, ev_amount: ev.amount ?? null,
  ev_data: JSON.stringify(ev.data || {}), by_user: Number(r.viewer_id), client_id: req.client_id,
  players: JSON.stringify(d.players.map(p => ({ id: p.id, sale_status: p.sale_status, entry_id: p.entry_id ?? null, price: p.price ?? null, sold_round: p.sold_round ?? null }))),
  undo_seq: d.undo_seq ?? 0,
  publish: { room: `auction:${s.auction.id}`, seq, data: { type: ev.type, event: { seq, ...ev, data: undefined }, players: d.players, live: liveView(s) } },
} }];
"""

# All-or-nothing: only if nobody else saved first (event_seq still what this action saw).
SAVE_SQL = (
    "START TRANSACTION; "
    "UPDATE auctions SET event_seq = $3, status = $4, current_player_id = $5, current_bid = $6, current_entry_id = $7, round_no = $8, "
    " break_message = $9, started_at = COALESCE(started_at, IF($4 = 'LIVE', NOW(), NULL)), ended_at = IF($4 = 'COMPLETED', NOW(), ended_at) "
    " WHERE id = $1 AND event_seq = $2; "
    "SET @ok = ROW_COUNT(); "
    "INSERT INTO auction_events (auction_id, seq, type, player_id, entry_id, amount, data, by_user, client_id) "
    " SELECT $1, $3, $10, $11, $12, $13, $14, $15, $16 FROM DUAL WHERE @ok = 1; "
    "UPDATE auction_players p JOIN JSON_TABLE($17, '$[*]' COLUMNS (id INT PATH '$.id', sale_status VARCHAR(10) PATH '$.sale_status', "
    " entry_id INT PATH '$.entry_id', price INT PATH '$.price', sold_round INT PATH '$.sold_round')) j ON j.id = p.id "
    " SET p.sale_status = j.sale_status, p.entry_id = j.entry_id, p.price = j.price, p.sold_round = j.sold_round, "
    " p.sold_at = IF(j.sale_status = 'SOLD', NOW(), NULL) WHERE @ok = 1 AND p.auction_id = $1; "
    "UPDATE auction_events SET data = JSON_SET(data, '$.undone', TRUE) WHERE @ok = 1 AND auction_id = $1 AND seq = $18; "
    "COMMIT; "
    "SELECT @ok AS saved"
)
SAVE_VALUES = ("={{ [$json.auction_id, $json.expected, $json.seq, $json.status, $json.current_player_id, $json.current_bid, "
               "$json.current_entry_id, $json.round_no, $json.break_message, $json.ev_type, $json.ev_player, $json.ev_entry, "
               "$json.ev_amount, $json.ev_data, $json.by_user, $json.client_id, $json.players, $json.undo_seq] }}")

ACTION_RESULT = r"""
const d = $('Decide').first().json;
const saved = $input.all().some(i => Number(i.json.saved) === 1);
if (!saved) return [{ json: { publish: false, status: 409, body: { success: false, code: 'CHANGED', message: 'The auction just changed. Check the new bid and try again.' } } }];
return [{ json: { publish: true, status: 200, body: { success: true, seq: d.seq, live: d.publish.data.live, players: d.publish.data.players }, message: d.publish } }];
"""


def build_state():
    n, c = [], {}
    n.append(webhook("v2/auction/state", "GET"))
    n.append(code("Check Request", STATE_CHECK, [220, 0]))
    n.append(iff("Valid?", "={{ $json.ok }}", [440, 0]))
    n.append(mysql("Load", LOAD_SQL, "={{ [$json.code, $json.phone] }}", [660, -100], always=True))
    n.append(code("B2 Credentials", B2_AUTH, [880, -100]))
    au = http("Authorize B2", "GET", "https://api.backblazeb2.com/b2api/v4/b2_authorize_account", [("Authorization", "={{ $json.basicAuth }}")], [1100, -100])
    au["onError"] = "continueRegularOutput"
    n.append(au)
    links = [("Assets Link", "tournament_assets/"), ("Team Link", "team_assets/"), ("Photo Link", "profile_photos/"), ("Registration Link", "event_registrations/")]
    for i, (name, prefix) in enumerate(links):
        x = http(name, "POST", "={{ $('Authorize B2').first().json.apiInfo.storageApi.apiUrl }}/b2api/v4/b2_get_download_authorization",
                 [("Authorization", "={{ $('Authorize B2').first().json.authorizationToken }}"), ("Content-Type", "application/json")], [1320 + 220 * i, -100],
                 json_body="={{ JSON.stringify({ bucketId: '" + BUCKET_ID + "', fileNamePrefix: '" + prefix + "', validDurationInSeconds: 86400 }) }}")
        x["onError"] = "continueRegularOutput"
        n.append(x)
    # Raw node: add_b2_cache wraps $('...') reads as __$ (the code() helper would rename $json).
    n.append(node("Build Response", "n8n-nodes-base.code", 2, [2200, -100], {"jsCode": STATE_BUILD.replace("__$(", "$(")}))
    n.append(respond([2420, 0]))
    link(c, "Webhook", "Check Request"); link(c, "Check Request", "Valid?")
    link(c, "Valid?", "Load", 0); link(c, "Valid?", "Respond", 1)
    link(c, "Load", "B2 Credentials"); link(c, "B2 Credentials", "Authorize B2"); link(c, "Authorize B2", links[0][0])
    for (a, _), (b, _) in zip(links, links[1:]):
        link(c, a, b)
    link(c, links[-1][0], "Build Response"); link(c, "Build Response", "Respond")
    w = workflow("AuctionState026m", "MyPaltan v2 - Auction State", n, c)
    from add_b2_cache import add_b2_cache  # reuse B2 image links for 20 h (see add_b2_cache.py)
    add_b2_cache(w)
    return w


def build_action():
    n, c = [], {}
    n.append(webhook("v2/auction/action", "POST"))
    n.append(code("Check Request", ACTION_CHECK, [220, 0]))
    n.append(iff("Valid?", "={{ $json.ok }}", [440, 0]))
    # Same load as the state, plus: was this tap (client_id) already saved?
    load = LOAD_SQL.replace("FROM auctions a JOIN", ", (SELECT seq FROM auction_events WHERE auction_id = a.id AND client_id = $3 LIMIT 1) AS dup_seq FROM auctions a JOIN")
    n.append(mysql("Load", load, "={{ [$json.code, $json.phone, $json.client_id] }}", [660, -100], always=True))
    n.append(node("Decide", "n8n-nodes-base.code", 2, [880, -100], {"jsCode": ACTION_DECIDE}))
    n.append(iff("Go?", "={{ $json.go }}", [1100, -100]))
    n.append(mysql("Save", SAVE_SQL, SAVE_VALUES, [1320, -200], always=True))
    n.append(code("Saved?", ACTION_RESULT, [1540, -200]))
    n.append(iff("Publish?", "={{ $json.publish }}", [1760, -200]))
    pub = http("Push Live", "POST", LIVE_PUBLISH, [("Content-Type", "application/json")], [1980, -300],
               json_body="={{ JSON.stringify($json.message) }}", never_error=True)
    pub["onError"] = "continueRegularOutput"
    n.append(pub)
    n.append(code("Reply", "return [{ json: $('Saved?').first().json }];", [2200, -300]))
    n.append(respond([2420, 0]))
    link(c, "Webhook", "Check Request"); link(c, "Check Request", "Valid?")
    link(c, "Valid?", "Load", 0); link(c, "Valid?", "Respond", 1)
    link(c, "Load", "Decide"); link(c, "Decide", "Go?")
    link(c, "Go?", "Save", 0); link(c, "Go?", "Respond", 1)
    link(c, "Save", "Saved?"); link(c, "Saved?", "Publish?")
    link(c, "Publish?", "Push Live", 0); link(c, "Publish?", "Respond", 1)
    link(c, "Push Live", "Reply"); link(c, "Reply", "Respond")
    return workflow("AuctionAction026", "MyPaltan v2 - Auction Action", n, c)


if __name__ == '__main__':
    for name, w in [('auction_state', build_state()), ('auction_action', build_action())]:
        json.dump(w, open(os.path.join(OUT, f'{name}.json'), 'w'), indent=2)
        print(name, w['id'], len(w['nodes']), 'nodes')
