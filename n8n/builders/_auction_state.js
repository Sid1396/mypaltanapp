// Turns the auction "Load" row (one row, JSON columns) into the engine's state. Shared by the auction workflows.
const parseJ = v => (typeof v === 'string' ? (() => { try { return JSON.parse(v); } catch { return null; } })() : v);
const num = v => (v === null || v === undefined || v === '' ? null : Number(v));

function buildState(r) {
  const players = (parseJ(r.players) || []).map(p => ({
    id: num(p.id), player_no: num(p.no), name: p.name || 'Player', role: p.role || null, photo: p.photo || null,
    category_id: num(p.category_id), sale_status: p.sale_status, entry_id: num(p.entry_id), price: num(p.price),
    sold_round: num(p.sold_round), sequence_no: num(p.sequence_no),
  }));
  const teams = (parseJ(r.teams) || []).map(t => {
    const mine = players.filter(p => p.entry_id === num(t.entry_id) && ['SOLD', 'RETAINED', 'OWNER'].includes(p.sale_status));
    return {
      entry_id: num(t.entry_id), name: t.name, short: t.short || String(t.name || '').slice(0, 3).toUpperCase(), logo: t.logo || null,
      owners: parseJ(t.owners) || [], spent: mine.reduce((s, p) => s + (p.price || 0), 0), count: mine.length,
    };
  });
  const slabs = parseJ(r.bid_slabs) || [];
  return {
    auction: {
      id: num(r.id), tournament_id: num(r.tournament_id), status: r.status, is_trial: !!num(r.is_trial),
      purse: num(r.purse), squad_min: num(r.squad_min), squad_max: num(r.squad_max), bid_step: num(r.bid_step),
      bid_slabs: slabs.map(s => ({ from: num(s.from), step: num(s.step) })), order_mode: r.order_mode,
      remote_bidding: !!num(r.remote_bidding), round_no: num(r.round_no), current_player_id: num(r.current_player_id),
      current_bid: num(r.current_bid), current_entry_id: num(r.current_entry_id), break_message: r.break_message || null,
      event_seq: num(r.event_seq), scheduled_at: r.scheduled_at || null, venue: r.venue || null,
    },
    categories: (parseJ(r.cats) || []).map(c => ({ id: num(c.id), name: c.name, base_price: num(c.base_price), sort_order: num(c.sort_order) }))
      .sort((a, b) => a.sort_order - b.sort_order || a.id - b.id),
    teams: teams.sort((a, b) => a.entry_id - b.entry_id),
    players,
    events: (parseJ(r.events) || []).map(e => ({ seq: num(e.seq), type: e.type, player_id: num(e.player_id), entry_id: num(e.entry_id),
      amount: num(e.amount), data: parseJ(e.data) || {} })).sort((a, b) => a.seq - b.seq),
  };
}

/** The bids on the player who is up now (newest first), for "last bids". */
function lastBids(state) {
  const a = state.auction;
  if (!a.current_player_id) return [];
  const out = [];
  for (const e of [...state.events].reverse()) {
    if (e.type === 'NEXT' && e.player_id === a.current_player_id && !e.data.undone) break;
    if (e.type === 'BID' && e.player_id === a.current_player_id && !e.data.undone) out.push({ entry_id: e.entry_id, amount: e.amount });
    if (out.length >= 8) break;
  }
  return out;
}

/** What changes on every screen after an action (pushed live; screens already hold the player list). */
function liveView(state) {
  const s = summary(state);
  const a = state.auction;
  return {
    auction: { status: a.status, round_no: a.round_no, current_player_id: a.current_player_id, current_bid: a.current_bid,
      current_entry_id: a.current_entry_id, break_message: a.break_message, event_seq: a.event_seq, is_trial: a.is_trial },
    teams: s.teams.map(t => ({ entry_id: t.entry_id, spent: t.spent, left: t.left, count: t.count, max_bid: t.max_bid, full: t.full })),
    next_bid: s.next_bid, counts: s.counts, last_bids: lastBids(state),
  };
}
