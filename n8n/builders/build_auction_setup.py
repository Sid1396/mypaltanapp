"""Builds the auction set-up workflow: everything the organiser (and auctioneers) do before and around the auction,
from the app or the web dashboard.

  python3 build_auction_setup.py   → writes ../workflows/v2/auction_setup.json

POST v2/auction/setup {code, op, ...}
  create            {settings, categories}        organiser: the tournament gets an auction (first division)
  settings          {settings}                    purse, squad, steps/slabs, order, remote bidding, fees, owner-player price…
  categories        {categories: [{id?, name, base_price}]}   saved in this order; missing ones are removed
  team_add          {name, short, logo_key?, owner_name?, owner_phone?, plays?}
  team_update       {entry_id, name?, short?, logo_key?, owner_name?, owner_phone?}
  team_remove       {entry_id}                    only while it has bought nobody
  import            {slug, include_pending?}      web-form registrations (e.g. sspl) into the pool, numbered A–Z
  players           {players: [{id, category_id?, player_no?, sequence_no?, reg_status?}]}
  retain            {player_id, entry_id, price}  put a player straight into a team (off the auction)
  release           {player_id}                   undo a retain
  auctioneer_add    {phone, name?}  /  auctioneer_remove {phone}     organiser only
  trial             {on}                          trial mode (only before the auction goes live)
  reset             {}                            trial only: wipe bids and sales, back to set-up

Permission is checked in the SQL itself (organiser; auctioneers for everything except create and auctioneers).
Structural changes (settings, teams, import) are allowed while the auction is in set-up or in trial mode.
After a change, screens are told to reload (live push, type RELOAD).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(HERE, 'build_web_registration.py')).read().split('\nout = {}\n')[0])  # node helpers
APP_AUTH = open(os.path.join(HERE, '_app_auth.js')).read()
OUT = os.path.join(HERE, '..', 'workflows', 'v2')
LIVE_PUBLISH = "http://mypaltan-live:8080/publish"

CHECK_JS = APP_AUTH + r"""
const auth = verifyToken($json.headers);
if (!auth.ok) return [{ json: { ok: false, status: 401, body: { success: false, message: auth.error } } }];
const b = $json.body || {};
const bad = m => [{ json: { ok: false, status: 422, body: { success: false, message: m } } }];
const code = String(b.code || '').trim().toUpperCase();
if (!/^[A-Z0-9]{6}$/.test(code)) return bad('Tournament not found.');
const op = String(b.op || '');
const OPS = ['create', 'settings', 'categories', 'team_add', 'team_update', 'team_remove', 'import', 'players', 'retain', 'release',
  'auctioneer_add', 'auctioneer_remove', 'trial', 'reset'];
