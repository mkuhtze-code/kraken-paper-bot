/* Node unit tests for "Send to a bot" on the backtest page (plain assert).
 * Run directly: node tests/send_to_bot_unit.js
 * Also run from tests/test_send_to_bot.py so the Python suite covers it.
 *
 * Covers market/timeframe/rule-type matching only, blocked day-trade and
 * protected bots, rule override mapping, auto_tune record fields and the
 * no-loosening guard for risk, fee and slippage.
 */
'use strict';

const assert = require('assert');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const S = require(path.join(ROOT, 'docs', 'backtest-send.js'));
const BT = require(path.join(ROOT, 'docs', 'backtest-engine.js'));

// Self-contained fixture bots (the live registry changes and must not break this unit test).
const BOTS = [
  { id: 'crypto-btc-eth', name: 'Crypto BTC/ETH', market: 'crypto', timeframe: '4h', symbols: ['BTC/USD', 'ETH/USD'],
    strategy: 'trend', profile: 'crypto-btceth-v2', enabled: true, data_source: 'kraken', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01, slippage_mode: 'measured',
    rule_settings: { ma_period: 100, exit_ma: 100, breakout: 55, slope_lb: 5, atr_period: 14, stop_mode: 'atr', stop_value: 3 } },
  { id: 'crypto-xrp', name: 'Crypto XRP', market: 'crypto', timeframe: '15m', symbols: ['XRP/USD'],
    strategy: 'trend', profile: 'crypto', enabled: true, data_source: 'kraken', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01, slippage_mode: 'measured',
    rule_settings: { ma_period: 100, exit_ma: 100, breakout: 55, slope_lb: 5, atr_period: 14, stop_mode: 'atr', stop_value: 3 } },
  { id: 'crypto-xrp-15m', name: 'Crypto XRP 15m', market: 'crypto', timeframe: '15m', symbols: ['XRP/USD'],
    strategy: 'trend', profile: 'crypto', enabled: true, data_source: 'kraken', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01, slippage_mode: 'measured' },
  { id: 'stock-nvda', name: 'Stock NVDA', market: 'stock', timeframe: '1d', symbols: ['NVDA'],
    strategy: 'trend', profile: 'stock', enabled: true, data_source: 'yahoo', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01 },
  { id: 'forex-eurusd', name: 'Forex EUR/USD', market: 'forex', timeframe: '1d', symbols: ['EUR/USD'],
    strategy: 'trend', profile: 'forex', enabled: true, data_source: 'yahoo', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01 },
  { id: 'forex-orb', name: 'Forex ORB', market: 'forex', timeframe: '15m', symbols: ['EUR/USD', 'GBP/USD', 'USD/JPY'],
    strategy: 'orb', profile: 'forex-orb', enabled: false, data_source: 'histdata', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'pct', risk_value: 0.01, settings: {} },
  { id: 'crypto-btc-day', name: 'Crypto BTC Day', market: 'crypto', timeframe: '15m', symbols: ['BTC/USD'],
    strategy: 'daytrade', profile: 'crypto-daytrade', enabled: true, data_source: 'kraken', wallet: 10000,
    leverage: 2, leverage_max: 50, risk_mode: 'usd', risk_value: 250 },
  { id: 'crypto-day-median', name: 'Crypto Day Median', market: 'crypto', timeframe: '15m', symbols: ['BTC/USD', 'ETH/USD', 'XRP/USD'],
    strategy: 'daytrade', profile: 'crypto-daytrade-median', enabled: true, data_source: 'binance', wallet: 10000,
    leverage: 1, leverage_max: 1, risk_mode: 'usd', risk_value: 250 }
];

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('ok ' + passed + ' - ' + name);
  } catch (err) {
    console.error('FAIL - ' + name);
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
}

