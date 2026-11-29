// Player auction rules, shared by every screen (app, web dashboard, big screen) through the n8n auction workflows.
// Pure JavaScript: no database, no network. The workflow loads the auction, calls decide(), saves what it returns.
//
// state = {
//   auction:    { id, status, is_trial, purse, squad_min, squad_max, bid_step, bid_slabs: [{from, step}], order_mode,
//                 round_no, current_player_id, current_bid, current_entry_id, break_message, event_seq },
//   categories: [{ id, name, base_price, sort_order }],
//   teams:      [{ entry_id, name, short, spent, count }],      // count: players already in the squad (incl. owner-players)
//   players:    [{ id, player_no, name, category_id, sale_status, entry_id, price, sold_round, sequence_no }],
//   events:     [{ seq, type, data }],                          // recent events, newest last (for Undo)
// }
// action = { type, entry_id?, amount?, player_id?, message? }
//
// decide() returns { error } or { event: {type, player_id, entry_id, amount, data}, auction: {...changes},
// players: [{id, ...changes}], undo_seq? }. Every event's data.prev holds what it changed, so Undo puts it back.

const AUCTION_LIVE = ['current_player_id', 'current_bid', 'current_entry_id', 'round_no', 'status', 'break_message'];
const PLAYER_SALE = ['sale_status', 'entry_id', 'price', 'sold_round'];
const UNDOABLE = ['NEXT', 'BID', 'SOLD', 'UNSOLD', 'AVAILABLE', 'ROUND', 'ASSIGN'];

const n = v => (v === null || v === undefined || v === '' ? null : Number(v));
const pick = (o, keys) => Object.fromEntries(keys.map(k => [k, o[k] ?? null]));

/** Bid step at this price: the default step, or the slab for the highest "from" at or below the price. */
function stepAt(a, price) {
  let step = n(a.bid_step);
  for (const s of [...(a.bid_slabs || [])].sort((x, y) => x.from - y.from)) if (price >= s.from) step = n(s.step);
  return step;
}

function categoryOf(state, p) {
  return state.categories.find(c => c.id === p.category_id) || null;
}

/** Starting price for this player: his category's base price. */
function basePrice(state, p) {
  const c = categoryOf(state, p);
  return c ? n(c.base_price) : null;
}

/** Cheapest base price in the auction: what a team must keep per empty squad place. */
function minBase(state) {
  const prices = state.categories.map(c => n(c.base_price)).filter(v => v > 0);
  return prices.length ? Math.min(...prices) : 0;
}

/** A team's money and squad: purse left, players, and the most it can bid now while still filling its squad. */
function teamStatus(state, t) {
  const a = state.auction;
  const left = n(a.purse) - n(t.spent || 0);
  const count = n(t.count || 0);
  const full = count >= n(a.squad_max);
  const mustStillBuy = Math.max(0, n(a.squad_min) - count - 1); // places to fill after this player
  const maxBid = full ? 0 : Math.max(0, left - mustStillBuy * minBase(state));
  return { entry_id: t.entry_id, left, count, full, max_bid: maxBid };
}

/** The next bid for a team on the current player: the base price first, then the current bid plus the step. */
function nextBid(state) {
  const a = state.auction;
  const p = state.players.find(x => x.id === a.current_player_id);
  if (!p) return null;
  if (a.current_bid === null || a.current_bid === undefined) return basePrice(state, p);
  return n(a.current_bid) + stepAt(a, n(a.current_bid));
}

function shuffleIndex(len, rnd) {
  return Math.floor((rnd ?? Math.random)() * len);
}