if (!OPS.includes(op)) return bad('Unknown set-up step.');
const int = (v, min, max) => { const x = Number(v); return Number.isInteger(x) && x >= min && x <= max ? x : NaN; };
const str = (v, max) => String(v ?? '').trim().slice(0, max);
const phone = v => { const p = String(v ?? '').replace(/\D/g, '').slice(-10); return /^[6-9]\d{9}$/.test(p) ? p : null; };
const p = {};
if (op === 'create' || op === 'settings') {
  const s = b.settings || {};
  const money = { purse: [1000, 1e9], bid_step: [1, 1e8], player_fee: [0, 1e6], owner_fee: [0, 1e7], owner_player_price: [0, 1e9] };
  for (const [k, [lo, hi]] of Object.entries(money)) if (s[k] !== undefined) { p[k] = int(s[k], lo, hi); if (Number.isNaN(p[k])) return bad(`Check ${k.replace(/_/g, ' ')}.`); }
  for (const k of ['squad_min', 'squad_max']) if (s[k] !== undefined) { p[k] = int(s[k], 1, 50); if (Number.isNaN(p[k])) return bad('Squad size must be 1 to 50.'); }
  if (p.squad_min && p.squad_max && p.squad_min > p.squad_max) return bad('Squad minimum is more than the maximum.');
  if (s.max_teams !== undefined) { p.max_teams = int(s.max_teams, 2, 64); if (Number.isNaN(p.max_teams)) return bad('Teams must be 2 to 64.'); }
  if (s.order_mode !== undefined) { if (!['RANDOM', 'SEQUENCE', 'CATEGORY', 'MANUAL'].includes(s.order_mode)) return bad('Pick how players come up.'); p.order_mode = s.order_mode; }
  if (s.remote_bidding !== undefined) p.remote_bidding = s.remote_bidding ? 1 : 0;
  if (s.bid_slabs !== undefined) {
    if (!Array.isArray(s.bid_slabs) || s.bid_slabs.length > 10) return bad('Check the bid slabs.');
    p.bid_slabs = s.bid_slabs.map(x => ({ from: int(x.from, 1, 1e9), step: int(x.step, 1, 1e8) }));
    if (p.bid_slabs.some(x => Number.isNaN(x.from) || Number.isNaN(x.step))) return bad('Each slab needs a "from" amount and a step.');
  }
  for (const k of ['scheduled_at', 'registration_deadline']) if (s[k] !== undefined) {
    p[k] = s[k] ? String(s[k]).replace('T', ' ').slice(0, 19) : null;
    if (p[k] && !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$/.test(p[k])) return bad('Check the date and time.');
    if (p[k] && p[k].length === 16) p[k] += ':00';
  }
  if (s.venue !== undefined) p.venue = str(s.venue, 100) || null;
  if (op === 'create' && !(p.purse && p.bid_step && p.squad_min && p.squad_max)) return bad('Set the purse, squad size and bid step.');
}
if (op === 'create' || op === 'categories') {
  const list = b.categories || [];
  if (!Array.isArray(list) || !list.length || list.length > 12) return bad('Add 1 to 12 categories.');
  p.categories = list.map(c => ({ id: c.id ? int(c.id, 1, 2e9) : null, name: str(c.name, 30), base_price: int(c.base_price, 1, 1e9) }));
  if (p.categories.some(c => !c.name || Number.isNaN(c.base_price) || Number.isNaN(c.id))) return bad('Each category needs a name and a base price.');
  if (new Set(p.categories.map(c => c.name.toLowerCase())).size !== p.categories.length) return bad('Category names must be different.');
}
if (op === 'team_add' || op === 'team_update') {
  if (op === 'team_update') { p.entry_id = int(b.entry_id, 1, 2e9); if (Number.isNaN(p.entry_id)) return bad('Team not found.'); }
  p.name = str(b.name, 60) || null;
  p.short = str(b.short, 4).toUpperCase() || null;
  if (op === 'team_add' && (!p.name || !p.short)) return bad('Enter the team name and a short name (up to 4 letters).');
  if (p.short && !/^[A-Z0-9]{2,4}$/.test(p.short)) return bad('Short name: 2 to 4 letters, e.g. SSK.');
  p.logo_key = b.logo_key ? str(b.logo_key, 255) : null;
  if (p.logo_key && !/^team_assets\/[A-Za-z0-9_\/.-]+$/.test(p.logo_key)) return bad('Upload the logo again.');
  p.owner_name = str(b.owner_name, 60) || null;
  p.owner_phone = b.owner_phone ? phone(b.owner_phone) : null;
  if (b.owner_phone && !p.owner_phone) return bad('Owner phone: 10 digits.');
  p.plays = b.plays ? 1 : 0;
  if (p.plays && !p.owner_name) return bad('Enter the owner\'s name to add him as a player.');
  // A team code nobody has (6 letters/digits); the database refuses a clash and the organiser just tries again.
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  p.team_code = Array.from({ length: 6 }, () => chars[Math.floor(Math.random() * chars.length)]).join('');
}
if (op === 'team_remove') { p.entry_id = int(b.entry_id, 1, 2e9); if (Number.isNaN(p.entry_id)) return bad('Team not found.'); }
if (op === 'import') {
  p.slug = str(b.slug, 30).toLowerCase();
  if (!/^[a-z0-9-]{2,30}$/.test(p.slug)) return bad('Which registrations? e.g. sspl');
  p.include_pending = b.include_pending ? 1 : 0;
}
if (op === 'players') {
  const list = b.players || [];
  if (!Array.isArray(list) || !list.length || list.length > 500) return bad('No players to save.');
  p.players = list.map(x => {
    const o = { id: int(x.id, 1, 2e9) };
    for (const k of ['category_id', 'player_no', 'sequence_no']) if (k in x) { o[k] = x[k] === null ? null : int(x[k], 1, k === 'category_id' ? 2e9 : 9999); o[k + '_set'] = 1; }
    if ('reg_status' in x) { o.reg_status = ['APPROVED', 'REJECTED', 'PENDING'].includes(x.reg_status) ? x.reg_status : NaN; }
    return o;
  });
  if (p.players.some(o => Object.values(o).some(v => Number.isNaN(v)))) return bad('Check the player numbers and categories.');
  const nos = p.players.filter(o => o.player_no).map(o => o.player_no);
  if (new Set(nos).size !== nos.length) return bad('Two players have the same number.');
}
if (op === 'retain') {
  p.player_id = int(b.player_id, 1, 2e9); p.entry_id = int(b.entry_id, 1, 2e9); p.price = int(b.price, 0, 1e9);
  if ([p.player_id, p.entry_id, p.price].some(Number.isNaN)) return bad('Pick the player, the team and the price.');
}
if (op === 'release') { p.player_id = int(b.player_id, 1, 2e9); if (Number.isNaN(p.player_id)) return bad('Player not found.'); }
if (op === 'auctioneer_add' || op === 'auctioneer_remove') {
  p.phone = phone(b.phone);
  if (!p.phone) return bad('Phone: 10 digits.');
  p.name = str(b.name, 60) || 'Auctioneer';
}
if (op === 'trial') p.on = b.on ? 1 : 0;
return [{ json: { ok: true, op, phone: auth.phone, code, p: JSON.stringify(p) } }];
"""

# $1 op, $2 phone, $3 tournament code, $4 payload JSON (checked above).
SQL = r"""
SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci;
SET @op = $1, @ph = $2, @p = CAST($4 AS JSON), @n = 0, @err = NULL, @created = 0;
SET @t = NULL, @org = NULL;
SELECT id, organizer_user_id INTO @t, @org FROM tournaments WHERE code = $3 AND kind = 'TOURNAMENT' LIMIT 1;
SET @me = (SELECT id FROM app_users WHERE phone = @ph LIMIT 1);
SET @a = (SELECT id FROM auctions WHERE tournament_id = @t ORDER BY id LIMIT 1);
SET @isorg = (@me IS NOT NULL AND @me = @org);
SET @isauc = (SELECT COUNT(*) > 0 FROM tournament_officials WHERE tournament_id = @t AND role = 'AUCTIONEER' AND (user_id = @me OR phone = @ph));
SET @can = IF(@op IN ('create', 'auctioneer_add', 'auctioneer_remove'), @isorg, @isorg OR @isauc);
SET @status = (SELECT status FROM auctions WHERE id = @a);
SET @trial = (SELECT is_trial FROM auctions WHERE id = @a);
SET @open = (@status = 'SETUP' OR @trial = 1);
START TRANSACTION;

