// node n8n/tests/auction_workflows.sim.js — runs the auction workflows' code nodes against a fake Load row.
const assert = require('assert');
const fs = require('fs');
const wf = name => JSON.parse(fs.readFileSync(`${__dirname}/../workflows/v2/${name}.json`, 'utf8'));
const nodeJs = (w, name) => w.nodes.find(n => n.name === name).parameters.jsCode;
function run(js, nodes, input) {
  const $ = name => ({ isExecuted: !!nodes[name], first: () => ({ json: nodes[name] || {} }), all: () => [].concat(nodes[name] || []).map(j => ({ json: j })) });
  const $input = { first: () => ({ json: input || {} }), all: () => [{ json: input || {} }] };
  const $getWorkflowStaticData = () => ({});
  const $env = { JWT_SECRET: 'x', B2_KEY_ID: 'k', B2_APPLICATION_KEY: 'k' };
  return new Function('$', '$input', '$getWorkflowStaticData', '$env', 'Buffer', `return (async () => { ${js} })();`)($, $input, $getWorkflowStaticData, $env, Buffer);
}
const row = (over = {}) => ({
  id: 3, tournament_id: 48, status: 'LIVE', is_trial: 1, purse: 100000, squad_min: 3, squad_max: 4, bid_step: 1000,
  bid_slabs: JSON.stringify([{ from: 10000, step: 2000 }]), order_mode: 'SEQUENCE', remote_bidding: 0, round_no: 1,
  current_player_id: 1, current_bid: 20000, current_entry_id: 10, break_message: null, event_seq: 7,
  code: 'TESTCP', tname: 'Test Cup', tlogo: 'tournament_assets/x.jpg', organizer_user_id: 27, viewer_id: 27, is_auctioneer: 0, owns: null, dup_seq: null,
  cats: JSON.stringify([{ id: 1, name: 'Icon', base_price: 20000, sort_order: 1 }, { id: 2, name: 'A', base_price: 5000, sort_order: 2 }]),
  teams: JSON.stringify([{ entry_id: 10, name: 'Test Lions', short: 'LIO', logo: 'team_assets/a.jpg', owners: null }, { entry_id: 11, name: 'Test Tigers', short: 'TIG', logo: null, owners: [{ name: 'Rahul', plays: 1 }] }]),
  players: JSON.stringify([1, 2, 3].map(i => ({ id: i, no: i, name: `P${i}`, role: 'ALL_ROUNDER', photo: `event_registrations/sspl/${i}.jpg`, category_id: i === 1 ? 1 : 2, sale_status: 'AVAILABLE', entry_id: null, price: null, sold_round: null, sequence_no: i }))),
  events: JSON.stringify([{ seq: 6, type: 'NEXT', player_id: 1, data: {} }, { seq: 7, type: 'BID', player_id: 1, entry_id: 10, amount: 20000, data: { prev: { auction: { current_bid: null, current_entry_id: null } } } }]),
  ...over,
});
(async () => {
  const act = wf('auction_action');
  const decide = nodeJs(act, 'Decide');
  const req = a => ({ action: { type: 'BID', entry_id: null, amount: null, player_id: null, message: '', ...a }, client_id: 'abcdefgh-1', seq: 7 });
  // A bid by the other team: next is 22000 (slab), saved as seq 8.
  let out = (await run(decide, { 'Check Request': req({ entry_id: 11 }), Load: row() }))[0].json;
  assert.strictEqual(out.go, true, JSON.stringify(out));
  assert.strictEqual(out.seq, 8); assert.strictEqual(out.expected, 7);
  assert.strictEqual(out.current_bid, 22000); assert.strictEqual(out.current_entry_id, 11);
  assert.strictEqual(out.publish.data.live.last_bids[0].amount, 22000);
  assert.strictEqual(out.publish.room, 'auction:3');
  // Stale screen (seq 6) → CHANGED.
  out = (await run(decide, { 'Check Request': { ...req({ entry_id: 11 }), seq: 6 }, Load: row() }))[0].json;
  assert.strictEqual(out.status, 409);
  // Not organiser / auctioneer → refused; owner may bid for his team only with remote bidding on.
  out = (await run(decide, { 'Check Request': req({ entry_id: 11 }), Load: row({ viewer_id: 99 }) }))[0].json;
  assert.strictEqual(out.status, 403);
  out = (await run(decide, { 'Check Request': req({ entry_id: 11 }), Load: row({ viewer_id: 99, owns: '[11]', remote_bidding: 1 }) }))[0].json;
  assert.strictEqual(out.go, true);
  out = (await run(decide, { 'Check Request': req({ entry_id: 10 }), Load: row({ viewer_id: 99, owns: '[11]', remote_bidding: 1 }) }))[0].json;
  assert.strictEqual(out.status, 403);
  // Same tap twice → duplicate, not saved again.
  out = (await run(decide, { 'Check Request': req({ entry_id: 11 }), Load: row({ dup_seq: 8 }) }))[0].json;
  assert.strictEqual(out.body.duplicate, true);
  // SOLD writes the player row; UNDO targets the sale.
  out = (await run(decide, { 'Check Request': req({ type: 'SOLD' }), Load: row() }))[0].json;
  assert.deepStrictEqual(JSON.parse(out.players), [{ id: 1, sale_status: 'SOLD', entry_id: 10, price: 20000, sold_round: 1 }]);
  assert.strictEqual(out.publish.data.live.teams.find(t => t.entry_id === 10).spent, 20000);
  // Engine error comes back as a message.
  out = (await run(decide, { 'Check Request': req({ entry_id: 10 }), Load: row() }))[0].json;
  assert.match(out.body.message, /already has the highest bid/);
  // State: signed photo links, roles, categories.
  const st = wf('auction_state');
  const build = nodeJs(st, 'Build Response');
  const res = (await run(build, { Load: row(), 'B2 Ready': { acct: { apiInfo: { storageApi: { downloadUrl: 'https://dl' } } }, links: {
    'Assets Link': { authorizationToken: 'A' }, 'Team Link': { authorizationToken: 'T' }, 'Photo Link': { authorizationToken: 'P' }, 'Registration Link': { authorizationToken: 'R' } } } }))[0].json;
  assert.strictEqual(res.status, 200, JSON.stringify(res));
  const body = res.body;
  assert.strictEqual(body.you.role, 'ORGANISER');
  assert.match(body.players[0].photo_url, /event_registrations\/sspl\/1\.jpg\?Authorization=R$/);
  assert.strictEqual(body.players[0].category, 'Icon');
  assert.strictEqual(body.auction.next_bid, 22000);
  assert.strictEqual(body.teams[1].owners[0].plays, true);
  assert.match(body.teams[0].logo_url, /team_assets\/a\.jpg\?Authorization=T$/);
  assert.strictEqual(body.last_bids[0].entry_id, 10);
  console.log('auction workflows: all checks passed');
})().catch(e => { console.error(e); process.exit(1); });