function trendCandidate(extra) {
  return BT.normaliseParams(Object.assign({
    entry_ma: 100, exit_ma: 100, breakout: 55, slope_lb: 5, atr_period: 14,
    stop_mode: 'atr', stop_value: 3.0, risk_pct: 0.01, fee: 0.001,
    slippage: 0.000155, starting_balance: 10000
  }, extra || {}));
}
function orbCandidate(extra) {
  return BT.normaliseOrbParams(Object.assign({
    strategy: 'orb', band_candle_minutes: 60, band_candles: 2, stop_mode: 'band',
    stop_atr: 1.5, atr_period: 14, exit_mode: 'day_close', max_band_atr: 6,
    risk_pct: 0.01, slippage: 0.0005, starting_balance: 10000
  }, extra || {}));
}
function byId(id) {
  return BOTS.filter(function (b) { return b.id === id; })[0];
}
function xrp4h(extra) {
  const bot = Object.assign({}, byId('crypto-xrp'), { timeframe: '4h', symbols: ['XRP/USD'] });
  delete bot.auto_tune;
  delete bot.settings;
  return Object.assign(bot, extra || {});
}

test('eligible bots: only matching market, timeframe and rule type from the dashboard list', function () {
  const crypto4h = S.eligibleBots(BOTS, { market: 'crypto', timeframe: '4h', strategy: 'trend' });
  assert.deepStrictEqual(crypto4h.map(function (b) { return b.id; }), ['crypto-btc-eth']);
  const btcEth = crypto4h[0];
  assert.strictEqual(btcEth.name, 'Crypto BTC/ETH');
  assert.deepStrictEqual(btcEth.symbols, ['BTC/USD', 'ETH/USD']);
  assert.strictEqual(btcEth.timeframe, '4h');
  assert.strictEqual(btcEth.profile, 'crypto-btceth-v2');
  assert.strictEqual(btcEth.enabled, true);
  assert.strictEqual(btcEth.market, 'crypto');

  const crypto15m = S.eligibleBots(BOTS, { market: 'crypto', timeframe: '15m', strategy: 'trend' });
  assert.ok(crypto15m.map(function (b) { return b.id; }).indexOf('crypto-xrp-15m') >= 0);

  const stock1d = S.eligibleBots(BOTS, { market: 'stock', timeframe: '1d', strategy: 'trend' });
  assert.deepStrictEqual(stock1d.map(function (b) { return b.id; }), ['stock-nvda']);

  const forex1d = S.eligibleBots(BOTS, { market: 'forex', timeframe: '1d', strategy: 'trend' });
  assert.deepStrictEqual(forex1d.map(function (b) { return b.id; }), ['forex-eurusd']);
});

test('eligible bots: ORB run offers only matching ORB bots and shows disabled status', function () {
  const orb = S.eligibleBots(BOTS, { market: 'forex', timeframe: '15m', strategy: 'orb' });
  assert.deepStrictEqual(orb.map(function (b) { return b.id; }), ['forex-orb']);
  assert.strictEqual(orb[0].enabled, false);
  assert.strictEqual(orb[0].profile, 'forex-orb');
  assert.strictEqual(orb[0].strategy, 'orb');

  const cryptoOrb = S.eligibleBots(BOTS, { market: 'crypto', timeframe: '4h', strategy: 'orb' });
  assert.deepStrictEqual(cryptoOrb, []);
});

test('eligible bots: trend and ORB never cross over, even with the same market and timeframe', function () {
  const bots = [
    { id: 't', name: 'Trend', market: 'crypto', timeframe: '4h', strategy: 'trend', profile: 'crypto', enabled: true },
    { id: 'o', name: 'Orb', market: 'crypto', timeframe: '4h', strategy: 'orb', profile: 'forex-orb', enabled: true }
  ];
  assert.deepStrictEqual(S.eligibleBots(bots, { market: 'crypto', timeframe: '4h', strategy: 'trend' }).map(function (b) { return b.id; }), ['t']);
  assert.deepStrictEqual(S.eligibleBots(bots, { market: 'crypto', timeframe: '4h', strategy: 'orb' }).map(function (b) { return b.id; }), ['o']);
});

test('blocked bots: day-trade bots and crypto-day-median are never offered', function () {
  const run = { market: 'crypto', timeframe: '15m', strategy: 'trend' };
  const offered = S.eligibleBots(BOTS, run).map(function (b) { return b.id; });
  assert.ok(offered.indexOf('crypto-btc-day') < 0, 'crypto-btc-day must not be offered');
  assert.ok(offered.indexOf('crypto-day-median') < 0, 'crypto-day-median must not be offered');
  // Even if a test bot lied and called itself trend, the protected profile is still blocked.
  const fake = [
    { id: 'crypto-day-median', name: 'Fixed', market: 'crypto', timeframe: '15m', strategy: 'trend', profile: 'crypto-daytrade-median', enabled: true },
    { id: 'x', name: 'Day', market: 'crypto', timeframe: '15m', strategy: 'daytrade', profile: 'crypto-daytrade', enabled: true },
    { id: 'y', name: 'Day profile', market: 'crypto', timeframe: '15m', strategy: 'trend', profile: 'crypto-daytrade-median', enabled: true }
  ];
  assert.deepStrictEqual(S.eligibleBots(fake, run), []);
});