-- create (then the settings + categories steps below fill it in)
INSERT INTO auctions (tournament_id, division_id, purse, squad_min, squad_max, bid_step, max_teams, owner_invite_code)
  SELECT @t, (SELECT id FROM tournament_divisions WHERE tournament_id = @t ORDER BY sort_order, id LIMIT 1),
    JSON_VALUE(@p, '$.purse' RETURNING SIGNED), JSON_VALUE(@p, '$.squad_min' RETURNING SIGNED), JSON_VALUE(@p, '$.squad_max' RETURNING SIGNED),
    JSON_VALUE(@p, '$.bid_step' RETURNING SIGNED), COALESCE(JSON_VALUE(@p, '$.max_teams' RETURNING SIGNED), (SELECT max_teams FROM tournaments WHERE id = @t)),
    UPPER(SUBSTRING(MD5(CONCAT(RAND(), @t)), 1, 8))
  FROM DUAL WHERE @op = 'create' AND @can AND @t IS NOT NULL AND @a IS NULL;
SET @created = (@op = 'create' AND ROW_COUNT() = 1);
SET @a = IF(@created, LAST_INSERT_ID(), @a);
SET @status = (SELECT status FROM auctions WHERE id = @a);
SET @open = (@status = 'SETUP' OR (SELECT is_trial FROM auctions WHERE id = @a) = 1);
UPDATE tournaments SET team_mode = 'AUCTION' WHERE id = @t AND @created;