/** Who comes up next: the picked player (manual), the next in sequence, the next category, or random. */
function pickNext(state, action, rnd) {
  const a = state.auction;
  const pool = state.players.filter(p => p.sale_status === 'AVAILABLE' && p.category_id !== null && p.category_id !== undefined);
  if (action.player_id) {
    const p = state.players.find(x => x.id === n(action.player_id));
    if (!p) return { error: 'Player not found.' };
    if (p.sale_status !== 'AVAILABLE') return { error: `${p.name} is not available (${p.sale_status.toLowerCase()}).` };
    if (p.category_id === null || p.category_id === undefined) return { error: `Put ${p.name} in a category first.` };
    return { player: p };
  }
  if (!pool.length) return { error: 'No players left in this round.' };
  if (a.order_mode === 'MANUAL') return { error: 'Pick the next player by number.' };
  if (a.order_mode === 'SEQUENCE') {
    const sorted = [...pool].sort((x, y) => (x.sequence_no ?? 1e9) - (y.sequence_no ?? 1e9) || (x.player_no ?? 1e9) - (y.player_no ?? 1e9));
    return { player: sorted[0] };
  }
  if (a.order_mode === 'CATEGORY') {
    const cats = [...state.categories].sort((x, y) => x.sort_order - y.sort_order || x.id - y.id);
    for (const c of cats) {
      const inCat = pool.filter(p => p.category_id === c.id);
      if (inCat.length) return { player: inCat[shuffleIndex(inCat.length, rnd)] };
    }
  }
  return { player: pool[shuffleIndex(pool.length, rnd)] };
}