test('blocked planSend: protected bot, day-trade bot, wrong run and wrong rule type', function () {
  const cand = trendCandidate({ entry_ma: 50 });
  const protectedBot = Object.assign({}, byId('crypto-day-median'), { strategy: 'trend' });
  const p1 = S.planSend(protectedBot, cand, { isOrb: false, run: { market: 'crypto', timeframe: '15m', strategy: 'trend' } });
  assert.strictEqual(p1.ok, false);
  assert.strictEqual(p1.action, 'blocked');
  const p2 = S.planSend(byId('crypto-btc-day'), cand, { isOrb: false });
  assert.strictEqual(p2.ok, false);
  assert.strictEqual(p2.action, 'blocked');
  const p3 = S.planSend(xrp4h(), cand, { isOrb: false, run: { market: 'stock', timeframe: '1d', strategy: 'trend' } });
  assert.strictEqual(p3.ok, false);
  assert.strictEqual(p3.action, 'blocked');
  const p4 = S.planSend(xrp4h(), cand, { isOrb: false, run: { market: 'crypto', timeframe: '15m', strategy: 'trend' } });
  assert.strictEqual(p4.ok, false);
  const p5 = S.planSend(xrp4h(), cand, { isOrb: true });
  assert.strictEqual(p5.ok, false);
  const p6 = S.planSend(byId('forex-orb'), orbCandidate(), { isOrb: false });
  assert.strictEqual(p6.ok, false);
});

test('planSend trend: rule overrides, backtest-to-bot record and search summary kept', function () {
  const bot = xrp4h();
  const cand = trendCandidate({ entry_ma: 50, exit_ma: 80, breakout: 40, slope_lb: 7, atr_period: 10, stop_mode: 'atr', stop_value: 1.5 });
  const searchSummary = 'No searched setting passed every unseen test. (144 settings tried, 4 unseen periods).';
  const plan = S.planSend(bot, cand, {
    isOrb: false, run: { market: 'crypto', timeframe: '4h', strategy: 'trend' },
    searchSummary: searchSummary, nowIso: '2027-01-01T00:00:00Z'
  });
  assert.strictEqual(plan.ok, true);
  assert.deepStrictEqual(plan.overrides, {
    ma_period: 50, exit_ma: 80, breakout: 40, slope_lb: 7, atr_period: 10, stop_mode: 'atr', stop_value: 1.5
  });
  assert.strictEqual(plan.record.source, 'backtest-to-bot');
  assert.strictEqual(plan.record.action, 'assigned');
  assert.strictEqual(plan.record.at, '2027-01-01T00:00:00Z');
  assert.strictEqual(plan.record.verdict, 'backtest-search');
  assert.ok(plan.record.summary.indexOf('Sent from backtest:') === 0, plan.record.summary);
  assert.ok(plan.record.summary.indexOf(searchSummary) >= 0, plan.record.summary);
  assert.ok(plan.record.summary.indexOf('Fast average 50 bars') >= 0, plan.record.summary);
  assert.deepStrictEqual(plan.record.assigned, plan.overrides);
  assert.strictEqual(plan.record.assigned.risk_pct, undefined);
  assert.strictEqual(plan.record.assigned.fee, undefined);
  assert.strictEqual(plan.record.assigned.slippage, undefined);
  assert.ok(plan.changedText.indexOf('Fast average (bars): 100 -> 50') >= 0, plan.changedText);
  assert.ok(S.assignmentLines(plan).indexOf('ma_period: 50') >= 0);
  assert.strictEqual(bot.auto_tune && bot.auto_tune.assigned && bot.auto_tune.assigned.ma_period, undefined);
});