-- settings
UPDATE auctions SET
  purse = COALESCE(JSON_VALUE(@p, '$.purse' RETURNING SIGNED), purse),
  squad_min = COALESCE(JSON_VALUE(@p, '$.squad_min' RETURNING SIGNED), squad_min),
  squad_max = COALESCE(JSON_VALUE(@p, '$.squad_max' RETURNING SIGNED), squad_max),
  bid_step = COALESCE(JSON_VALUE(@p, '$.bid_step' RETURNING SIGNED), bid_step),
  bid_slabs = IF(JSON_CONTAINS_PATH(@p, 'one', '$.bid_slabs'), JSON_EXTRACT(@p, '$.bid_slabs'), bid_slabs),
  order_mode = COALESCE(JSON_VALUE(@p, '$.order_mode'), order_mode),
  remote_bidding = COALESCE(JSON_VALUE(@p, '$.remote_bidding' RETURNING SIGNED), remote_bidding),
  player_fee = COALESCE(JSON_VALUE(@p, '$.player_fee' RETURNING SIGNED), player_fee),
  owner_fee = COALESCE(JSON_VALUE(@p, '$.owner_fee' RETURNING SIGNED), owner_fee),
  owner_player_price = COALESCE(JSON_VALUE(@p, '$.owner_player_price' RETURNING SIGNED), owner_player_price),
  max_teams = COALESCE(JSON_VALUE(@p, '$.max_teams' RETURNING SIGNED), max_teams),
  scheduled_at = IF(JSON_CONTAINS_PATH(@p, 'one', '$.scheduled_at'), JSON_VALUE(@p, '$.scheduled_at' RETURNING DATETIME), scheduled_at),
  registration_deadline = IF(JSON_CONTAINS_PATH(@p, 'one', '$.registration_deadline'), JSON_VALUE(@p, '$.registration_deadline' RETURNING DATETIME), registration_deadline),
  venue = IF(JSON_CONTAINS_PATH(@p, 'one', '$.venue'), JSON_VALUE(@p, '$.venue'), venue)
WHERE id = @a AND (@created OR @op = 'settings') AND @can AND @open;
-- the owner-players' price follows the setting
UPDATE auction_players SET price = (SELECT owner_player_price FROM auctions WHERE id = @a)
  WHERE auction_id = @a AND sale_status = 'OWNER' AND @op = 'settings' AND @can AND @open AND JSON_CONTAINS_PATH(@p, 'one', '$.owner_player_price');

-- categories: update the listed ones, add new ones, remove the rest (their players go back to "no category")
UPDATE auction_categories c JOIN JSON_TABLE(@p, '$.categories[*]' COLUMNS (ord FOR ORDINALITY, id INT PATH '$.id', name VARCHAR(30) PATH '$.name', base_price INT PATH '$.base_price')) j
  ON j.id = c.id SET c.name = CONCAT('~', c.id)
  WHERE c.auction_id = @a AND (@created OR @op = 'categories') AND @can;
DELETE FROM auction_categories WHERE auction_id = @a AND @op = 'categories' AND @can
  AND id NOT IN (SELECT j.id FROM JSON_TABLE(@p, '$.categories[*]' COLUMNS (id INT PATH '$.id')) j WHERE j.id IS NOT NULL);