function decide(state, action, opts = {}) {
  const a = state.auction;
  const type = String(action.type || '').toUpperCase();
  const live = a.status === 'LIVE';
  const current = state.players.find(p => p.id === a.current_player_id) || null;
  const prevAuction = pick(a, AUCTION_LIVE);
  const done = (event, auction = {}, players = [], extra = {}) => ({
    event: { ...event, type, data: { ...(event.data || {}), prev: { auction: prevAuction, players: players.map(p => pick(state.players.find(x => x.id === p.id), [...PLAYER_SALE, 'id'])) } } },
    auction, players, ...extra,
  });

  switch (type) {
    case 'START':
      if (a.status === 'COMPLETED') return { error: 'This auction has ended.' };
      if (live) return { error: 'The auction is already live.' };
      if (state.teams.length < 2) return { error: 'Add at least 2 approved teams first.' };
      if (!state.categories.length) return { error: 'Add the categories and base prices first.' };
      return done({}, { status: 'LIVE', break_message: null });

    case 'BREAK':
      if (!live) return { error: 'The auction is not live.' };
      return done({ data: { message: action.message || null } }, { status: 'PAUSED', break_message: String(action.message || '').slice(0, 120) || null });

    case 'RESUME':
      if (a.status !== 'PAUSED') return { error: 'The auction is not on a break.' };
      return done({}, { status: 'LIVE', break_message: null });

    case 'NEXT': {
      if (!live) return { error: 'Start or resume the auction first.' };
      if (current) return { error: `Finish ${current.name} first: Sold or Unsold.` };
      const r = pickNext(state, action, opts.rnd);
      if (r.error) return r;
      return done({ player_id: r.player.id }, { current_player_id: r.player.id, current_bid: null, current_entry_id: null });
    }

    case 'BID': {
      if (!live) return { error: 'The auction is not live.' };
      if (!current) return { error: 'Bring up a player first.' };
      const t = state.teams.find(x => x.entry_id === n(action.entry_id));
      if (!t) return { error: 'Team not found.' };
      if (n(a.current_entry_id) === t.entry_id) return { error: `${t.short || t.name} already has the highest bid.` };
      const min = nextBid(state);
      const amount = action.amount === undefined || action.amount === null || action.amount === '' ? min : n(action.amount);
      if (!Number.isInteger(amount) || amount <= 0) return { error: 'Enter a valid amount.' };
      if (amount < min) return { error: `The bid must be at least ${min}.` };
      const st = teamStatus(state, t);
      if (st.full) return { error: `${t.short || t.name} already has a full squad.` };
      if (amount > st.max_bid) return { error: `${t.short || t.name} can bid at most ${st.max_bid} (it must keep enough to fill its squad).` };
      return done({ player_id: current.id, entry_id: t.entry_id, amount }, { current_bid: amount, current_entry_id: t.entry_id });
    }

    case 'SOLD': {
      if (!live) return { error: 'The auction is not live.' };
      if (!current) return { error: 'No player is up.' };
      if (!a.current_entry_id) return { error: 'No bid yet. Use Unsold if nobody wants this player.' };
      return done({ player_id: current.id, entry_id: n(a.current_entry_id), amount: n(a.current_bid) },
        { current_player_id: null, current_bid: null, current_entry_id: null },
        [{ id: current.id, sale_status: 'SOLD', entry_id: n(a.current_entry_id), price: n(a.current_bid), sold_round: n(a.round_no) }]);
    }

    case 'UNSOLD': {
      if (!live) return { error: 'The auction is not live.' };
      if (!current) return { error: 'No player is up.' };
      return done({ player_id: current.id },
        { current_player_id: null, current_bid: null, current_entry_id: null },
        [{ id: current.id, sale_status: 'UNSOLD', entry_id: null, price: null, sold_round: n(a.round_no) }]);
    }

    case 'AVAILABLE': {
      // Bring back a player sold or marked unsold by mistake.
      const p = state.players.find(x => x.id === n(action.player_id));
      if (!p) return { error: 'Player not found.' };
      if (p.sale_status !== 'SOLD' && p.sale_status !== 'UNSOLD') return { error: `${p.name} is already available.` };
      return done({ player_id: p.id, entry_id: p.entry_id, amount: p.price }, {},
        [{ id: p.id, sale_status: 'AVAILABLE', entry_id: null, price: null, sold_round: null }]);
    }

    case 'ROUND': {
      // Next round: every unsold player goes back in the pool.
      if (current) return { error: `Finish ${current.name} first: Sold or Unsold.` };
      const unsold = state.players.filter(p => p.sale_status === 'UNSOLD');
      if (!unsold.length) return { error: 'There are no unsold players.' };
      return done({ data: { players: unsold.length } }, { round_no: n(a.round_no) + 1 },
        unsold.map(p => ({ id: p.id, sale_status: 'AVAILABLE', entry_id: null, price: null, sold_round: null })));
    }

    case 'UNDO': {
      const undone = new Set(state.events.filter(e => e.type === 'UNDO').map(e => n((e.data || {}).target)));
      const target = [...state.events].reverse().find(e => UNDOABLE.includes(e.type) && !undone.has(e.seq) && !(e.data || {}).undone);
      if (!target) return { error: 'Nothing to undo.' };
      const prev = (target.data || {}).prev || {};
      return {
        event: { type, player_id: target.player_id ?? null, entry_id: target.entry_id ?? null, amount: target.amount ?? null, data: { target: target.seq, undid: target.type } },
        auction: { ...(target.type === 'ROUND' || target.type === 'NEXT' || target.type === 'BID' || target.type === 'SOLD' || target.type === 'UNSOLD' ? prev.auction || {} : {}) },
        players: (prev.players || []).map(p => ({ ...p })),
        undo_seq: target.seq,
      };
    }

    case 'END': {
      if (current) return { error: `Finish ${current.name} first: Sold or Unsold.` };
      if (a.status === 'COMPLETED') return { error: 'The auction has already ended.' };
      const short = state.teams.map(t => teamStatus(state, t)).filter(s => s.count < n(a.squad_min));
      return done({ data: { short_teams: short.map(s => s.entry_id) } }, { status: 'COMPLETED', current_player_id: null, current_bid: null, current_entry_id: null, break_message: null });
    }

    default:
      return { error: 'Unknown action.' };
  }
}

/** What every screen shows for teams: purse left, squad size and max bid. */
function summary(state) {
  return {
    teams: state.teams.map(t => ({ ...t, ...teamStatus(state, t) })),
    next_bid: nextBid(state),
    counts: ['AVAILABLE', 'SOLD', 'UNSOLD'].reduce((o, s) => ({ ...o, [s.toLowerCase()]: state.players.filter(p => p.sale_status === s).length }), {}),
  };
}

if (typeof module !== 'undefined') module.exports = { decide, summary, stepAt, teamStatus, nextBid, minBase, basePrice };