test('planSend ORB: maps ORB fields and records the send', function () {
  const bot = byId('forex-orb');
  const cand = orbCandidate({ band_candle_minutes: 60, stop_mode: 'atr', stop_atr: 2, atr_period: 10, max_band_atr: 4 });
  const plan = S.planSend(bot, cand, {
    isOrb: true, run: { market: 'forex', timeframe: '15m', strategy: 'orb' },
    searchSummary: 'ORB set (48 settings tried, 4 unseen periods).'
  });
  assert.strictEqual(plan.ok, true);
  assert.deepStrictEqual(plan.overrides, { stop_mode: 'atr', stop_atr: 2, atr_period: 10, max_band_atr: 4 });
  assert.strictEqual(plan.record.source, 'backtest-to-bot');
  assert.ok(plan.record.summary.indexOf('ORB set') >= 0, plan.record.summary);
  assert.strictEqual(plan.record.assigned.risk_pct, undefined);
  assert.strictEqual(plan.record.assigned.fee, undefined);
  assert.strictEqual(plan.record.assigned.slippage, undefined);
});

test('keep existing auto-tune overrides and apply only to the chosen bot', function () {
  const bot = Object.assign({}, xrp4h(), { auto_tune: { assigned: { exit_ma: 80, slope_lb: 7 } } });
  const cand = trendCandidate({ entry_ma: 50, exit_ma: 80, slope_lb: 7 });
  const plan = S.planSend(bot, cand, { isOrb: false, run: { market: 'crypto', timeframe: '4h', strategy: 'trend' } });
  assert.strictEqual(plan.ok, true);
  assert.deepStrictEqual(plan.overrides, { ma_period: 50 });
  assert.deepStrictEqual(plan.assigned, { exit_ma: 80, slope_lb: 7, ma_period: 50 });
  assert.deepStrictEqual(plan.record.assigned, { exit_ma: 80, slope_lb: 7, ma_period: 50 });

  const doc = { bots: [{ id: 'crypto-xrp', name: 'XRP', auto_tune: { assigned: { exit_ma: 80, slope_lb: 7 } } }, { id: 'other', name: 'Other' }] };
  const applied = S.applyPlanToDoc(doc, 'crypto-xrp', plan);
  assert.strictEqual(applied.ok, true);
  assert.strictEqual(applied.bot.auto_tune.source, 'backtest-to-bot');
  assert.deepStrictEqual(applied.bot.auto_tune.assigned, { exit_ma: 80, slope_lb: 7, ma_period: 50 });
  assert.strictEqual(applied.doc.bots[1], doc.bots[1]);
  assert.strictEqual(doc.bots[0].auto_tune.source, undefined); // original document not mutated
  assert.strictEqual(applied.doc.bots[0].auto_tune, applied.bot.auto_tune);
});

test('fee baseline matches the exchange the bot prices come from', function () {
  assert.strictEqual(S.botFee(xrp4h(), false), 0.008);   // Kraken Pro 0.80% taker
  assert.strictEqual(S.botFee(byId('crypto-day-median'), false), 0.001); // Binance spot 0.10% taker
  assert.strictEqual(S.botFee(byId('stock-nvda'), false), 0.001);
  assert.strictEqual(S.botFee(byId('forex-orb'), true), 0);
});

test('applyPlanToDoc refuses protected and day-trade bots', function () {
  const plan = { ok: true, record: { source: 'backtest-to-bot', assigned: { ma_period: 50 } } };
  const doc = { bots: [{ id: 'crypto-day-median', profile: 'crypto-daytrade-median' }, { id: 'crypto-btc-day', profile: 'crypto-daytrade' }] };
  assert.strictEqual(S.applyPlanToDoc(doc, 'crypto-day-median', plan).ok, false);
  assert.strictEqual(S.applyPlanToDoc(doc, 'crypto-btc-day', plan).ok, false);
  assert.strictEqual(S.applyPlanToDoc(doc, 'missing', plan).ok, false);
});