UPDATE auction_categories c JOIN JSON_TABLE(@p, '$.categories[*]' COLUMNS (ord FOR ORDINALITY, id INT PATH '$.id', name VARCHAR(30) PATH '$.name', base_price INT PATH '$.base_price')) j
  ON j.id = c.id SET c.name = j.name, c.base_price = j.base_price, c.sort_order = j.ord
  WHERE c.auction_id = @a AND (@created OR @op = 'categories') AND @can;
INSERT INTO auction_categories (auction_id, name, base_price, sort_order)
  SELECT @a, j.name, j.base_price, j.ord FROM JSON_TABLE(@p, '$.categories[*]' COLUMNS (ord FOR ORDINALITY, id INT PATH '$.id', name VARCHAR(30) PATH '$.name', base_price INT PATH '$.base_price')) j
  WHERE j.id IS NULL AND (@created OR @op = 'categories') AND @can AND @a IS NOT NULL;

-- team_add: team + approved entry + owner (+ the owner as a player when he plays)
SET @full = (SELECT COUNT(*) FROM tournament_entries e JOIN auctions a ON a.id = @a WHERE e.tournament_id = @t AND e.division_id = a.division_id AND e.status = 'APPROVED')
  >= (SELECT max_teams FROM auctions WHERE id = @a);
SET @err = IF(@op = 'team_add' AND @can AND @full, 'All team places are taken. Raise the number of teams first.', @err);
INSERT INTO teams (code, sport, name, short_name, logo_key, area, city, captain_user_id)
  SELECT JSON_VALUE(@p, '$.team_code'), 'CRICKET', JSON_VALUE(@p, '$.name'), JSON_VALUE(@p, '$.short'),
    COALESCE(JSON_VALUE(@p, '$.logo_key'), (SELECT logo_key FROM tournaments WHERE id = @t)), (SELECT area FROM tournaments WHERE id = @t), 'Mumbai', @org
  FROM DUAL WHERE @op = 'team_add' AND @can AND @open AND NOT @full AND @a IS NOT NULL;
SET @team = IF(@op = 'team_add' AND ROW_COUNT() = 1, LAST_INSERT_ID(), NULL);
INSERT INTO tournament_entries (tournament_id, division_id, group_no, team_id, registered_by, status, payment_method, amount, reviewed_by, reviewed_at)
  SELECT @t, division_id, 1, @team, @org, 'APPROVED', 'NONE', 0, @me, NOW() FROM auctions WHERE id = @a AND @team IS NOT NULL;
SET @entry = IF(@team IS NOT NULL, LAST_INSERT_ID(), NULL);
INSERT INTO auction_owners (entry_id, user_id, name, phone, plays)
  SELECT @entry, (SELECT id FROM app_users WHERE phone = JSON_VALUE(@p, '$.owner_phone') LIMIT 1), JSON_VALUE(@p, '$.owner_name'), JSON_VALUE(@p, '$.owner_phone'),
    JSON_VALUE(@p, '$.plays' RETURNING SIGNED)
  FROM DUAL WHERE @entry IS NOT NULL AND (JSON_VALUE(@p, '$.owner_name') IS NOT NULL OR JSON_VALUE(@p, '$.owner_phone') IS NOT NULL);
INSERT INTO auction_players (auction_id, name, phone, reg_status, sale_status, entry_id, price, sold_round)
  SELECT @a, JSON_VALUE(@p, '$.owner_name'), JSON_VALUE(@p, '$.owner_phone'), 'APPROVED', 'OWNER', @entry, owner_player_price, 0
  FROM auctions WHERE id = @a AND @entry IS NOT NULL AND JSON_VALUE(@p, '$.plays' RETURNING SIGNED) = 1;
SET @n = IF(@op = 'team_add', IF(@entry IS NULL, 0, 1), @n);

