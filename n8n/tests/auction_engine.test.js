// node n8n/tests/auction_engine.test.js — plays a small auction through the shared rules.
const assert = require('assert');
const E = require('../builders/_auction_engine.js');

function fresh() {
  return {
    auction: { id: 1, status: 'SETUP', purse: 100000, squad_min: 3, squad_max: 4, bid_step: 1000, bid_slabs: [{ from: 10000, step: 2000 }],
      order_mode: 'SEQUENCE', round_no: 1, current_player_id: null, current_bid: null, current_entry_id: null, break_message: null, event_seq: 0 },
    categories: [{ id: 1, name: 'Icon', base_price: 20000, sort_order: 1 }, { id: 2, name: 'A', base_price: 5000, sort_order: 2 }],
    teams: [{ entry_id: 10, name: 'Sai Strikers', short: 'SSK', spent: 0, count: 0 }, { entry_id: 11, name: 'Gorai Lions', short: 'GCL', spent: 0, count: 0 }],
    players: [1, 2, 3, 4, 5].map(i => ({ id: i, player_no: i, name: `P${i}`, category_id: i === 1 ? 1 : 2, sale_status: 'AVAILABLE', entry_id: null, price: null, sold_round: null, sequence_no: i })),
    events: [],
  };
}
// Apply a decision the way the workflow saves it, and recompute team spend/count.
function apply(s, r) {
  assert.ok(!r.error, r.error);
  s.auction.event_seq++;
  Object.assign(s.auction, r.auction);
  for (const p of r.players) Object.assign(s.players.find(x => x.id === p.id), p);
  if (r.undo_seq) s.events.find(e => e.seq === r.undo_seq).data.undone = true;
  s.events.push({ seq: s.auction.event_seq, ...r.event });
  for (const t of s.teams) {
    const mine = s.players.filter(p => p.entry_id === t.entry_id && ['SOLD', 'RETAINED', 'OWNER'].includes(p.sale_status));
    t.spent = mine.reduce((x, p) => x + (p.price || 0), 0); t.count = mine.length;
  }
  return s;
}
const go = (s, action) => apply(s, E.decide(s, action));
const err = (s, action) => E.decide(s, action).error;

let s = fresh();
assert.match(err(s, { type: 'NEXT' }), /Start/);
go(s, { type: 'START' });
assert.match(err(s, { type: 'BID', entry_id: 10 }), /Bring up/);
go(s, { type: 'NEXT' });                                   // sequence: P1 (Icon, base 20000)
assert.strictEqual(s.auction.current_player_id, 1);
assert.strictEqual(E.nextBid(s), 20000);                  // opens at the base price
go(s, { type: 'BID', entry_id: 10 });
assert.strictEqual(s.auction.current_bid, 20000);
assert.match(err(s, { type: 'BID', entry_id: 10 }), /already has the highest bid/);
assert.strictEqual(E.nextBid(s), 22000);                  // slab: +2000 from 10000
assert.match(err(s, { type: 'BID', entry_id: 11, amount: 21000 }), /at least 22000/);
go(s, { type: 'BID', entry_id: 11 });
go(s, { type: 'BID', entry_id: 10, amount: 40000 });      // custom jump
// max bid: purse 100000, squad_min 3, cheapest base 5000 → must keep 2 × 5000 → max 90000
assert.strictEqual(E.teamStatus(s, s.teams[1]).max_bid, 90000);
assert.match(err(s, { type: 'BID', entry_id: 11, amount: 95000 }), /at most 90000/);
go(s, { type: 'UNDO' });                                  // back to GCL 22000
assert.strictEqual(s.auction.current_bid, 22000);
assert.strictEqual(s.auction.current_entry_id, 11);
go(s, { type: 'SOLD' });
assert.strictEqual(s.players[0].sale_status, 'SOLD');
assert.strictEqual(s.teams[1].spent, 22000);
assert.strictEqual(s.auction.current_player_id, null);
go(s, { type: 'UNDO' });                                  // undo the sale: P1 back on the block with the bid
assert.strictEqual(s.players[0].sale_status, 'AVAILABLE');
assert.strictEqual(s.auction.current_player_id, 1);
assert.strictEqual(s.auction.current_bid, 22000);
assert.strictEqual(s.teams[1].spent, 0);
go(s, { type: 'SOLD' });
// P2: nobody bids → unsold
go(s, { type: 'NEXT' });
assert.strictEqual(s.auction.current_player_id, 2);
assert.match(err(s, { type: 'SOLD' }), /No bid yet/);
assert.match(err(s, { type: 'NEXT' }), /Finish P2 first/);
go(s, { type: 'UNSOLD' });
assert.strictEqual(s.players[1].sale_status, 'UNSOLD');
// manual pick by number, and a player sold by mistake made available again
go(s, { type: 'NEXT', player_id: 4 });
go(s, { type: 'BID', entry_id: 10 });
go(s, { type: 'SOLD' });
go(s, { type: 'AVAILABLE', player_id: 4 });
assert.strictEqual(s.players[3].sale_status, 'AVAILABLE');
assert.strictEqual(s.teams[0].spent, 0);
// round 2 brings unsold P2 back
go(s, { type: 'ROUND' });
assert.strictEqual(s.auction.round_no, 2);
assert.strictEqual(s.players[1].sale_status, 'AVAILABLE');
go(s, { type: 'UNDO' });                                  // undo round 2
assert.strictEqual(s.auction.round_no, 1);
assert.strictEqual(s.players[1].sale_status, 'UNSOLD');
// break / resume
go(s, { type: 'BREAK', message: 'Back at 8:30' });
assert.strictEqual(s.auction.status, 'PAUSED');
assert.match(err(s, { type: 'NEXT' }), /Start or resume/);
go(s, { type: 'RESUME' });
// full squad
s.auction.squad_max = 1;
go(s, { type: 'NEXT', player_id: 3 });
assert.match(err(s, { type: 'BID', entry_id: 11 }), /full squad/);
go(s, { type: 'UNSOLD' });
s.auction.squad_max = 4;
// end
go(s, { type: 'END' });
assert.strictEqual(s.auction.status, 'COMPLETED');
assert.deepStrictEqual(s.events.at(-1).data.short_teams, [10, 11]);
// category mode picks Icon first
let c = fresh(); c.auction.order_mode = 'CATEGORY'; c.players[0].category_id = 2; c.players[4].category_id = 1;
go(c, { type: 'START' }); go(c, { type: 'NEXT' });
assert.strictEqual(c.auction.current_player_id, 5);
// a player with no category can't come up
let d = fresh(); d.players.forEach(p => { p.category_id = null; });
go(d, { type: 'START' });
assert.match(err(d, { type: 'NEXT' }), /No players left/);
assert.match(err(d, { type: 'NEXT', player_id: 2 }), /category first/);
console.log('auction engine: all checks passed');