test('no loosening: higher risk and cheaper fee or slippage are kept at bot values and reported', function () {
  const bot = Object.assign({}, xrp4h(), { risk_mode: 'pct', risk_value: 0.005 });
  const cand = trendCandidate({ entry_ma: 50, risk_pct: 0.01, fee: 0.0005, slippage: 0.00001 });
  const plan = S.planSend(bot, cand, { isOrb: false, searchSummary: 'Search summary kept.' });
  assert.strictEqual(plan.ok, true);
  assert.deepStrictEqual(plan.overrides, { ma_period: 50 });
  assert.strictEqual(plan.baseline.risk_pct, 0.005);
  assert.strictEqual(plan.baseline.fee, 0.008); // crypto-xrp prices come from Kraken: 0.80% taker
  assert.strictEqual(plan.baseline.slippage, 0.000155);
  assert.ok(plan.costNotes.some(function (n) { return n.indexOf('risk per trade') >= 0 && n.indexOf('0.5%') >= 0 && n.indexOf('1%') >= 0; }), plan.costNotes.join(' '));
  assert.ok(plan.costNotes.some(function (n) { return n.indexOf('fee per fill') >= 0 && n.indexOf('0.05%') >= 0; }), plan.costNotes.join(' '));
  assert.ok(plan.costNotes.some(function (n) { return n.indexOf('slippage per fill') >= 0 && n.indexOf('0.001%') >= 0; }), plan.costNotes.join(' '));
  // Cost and risk fields are never written, so the bot always keeps its own values.
  Object.keys(plan.assigned).forEach(function (k) {
    assert.ok(['risk_pct', 'risk_mode', 'risk_value', 'fee', 'slippage', 'maker_entry', 'slippage_mode'].indexOf(k) < 0, k);
  });
  assert.strictEqual(plan.record.assigned.ma_period, 50);
  assert.strictEqual(plan.record.assigned.risk_pct, undefined);
  assert.strictEqual(plan.record.assigned.fee, undefined);
  assert.strictEqual(plan.record.assigned.slippage, undefined);
  assert.ok(plan.record.summary.indexOf('Search summary kept.') >= 0, plan.record.summary);
  assert.strictEqual(bot.risk_value, 0.005);
  assert.strictEqual(bot.auto_tune, undefined);
});

test('no loosening: ORB cheaper slippage is kept and reported; safer costs make no note', function () {
  const bot = byId('forex-orb');
  const looser = S.planSend(bot, orbCandidate({ stop_mode: 'atr', stop_atr: 2, slippage: 0.0001 }), { isOrb: true });
  assert.strictEqual(looser.ok, true);
  assert.ok(looser.costNotes.some(function (n) { return n.indexOf('slippage per fill') >= 0 && n.indexOf('0.05%') >= 0 && n.indexOf('0.01%') >= 0; }), looser.costNotes.join(' '));
  assert.strictEqual(looser.baseline.slippage, 0.0005);
  assert.strictEqual(looser.record.assigned.slippage, undefined);

  const safer = S.planSend(bot, orbCandidate({ stop_mode: 'atr', stop_atr: 2, risk_pct: 0.005, slippage: 0.0008 }), { isOrb: true });
  assert.strictEqual(safer.ok, true);
  assert.deepStrictEqual(safer.costNotes, []);
  assert.strictEqual(safer.record.assigned.slippage, undefined);
  assert.strictEqual(safer.record.assigned.risk_pct, undefined);
});

test('same settings: no write, and loosening-only changes still report kept costs', function () {
  const bot = xrp4h();
  const same = S.planSend(bot, trendCandidate({ stop_mode: 'atr', stop_value: 3 }), { isOrb: false });
  assert.strictEqual(same.ok, false);
  assert.strictEqual(same.action, 'same');
  assert.ok(same.reason.indexOf('already match') >= 0, same.reason);
  assert.strictEqual(S.applyPlanToDoc({ bots: [{ id: 'crypto-xrp' }] }, 'crypto-xrp', same).ok, false);

  const looserOnly = S.planSend(bot, trendCandidate({ stop_mode: 'atr', stop_value: 3, risk_pct: 0.01, fee: 0.0002, slippage: 0.00001 }), { isOrb: false });
  assert.strictEqual(looserOnly.ok, false);
  assert.strictEqual(looserOnly.action, 'same');
  assert.strictEqual(looserOnly.costNotes.length, 2);
});

test('token key and missing-token wording are plain', function () {
  assert.strictEqual(S.TOKEN_KEY, 'paperbot_github_token');
  assert.ok(S.MISSING_TOKEN_MESSAGE.indexOf('Save the GitHub token on the dashboard first.') === 0, S.MISSING_TOKEN_MESSAGE);
});

console.log('# send-to-bot tests finished, failures: ' + (process.exitCode ? 'yes' : 'none'));