-- team_update
UPDATE teams tm JOIN tournament_entries e ON e.team_id = tm.id
  SET tm.name = COALESCE(JSON_VALUE(@p, '$.name'), tm.name), tm.short_name = COALESCE(JSON_VALUE(@p, '$.short'), tm.short_name),
      tm.logo_key = COALESCE(JSON_VALUE(@p, '$.logo_key'), tm.logo_key)
  WHERE e.id = JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED) AND e.tournament_id = @t AND @op = 'team_update' AND @can;
SET @n = IF(@op = 'team_update', ROW_COUNT(), @n);
UPDATE auction_owners o JOIN tournament_entries e ON e.id = o.entry_id
  SET o.name = COALESCE(JSON_VALUE(@p, '$.owner_name'), o.name), o.phone = COALESCE(JSON_VALUE(@p, '$.owner_phone'), o.phone)
  WHERE e.id = JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED) AND e.tournament_id = @t AND o.role = 'OWNER' AND @op = 'team_update' AND @can;
-- a team with no owner yet gets one
INSERT INTO auction_owners (entry_id, user_id, name, phone, plays)
  SELECT e.id, (SELECT id FROM app_users WHERE phone = JSON_VALUE(@p, '$.owner_phone') LIMIT 1), JSON_VALUE(@p, '$.owner_name'), JSON_VALUE(@p, '$.owner_phone'), 0
  FROM tournament_entries e
  WHERE e.id = JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED) AND e.tournament_id = @t AND @op = 'team_update' AND @can
    AND (JSON_VALUE(@p, '$.owner_name') IS NOT NULL OR JSON_VALUE(@p, '$.owner_phone') IS NOT NULL)
    AND NOT EXISTS (SELECT 1 FROM auction_owners o WHERE o.entry_id = e.id AND o.role = 'OWNER');
UPDATE auction_players pl SET pl.name = COALESCE(JSON_VALUE(@p, '$.owner_name'), pl.name)
  WHERE pl.auction_id = @a AND pl.entry_id = JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED) AND pl.sale_status = 'OWNER' AND @op = 'team_update' AND @can;

-- team_remove (only if it has bought nobody)
SET @rm = IF(@op = 'team_remove' AND @can AND @open, JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED), NULL);
SET @err = IF(@rm IS NOT NULL AND EXISTS (SELECT 1 FROM auction_players WHERE auction_id = @a AND entry_id = @rm AND sale_status IN ('SOLD', 'RETAINED')),
  'This team has players. Make them available again first.', @err);
DELETE FROM auction_players WHERE auction_id = @a AND entry_id = @rm AND sale_status = 'OWNER' AND @err IS NULL;
DELETE FROM tournament_entries WHERE id = @rm AND tournament_id = @t AND @err IS NULL;
SET @n = IF(@op = 'team_remove', ROW_COUNT(), @n);

-- import web-form registrations (paid ones; pending too if asked), numbered after the existing players, A–Z
INSERT INTO auction_players (auction_id, registration_id, name, phone, role, photo_key, reg_status, proof_key, reviewed_at)
  SELECT @a, r.id, r.name, r.phone, r.category, r.photo_key, 'APPROVED', r.payment_key, NOW()
  FROM event_registrations r
  WHERE r.event_slug = JSON_VALUE(@p, '$.slug') AND (r.payment_status = 'PAID' OR JSON_VALUE(@p, '$.include_pending' RETURNING SIGNED) = 1)
    AND @op = 'import' AND @can AND @open AND @a IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM auction_players x WHERE x.auction_id = @a AND x.registration_id = r.id);
SET @n = IF(@op = 'import', ROW_COUNT(), @n);
UPDATE auction_players p JOIN (
    SELECT id, ROW_NUMBER() OVER (ORDER BY name, id) + (SELECT COALESCE(MAX(player_no), 0) FROM auction_players WHERE auction_id = @a) AS rn
    FROM auction_players WHERE auction_id = @a AND player_no IS NULL AND sale_status <> 'OWNER'
  ) x ON x.id = p.id
  SET p.player_no = x.rn WHERE @op = 'import' AND @can;

-- players: category / number / order / approval, many at once
UPDATE auction_players p JOIN JSON_TABLE(@p, '$.players[*]' COLUMNS (
    id INT PATH '$.id',
    category_id INT PATH '$.category_id', cat_set INT PATH '$.category_id_set',
    player_no INT PATH '$.player_no', no_set INT PATH '$.player_no_set',
    sequence_no INT PATH '$.sequence_no', seq_set INT PATH '$.sequence_no_set',
    reg_status VARCHAR(10) PATH '$.reg_status')) j ON j.id = p.id
  LEFT JOIN auction_categories c ON c.id = j.category_id AND c.auction_id = @a
  SET p.category_id = IF(j.cat_set = 1, c.id, p.category_id),
      p.player_no = IF(j.no_set = 1, j.player_no, p.player_no),
      p.sequence_no = IF(j.seq_set = 1, j.sequence_no, p.sequence_no),
      p.reg_status = COALESCE(j.reg_status, p.reg_status)
  WHERE p.auction_id = @a AND @op = 'players' AND @can;
SET @n = IF(@op = 'players', ROW_COUNT(), @n);

-- retain / release (straight into a team at a fixed price, off the auction)
UPDATE auction_players p JOIN tournament_entries e ON e.id = JSON_VALUE(@p, '$.entry_id' RETURNING SIGNED) AND e.tournament_id = @t
  SET p.sale_status = 'RETAINED', p.entry_id = e.id, p.price = JSON_VALUE(@p, '$.price' RETURNING SIGNED), p.sold_round = 0
  WHERE p.id = JSON_VALUE(@p, '$.player_id' RETURNING SIGNED) AND p.auction_id = @a AND p.sale_status = 'AVAILABLE' AND @op = 'retain' AND @can;
SET @n = IF(@op = 'retain', ROW_COUNT(), @n);
UPDATE auction_players SET sale_status = 'AVAILABLE', entry_id = NULL, price = NULL, sold_round = NULL
  WHERE id = JSON_VALUE(@p, '$.player_id' RETURNING SIGNED) AND auction_id = @a AND sale_status = 'RETAINED' AND @op = 'release' AND @can;
SET @n = IF(@op = 'release', ROW_COUNT(), @n);

-- auctioneers (organiser only)
INSERT INTO tournament_officials (tournament_id, role, name, phone, user_id)
  SELECT @t, 'AUCTIONEER', JSON_VALUE(@p, '$.name'), JSON_VALUE(@p, '$.phone'), (SELECT id FROM app_users WHERE phone = JSON_VALUE(@p, '$.phone') LIMIT 1)
  FROM DUAL WHERE @op = 'auctioneer_add' AND @can AND @t IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM tournament_officials WHERE tournament_id = @t AND role = 'AUCTIONEER' AND phone = JSON_VALUE(@p, '$.phone'));
SET @n = IF(@op = 'auctioneer_add', ROW_COUNT(), @n);
DELETE FROM tournament_officials WHERE tournament_id = @t AND role = 'AUCTIONEER' AND phone = JSON_VALUE(@p, '$.phone') AND @op = 'auctioneer_remove' AND @can;
SET @n = IF(@op = 'auctioneer_remove', ROW_COUNT(), @n);

-- trial mode on/off (before the auction goes live), and reset (trial only)
UPDATE auctions SET is_trial = JSON_VALUE(@p, '$.on' RETURNING SIGNED) WHERE id = @a AND status = 'SETUP' AND @op = 'trial' AND @can;
SET @n = IF(@op = 'trial', ROW_COUNT(), @n);
SET @err = IF(@op = 'reset' AND @can AND COALESCE(@trial, 0) = 0, 'Reset works only in trial mode.', @err);
DELETE FROM auction_events WHERE auction_id = @a AND @op = 'reset' AND @can AND @trial = 1;
UPDATE auction_players SET sale_status = 'AVAILABLE', entry_id = NULL, price = NULL, sold_round = NULL, sold_at = NULL
  WHERE auction_id = @a AND sale_status IN ('SOLD', 'UNSOLD') AND @op = 'reset' AND @can AND @trial = 1;
UPDATE auctions SET status = 'SETUP', round_no = 1, current_player_id = NULL, current_bid = NULL, current_entry_id = NULL, break_message = NULL,
  started_at = NULL, ended_at = NULL, event_seq = event_seq + 1
  WHERE id = @a AND @op = 'reset' AND @can AND @trial = 1;
SET @n = IF(@op = 'reset', ROW_COUNT(), @n);

COMMIT;
SELECT @can AS can_do, @created AS created, @t AS tournament_id, @a AS auction_id, @n AS changed, @err AS error, @open AS open_for_setup,
  (SELECT event_seq FROM auctions WHERE id = @a) AS event_seq
"""

RESULT_JS = r"""
const req = $('Check Request').first().json;
const r = $input.all().map(i => i.json).find(x => x && 'can_do' in x) || {};
const fail = (status, message) => [{ json: { publish: false, status, body: { success: false, message } } }];
// A database refusal (e.g. two players with the same number, a team code clash): nothing was saved.
if (!('can_do' in r)) return fail(422, 'Could not save that change (a number or name may already be used). Please try again.');
if (!r.tournament_id) return fail(404, 'Tournament not found.');
if (!Number(r.can_do)) return fail(403, ['create', 'auctioneer_add', 'auctioneer_remove'].includes(req.op)
  ? 'Only the organiser can do this.' : 'Only the organiser or an auctioneer can change the auction.');
if (r.error) return fail(422, r.error);
if (['settings', 'team_add', 'team_remove', 'import'].includes(req.op) && !Number(r.open_for_setup))
  return fail(422, 'The auction is live. Turn on trial mode or wait until it ends to change this.');
if (req.op === 'create' && !Number(r.created)) return fail(422, r.auction_id ? 'This tournament already has an auction.' : 'Could not create the auction.');
const body = { success: true, op: req.op, auction_id: Number(r.auction_id) || null, changed: Number(r.changed) || 0 };
const seq = Number(r.event_seq);
return [{ json: { publish: !!r.auction_id && Number.isInteger(seq), status: 200, body,
  message: { room: `auction:${r.auction_id}`, seq: Number.isInteger(seq) ? seq : 0, data: { type: 'RELOAD', op: req.op } } } }];
"""

n, c = [], {}
n.append(webhook("v2/auction/setup", "POST"))
n.append(code("Check Request", CHECK_JS, [220, 0]))
n.append(iff("Valid?", "={{ $json.ok }}", [440, 0]))
n.append(mysql("Save", " ".join(l for l in SQL.strip().splitlines() if not l.strip().startswith('--')), "={{ [$json.op, $json.phone, $json.code, $json.p] }}", [660, -100],
               always=True, continue_on_error=True))
n.append(code("Result", RESULT_JS, [880, -100]))
n.append(iff("Publish?", "={{ $json.publish }}", [1100, -100]))
pub = http("Push Live", "POST", LIVE_PUBLISH, [("Content-Type", "application/json")], [1320, -200], json_body="={{ JSON.stringify($json.message) }}", never_error=True)
pub["onError"] = "continueRegularOutput"
n.append(pub)
n.append(code("Reply", "return [{ json: $('Result').first().json }];", [1540, -200]))
n.append(respond([1760, 0]))
link(c, "Webhook", "Check Request"); link(c, "Check Request", "Valid?")
link(c, "Valid?", "Save", 0); link(c, "Valid?", "Respond", 1)
link(c, "Save", "Result"); link(c, "Result", "Publish?")
link(c, "Publish?", "Push Live", 0); link(c, "Publish?", "Respond", 1)
link(c, "Push Live", "Reply"); link(c, "Reply", "Respond")
w = workflow("AuctionSetup026m", "MyPaltan v2 - Auction Setup", n, c)
json.dump(w, open(os.path.join(OUT, 'auction_setup.json'), 'w'), indent=2)
print('auction_setup', w['id'], len(w['nodes']), 'nodes')
