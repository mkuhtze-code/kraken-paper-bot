/* Position / loss calculator for the paper-bot platform. READ ONLY, PAPER ONLY.
 *
 * One cost core for the page and the backtester: calcTrade below is the same
 * code as research/core.js and a line-by-line copy of ledger.calc_trade.
 * The wrapper calculate() applies entry slippage, picks the venue fee and
 * measured slippage for the asset, then calls calcTrade with the same inputs
 * the live bots use. Checked against Python by tests/test_position_calculator.py.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) { module.exports = factory(); }
  else { root.PositionCalculator = factory(); }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var TAKER_FEE = 0.0010;
  var MAKER_FEE = 0.0010;
  var SLIPPAGE = 0.000155;
  var FUNDING_RATE_ANNUAL = 0.08;
  var LIQ_GAP = 1.6;
  var LIQ_STOP_FRACTION = 0.6;
  var QTY_DECIMALS = 8;
  var MAX_RISK_PCT = 0.10;
  var LEVERAGE_CAP = 5.0;
  var DEFAULT_LEVERAGE = 2.0;
  var MAX_TOTAL_DRAWDOWN_PCT = 25.0;
  var SLIPPAGE_SOURCE = 'Measured $10k p90 slippage 0.30-1.55 bps per fill (docs/EXECUTION_EDGE.md); 1.55 bps used where no line exists';

  // Same venue fees as fees.py / config.py for the cached series and the
  // measured slippage in config.SLIPPAGE_BY_SYMBOL_BPS.
  var MARKETS = {
    BTC: { name: 'BTC/USD', series: 'btc-4h', minQty: 0.0001, minNotional: 5.0,
           feeLabel: 'Coinbase Exchange ($0K-$10K tier)', makerFee: 0.0040, takerFee: 0.0060,
           feeSource: 'Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker (help.coinbase.com Exchange fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)',
           slippageBps: 0.30 },
    ETH: { name: 'ETH/USD', series: 'eth-4h', minQty: 0.001, minNotional: 5.0,
           feeLabel: 'Coinbase Exchange ($0K-$10K tier)', makerFee: 0.0040, takerFee: 0.0060,
           feeSource: 'Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker (help.coinbase.com Exchange fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)',
           slippageBps: 0.75 },
    XRP: { name: 'XRP/USD', series: 'xrp-15m', minQty: 1.0, minNotional: 5.0,
           feeLabel: 'Coinbase Exchange ($0K-$10K tier)', makerFee: 0.0040, takerFee: 0.0060,
           feeSource: 'Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker (help.coinbase.com Exchange fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)',
           slippageBps: 1.55 },
    SOL: { name: 'SOL/USD', series: 'sol-15m', minQty: 0.001, minNotional: 5.0,
           feeLabel: 'Binance spot Regular User', makerFee: 0.0010, takerFee: 0.0010,
           feeSource: 'Binance spot Regular User 0.10% maker / 0.10% taker (binance.com/en/fee/schedule, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)',
           slippageBps: 1.32 }
  };
  var MARKET_ORDER = ['BTC', 'ETH', 'XRP', 'SOL'];

  function floorQty(qty) {
    var f = Math.pow(10, QTY_DECIMALS);
    return Math.floor(qty * f) / f;
  }

  function liquidationPrice(side, entryPrice, leverage, mmr) {
    var lev = Number(leverage || 1.0);
    var m = Math.max(0.0, Number(mmr || 0.0));
    if (!entryPrice || entryPrice <= 0) { return null; }
    if (lev <= 1.0 && m <= 0.0) { return null; }
    var px = side === 'short' ? entryPrice * (1.0 + 1.0 / lev - m) : entryPrice * (1.0 - 1.0 / lev + m);
    return px > 0 ? px : null;
  }

  var BRACKET_DOC = null;
  function bracketRoot() {
    if (typeof globalThis !== 'undefined') { return globalThis; }
    if (typeof self !== 'undefined') { return self; }
    if (typeof window !== 'undefined') { return window; }
    return {};
  }
  function bracketData() {
    if (BRACKET_DOC) { return BRACKET_DOC; }
    var raw = null;
    if (typeof module === 'object' && module.exports && typeof require === 'function') {
      try { raw = require('../data/binance_brackets.json'); } catch (e) { raw = null; }
    }
    if (!raw) {
      var rt = bracketRoot();
      if (rt.BINANCE_BRACKETS) { raw = rt.BINANCE_BRACKETS; }
    }
    var out = {};
    if (raw && raw.brackets) {
      if (Array.isArray(raw.brackets)) {
        for (var i = 0; i < raw.brackets.length; i++) {
          var b = raw.brackets[i];
          if (b && b.symbol) { out[String(b.symbol).toUpperCase()] = b.riskBrackets || []; }
        }
      } else {
        var keys = Object.keys(raw.brackets);
        for (var k = 0; k < keys.length; k++) { out[String(keys[k]).toUpperCase()] = raw.brackets[keys[k]] || []; }
      }
    }
    BRACKET_DOC = out;
    return out;
  }
  function bracketSymbol(pair) {
    var raw = String(pair || '').trim().toUpperCase().replace(/_/g, '/').replace(/-/g, '/');
    if (!raw) { return null; }
    if (raw.indexOf('/') >= 0) {
      var base = raw.split('/')[0];
      return base ? base + 'USDT' : null;
    }
    if (raw.slice(-4) === 'USDT') { return raw; }
    if (raw.slice(-3) === 'USD') { return raw.slice(0, -3) + 'USDT'; }
    return raw + 'USDT';
  }
  function hasBrackets(pair) {
    var sym = bracketSymbol(pair);
    return !!(sym && bracketData()[sym]);
  }
  function normaliseBracket(b) {
    return {
      bracketSeq: b.bracketSeq,
      notional_floor: Number(b.bracketNotionalFloor || 0),
      notional_cap: Number(b.bracketNotionalCap || 0),
      bracketNotionalFloor: b.bracketNotionalFloor,
      bracketNotionalCap: b.bracketNotionalCap,
      bracketMaintenanceMarginRate: Number(b.bracketMaintenanceMarginRate || 0),
      cumFastMaintenanceAmount: Number(b.cumFastMaintenanceAmount || 0),
      minOpenPosLeverage: b.minOpenPosLeverage,
      maxOpenPosLeverage: Number(b.maxOpenPosLeverage || 1.0),
      maintenance_margin_rate: Number(b.bracketMaintenanceMarginRate || 0),
      max_leverage: Number(b.maxOpenPosLeverage || 1.0)
    };
  }
  function bracketForNotional(pair, notional) {
    var sym = bracketSymbol(pair);
    if (!sym) { return null; }
    var rows = bracketData()[sym];
    if (!rows || !rows.length) { return null; }
    var n = Number(notional || 0.0);
    if (n <= 0) { return normaliseBracket(rows[0]); }
    for (var i = 0; i < rows.length; i++) {
      var b = rows[i];
      var floor = Number(b.bracketNotionalFloor || 0);
      var cap = b.bracketNotionalCap === null || b.bracketNotionalCap === undefined ? Infinity : Number(b.bracketNotionalCap);
      if (floor <= n && n <= cap) { return normaliseBracket(b); }
    }
    var last = rows[rows.length - 1];
    if (n > Number(last.bracketNotionalCap || 0)) { return normaliseBracket(last); }
    return normaliseBracket(rows[0]);
  }

  /* ledger.risk_amount_for: dollar amount or percent of equity. */
  function riskAmountFor(equity, riskMode, riskValue) {
    equity = Math.max(0.0, Number(equity || 0.0));
    var mode = String(riskMode || 'pct').toLowerCase();
    var value = Number(riskValue);
    if (mode === 'usd') { return Math.min(value, equity); }
    return equity * value;
  }

  /* ledger.calc_trade port. Same steps, same order, same rounding. */
  function calcTrade(opts) {
    opts = opts || {};
    var exitFeeRate = opts.exitFeeRate === undefined || opts.exitFeeRate === null ? TAKER_FEE : opts.exitFeeRate;
    var fundingRate = opts.fundingRate === undefined ? FUNDING_RATE_ANNUAL : opts.fundingRate;
    var side = opts.side || 'long';
    var pair = opts.pair === undefined ? null : opts.pair;
    var out = {
      skip: true, skip_code: '', reason: '', side: side, entry: opts.entry, stop: opts.stop, pair: pair,
      stop_distance: 0.0, stop_distance_pct: 0.0, risk_mode: opts.riskMode, risk_setting: opts.riskValue,
      risk_amount: 0.0, risk_planned: 0.0, qty: 0.0, notional: 0.0, margin: 0.0, borrowed: 0.0,
      leverage_set: Number(opts.leverage || 1.0), leverage_max: Number(opts.leverageMax || 0.0),
      effective_leverage_cap: Number(opts.leverage || 1.0),
      leverage_used: 1.0, leverage_capped: false, liq_capped: false,
      bracket: null, bracket_max_leverage: null, bracket_capped: false,
      maintenance_margin_rate: 0.0, maintenance_margin_usd: 0.0,
      liquidation_price: null, liq_distance: 0.0, liq_distance_pct: 0.0, liq_gap: null,
      entry_fee: 0.0, exit_fee_est: 0.0, round_trip_fee: 0.0, funding_est_per_day: 0.0,
      funding_rate_annual: fundingRate, risk_after: 0.0, equity: Number(opts.equity || 0.0),
      cash: Number(opts.cash || 0.0)
    };
    var entry = Number(opts.entry);
    var stop = Number(opts.stop);
    if (!isFinite(entry) || !isFinite(stop)) { out.skip_code = 'invalid_stop'; out.reason = 'No valid entry or stop price.'; return out; }
    if (entry <= 0 || stop <= 0 || stop === entry) { out.skip_code = 'invalid_stop'; out.reason = 'No valid entry or stop price.'; return out; }
    if (side === 'long' && stop > entry) { out.skip_code = 'invalid_stop'; out.reason = 'Stop price is above the entry of a long.'; return out; }
    if (side === 'short' && stop < entry) { out.skip_code = 'invalid_stop'; out.reason = 'Stop price is below the entry of a short.'; return out; }
    var sign = side === 'long' ? 1.0 : -1.0;
    var stopDist = Math.abs(entry - stop);
    var exitSlippage = Number(opts.exitSlippage || 0.0);
    var feeRate = Number(opts.feeRate);
    var stopFill = stop * (1.0 - exitSlippage * sign);
    var lossPerUnit = Math.abs(entry - stopFill) + entry * feeRate + stopFill * exitFeeRate;
    out.stop_distance = stopDist;
    out.stop_distance_pct = stopDist / entry * 100.0;
    var planned = riskAmountFor(opts.equity, opts.riskMode, opts.riskValue);
    out.risk_planned = planned;
    if (lossPerUnit <= 0 || planned <= 0) {
      out.skip_code = 'risk_zero';
      out.reason = 'The risk amount is zero, so no trade is possible.';
      return out;
    }
    var levSet = Math.max(1.0, Number(opts.leverage || 1.0));
    var levMax = Math.max(1.0, opts.leverageMax ? Number(opts.leverageMax) : levSet);
    var levCap = Math.max(1.0, Math.min(levSet, levMax));
    var levCapped = levCap < levSet - 1e-9;
    var cash = Number(opts.cash || 0.0);
    var qtyRisk = planned / lossPerUnit;
    var notionalRisk = qtyRisk * entry;
    var useBracket = !!(pair && hasBrackets(pair));
    function maxNotionalFor(lev) { return Math.min(cash / (1.0 / lev + feeRate), cash * levMax); }
    function provisionalNotional(lev) { return Math.min(notionalRisk, maxNotionalFor(lev)); }

    var liqCapped = false, bracketCapped = false, levUsed = levCap;
    var bracket = null, mmr = 0.0, bracketMax = null, effectiveCap = levCap;
    if (useBracket) {
      for (var bi = 0; bi < 12; bi++) {
        var b0 = bracketForNotional(pair, provisionalNotional(levUsed));
        if (!b0) { break; }
        var bmax0 = Math.max(1.0, Number(b0.max_leverage));
        var eff0 = Math.min(levCap, bmax0);
        if (eff0 < effectiveCap) { effectiveCap = eff0; }
        if (eff0 < levUsed - 1e-9) { bracketCapped = true; levUsed = Math.max(1.0, eff0); continue; }
        break;
      }
      var b1 = bracketForNotional(pair, provisionalNotional(levUsed));
      if (b1) {
        mmr = Number(b1.maintenance_margin_rate);
        bracket = b1;
        bracketMax = Math.max(1.0, Number(b1.max_leverage));
        effectiveCap = Math.max(1.0, Math.min(effectiveCap, bracketMax));
      }
      if (levUsed > 1.0) {
        var denom = LIQ_GAP * stopDist / entry + mmr;
        var levAllowed = denom > 0 ? 1.0 / denom : levUsed;
        if (levAllowed < levUsed - 1e-9) {
          liqCapped = true;
          levUsed = Math.max(1.0, Math.floor(levAllowed * 100.0) / 100.0);
        }
      }
      for (var bj = 0; bj < 12; bj++) {
        var b2 = bracketForNotional(pair, provisionalNotional(levUsed));
        if (!b2) { break; }
        var bmax2 = Math.max(1.0, Number(b2.max_leverage));
        if (levUsed > bmax2 + 1e-9) { bracketCapped = true; levUsed = Math.max(1.0, bmax2); continue; }
        bracket = b2; bracketMax = bmax2; mmr = Number(b2.maintenance_margin_rate);
        effectiveCap = Math.max(1.0, Math.min(effectiveCap, bmax2));
        break;
      }
    } else if (levUsed > 1.0) {
      var allowed = Math.min(entry / (LIQ_GAP * stopDist), LIQ_STOP_FRACTION * entry / stopDist);
      if (allowed < levUsed - 1e-9) {
        liqCapped = true;
        levUsed = Math.max(1.0, Math.floor(allowed * 100.0) / 100.0);
      }
    }
    out.leverage_set = levSet;
    out.leverage_max = levMax;
    out.effective_leverage_cap = effectiveCap;
    out.leverage_used = levUsed;
    out.leverage_capped = levCapped;
    out.liq_capped = liqCapped;
    out.bracket_capped = bracketCapped;
    out.bracket = bracket;
    out.bracket_max_leverage = bracketMax;
    out.maintenance_margin_rate = mmr;

    if (cash <= 0) {
      out.skip_code = 'margin_short';
      out.reason = 'Not enough cash (margin short): the smallest whole unit needs more margin than the $' +
        cash.toFixed(2) + ' available at ' + levUsed + 'x.';
      return out;
    }
    var qty = 0.0, notional = 0.0;
    for (var si = 0; si < 12; si++) {
      var maxNotional = maxNotionalFor(levUsed);
      notional = Math.min(notionalRisk, maxNotional);
      qty = floorQty(notional / entry);
      if (qty <= 0 || notional <= 0) {
        if (notionalRisk < entry * 1e-8) {
          out.skip_code = 'min_unit';
          out.reason = 'Risk amount is smaller than one unit at the stop.';
          return out;
        }
        out.skip_code = 'margin_short';
        out.reason = 'Not enough cash (margin short): the smallest whole unit needs more margin than the $' +
          cash.toFixed(2) + ' available at ' + levUsed + 'x.';
        return out;
      }
      notional = qty * entry;
      if (!useBracket) { break; }
      var b3 = bracketForNotional(pair, notional);
      if (!b3) { break; }
      var bmax3 = Math.max(1.0, Number(b3.max_leverage));
      if (levUsed > bmax3 + 1e-9) { bracketCapped = true; levUsed = Math.max(1.0, bmax3); continue; }
      bracket = b3; bracketMax = bmax3; mmr = Number(b3.maintenance_margin_rate);
      effectiveCap = Math.max(1.0, Math.min(effectiveCap, bmax3));
      break;
    }
    out.leverage_used = levUsed;
    out.effective_leverage_cap = effectiveCap;
    out.bracket_capped = bracketCapped;
    out.bracket = bracket;
    out.bracket_max_leverage = bracketMax;
    out.maintenance_margin_rate = mmr;
    var margin = notional / levUsed;
    var borrowed = notional - margin;
    var entryFee = notional * feeRate;
    var exitFeeEst = qty * stop * exitFeeRate;
    var roundTripFee = entryFee + exitFeeEst;
    var liq = liquidationPrice(side, entry, levUsed, useBracket ? mmr : 0.0);
    var liqDist = liq ? Math.abs(entry - liq) : 0.0;
    var riskAfter = qty * lossPerUnit;
    if (riskAfter > planned * 1.000001 && notionalRisk <= maxNotionalFor(levUsed)) {
      out.skip_code = 'min_unit';
      out.reason = 'Risk amount is smaller than one unit at the stop.';
      return out;
    }
    if (useBracket && liq && stopDist > 0 && liqDist < stopDist - 1e-12) {
      out.skip_code = 'stop_too_close_to_liquidation';
      out.reason = 'The stop is too close to the liquidation price (stop ' + (stopDist / entry * 100).toFixed(2) +
        '% away, liquidation ' + (liqDist / entry * 100).toFixed(2) + '% away at ' + levUsed + 'x). ' +
        'No trade: the liquidation price would be hit before the stop.';
      out.liquidation_price = liq;
      out.liq_distance = liqDist;
      out.liq_distance_pct = liq ? liqDist / entry * 100.0 : 0.0;
      out.liq_gap = liq && stopDist > 0 ? liqDist / stopDist : null;
      out.notional = notional;
      out.margin = margin;
      return out;
    }
    out.skip = false;
    out.skip_code = '';
    out.qty = qty;
    out.notional = notional;
    out.margin = margin;
    out.borrowed = borrowed;
    out.liquidation_price = liq;
    out.liq_distance = liqDist;
    out.liq_distance_pct = liq ? liqDist / entry * 100.0 : 0.0;
    out.liq_gap = liq && stopDist > 0 ? liqDist / stopDist : null;
    out.entry_fee = entryFee;
    out.exit_fee_est = exitFeeEst;
    out.round_trip_fee = roundTripFee;
    out.funding_est_per_day = borrowed * fundingRate / 365.0;
    out.maintenance_margin_usd = useBracket ? notional * mmr : 0.0;
    out.risk_amount = planned;
    out.risk_after = riskAfter;
    out.capped_by_leverage = notional < notionalRisk - 1e-9;
    out.reason = out.capped_by_leverage ? 'Size cut to fit ' + levUsed + 'x leverage and the cash available.' : '';
    if (bracketCapped) {
      var capNote = 'Bracket cap applied: leverage cut to ' + levUsed + 'x to fit this notional bracket.';
      out.reason = (out.reason ? out.reason + ' ' : '') + capNote;
    }
    return out;
  }

  function marketKey(market) {
    var raw = String(market || 'BTC').trim().toUpperCase();
    if (raw.indexOf('/') >= 0) { raw = raw.split('/')[0]; }
    if (!Object.prototype.hasOwnProperty.call(MARKETS, raw)) {
      throw new Error('market must be BTC, ETH, XRP or SOL');
    }
    return raw;
  }

  function marketDetails(market) {
    var key = marketKey(market);
    var info = MARKETS[key];
    return {
      key: key, name: info.name, series: info.series, min_qty: info.minQty, min_notional: info.minNotional,
      fee_model_label: info.feeLabel, fee_source: info.feeSource,
      maker_fee: info.makerFee, taker_fee: info.takerFee,
      slippage_bps: info.slippageBps, slippage: info.slippageBps / 10000.0,
      slippage_source: SLIPPAGE_SOURCE
    };
  }

  function number(value) {
    if (value === null || value === undefined || typeof value === 'boolean') { return null; }
    if (typeof value === 'string' && value.trim() === '') { return null; }
    var v = Number(value);
    if (!isFinite(v)) { return null; }
    return v;
  }

  function emptyResult() {
    return {
      ok: false, skip: true, reason: '',
      market: 'BTC', symbol: 'BTC/USD', series: 'btc-4h', side: 'long',
      fee_model: 0.0, fee_label: '', fee_source: '', fee_rate: 0.0, fee_pct: 0.0,
      taker_fee: 0.0, maker_fee: 0.0, slippage_bps: 0.0, slippage: 0.0, slippage_source: SLIPPAGE_SOURCE,
      balance: 0.0, risk_pct: 0.0, risk_pct_used: 0.0,
      risk_limit_pct: MAX_RISK_PCT * 100.0, drawdown_limit_pct: MAX_TOTAL_DRAWDOWN_PCT,
      risk_amount: 0.0, risk_planned: 0.0, risk_after: 0.0, stop_loss_usd: 0.0,
      entry: 0.0, entry_fill: 0.0, stop: null, stop_fill: null, stop_atr: null, atr: null,
      take_profit: null, take_profit_fill: null,
      take_profit_usd: 0.0, take_profit_pct: 0.0, take_profit_gross_usd: 0.0,
      take_profit_move_pct: 0.0, take_profit_net_pct_of_margin: 0.0,
      take_profit_exit_fee: 0.0, take_profit_cost: 0.0,
      qty: 0.0, notional: 0.0, position_value: 0.0, margin: 0.0, borrowed: 0.0,
      leverage_set: DEFAULT_LEVERAGE, leverage_max: LEVERAGE_CAP, leverage_used: 1.0,
      leverage_capped: false, liq_capped: false, bracket_capped: false,
      effective_leverage_cap: DEFAULT_LEVERAGE, bracket: null, bracket_max_leverage: null,
      maintenance_margin_rate: 0.0, maintenance_margin_usd: 0.0, skip_code: '',
      liquidation_price: null, liq_distance: 0.0, liq_distance_pct: 0.0, liq_gap: null,
      entry_fee: 0.0, exit_fee: 0.0, exit_fee_est: 0.0, fees_total: 0.0,
      entry_slippage_usd: 0.0, exit_slippage_usd: 0.0, slippage_usd: 0.0, total_cost: 0.0,
      stop_distance: 0.0, stop_distance_pct: 0.0,
      under_min_order: false, min_qty: 0.0, min_notional: 0.0,
      cap_bound: '', cap_reason: '', caps: [], warnings: [], exit_plan: null, exit_plan_text: '', exit_plan_lines: [], exit_level: null
    };
  }

  function calculate(opts) {
    opts = opts || {};
    var balance = opts.balance === undefined ? opts.equity : opts.balance;
    var riskPct = opts.riskPct === undefined ? opts.risk_percent : opts.riskPct;
    var stop = opts.stop === undefined ? opts.stop_loss : opts.stop;
    var takeProfit = opts.takeProfit === undefined ? opts.take_profit_price : opts.takeProfit;
    if (takeProfit === undefined) { takeProfit = opts.take_profit; }
    var leverage = opts.leverage === undefined || opts.leverage === null || opts.leverage === '' ? DEFAULT_LEVERAGE : opts.leverage;
    var side = opts.side || 'long';
    var out = emptyResult();
    var warnings = out.warnings;
    var info;
    try { info = marketDetails(opts.market || 'BTC'); }
    catch (e) { warnings.push(e.message); return out; }
    out.market = info.key;
    out.symbol = info.name;
    out.series = info.series;
    out.fee_model = info.taker_fee;
    out.fee_label = info.fee_model_label;
    out.fee_source = info.fee_source;
    out.fee_rate = info.taker_fee;
    out.fee_pct = info.taker_fee * 100.0;
    out.taker_fee = info.taker_fee;
    out.maker_fee = info.maker_fee;
    out.slippage_bps = info.slippage_bps;
    out.slippage = info.slippage;
    out.min_qty = info.min_qty;
    out.min_notional = info.min_notional;

    var bal = number(balance);
    var rp = number(riskPct);
    var px = number(opts.entry);
    var levIn = number(leverage);
    if (levIn === null) { levIn = DEFAULT_LEVERAGE; }
    if (levIn < 1.0) {
      warnings.push('Leverage must be at least 1x. Size uses 1x.');
      levIn = 1.0;
    }
    if (side !== 'long' && side !== 'short') {
      warnings.push('Side must be long or short.');
      return out;
    }
    out.side = side;
    out.leverage_set = levIn;
    out.leverage_max = LEVERAGE_CAP;
    if (levIn > LEVERAGE_CAP + 1e-9) {
      warnings.push('Leverage is above the ' + LEVERAGE_CAP + 'x cap. Size uses ' + LEVERAGE_CAP + 'x.');
    }
    if (bal === null || bal <= 0) {
      warnings.push('Enter an account balance greater than zero.');
      return out;
    }
    if (px === null || px <= 0) {
      warnings.push('Enter an entry price greater than zero.');
      return out;
    }
    if (rp === null || rp < 0) {
      warnings.push('Enter a risk percent of zero or more.');
      return out;
    }
    out.balance = bal;
    out.risk_pct = rp;
    out.entry = px;

    var riskLimitCapped = false;
    var lossLimitCapped = false;
    var effRp = rp;
    if (rp > MAX_RISK_PCT * 100.0 + 1e-12) {
      riskLimitCapped = true;
      effRp = MAX_RISK_PCT * 100.0;
      warnings.push('Risk is above the ' + (MAX_RISK_PCT * 100) + '% account loss limit. Size uses ' + (MAX_RISK_PCT * 100) + '%.');
    }
    out.risk_pct_used = effRp;

    var slip = info.slippage;
    var entryFill = side === 'long' ? px * (1.0 + slip) : px * (1.0 - slip);
    out.entry_fill = entryFill;

    var stopValue = number(stop);
    var satr = number(opts.stopAtr === undefined ? opts.stop_atr : opts.stopAtr);
    var atrValue = number(opts.atr);
    out.stop_atr = satr;
    out.atr = atrValue;
    if (stopValue === null && satr !== null && atrValue !== null && satr > 0 && atrValue > 0) {
      stopValue = side === 'long' ? entryFill - satr * atrValue : entryFill + satr * atrValue;
    }
    if (stopValue === null || stopValue <= 0) {
      warnings.push('Enter a stop loss price or an ATR stop.');
      return out;
    }
    var wrongSide = (side === 'long' && stopValue >= px) || (side === 'short' && stopValue <= px);
    if (wrongSide) {
      warnings.push('Stop loss is on the wrong side of entry.');
      out.stop = stopValue;
      out.reason = side === 'long' ? 'Stop price is above the entry of a long.' : 'Stop price is below the entry of a short.';
      return out;
    }
    out.stop = stopValue;
    var stopFill = side === 'long' ? stopValue * (1.0 - slip) : stopValue * (1.0 + slip);
    out.stop_fill = stopFill;
    var stopDist = Math.abs(px - stopValue);
    out.stop_distance = stopDist;
    out.stop_distance_pct = stopDist / px * 100.0;

    var planned = bal * (effRp / 100.0);
    if (opts.lossLimitUsd !== undefined && opts.lossLimitUsd !== null && opts.lossLimitUsd !== '') {
      var limit = number(opts.lossLimitUsd);
      if (limit !== null && limit >= 0 && limit < planned - 1e-12) {
        planned = limit;
        lossLimitCapped = true;
      }
    }
    out.risk_amount = planned;
    out.risk_planned = planned;

    var calc;
    if (lossLimitCapped) {
      calc = calcTrade({
        equity: bal, cash: bal, entry: entryFill, stop: stopValue, feeRate: info.taker_fee, side: side,
        leverage: levIn, leverageMax: LEVERAGE_CAP, riskMode: 'usd', riskValue: planned,
        exitSlippage: slip, exitFeeRate: info.taker_fee, pair: info.name
      });
    } else {
      calc = calcTrade({
        equity: bal, cash: bal, entry: entryFill, stop: stopValue, feeRate: info.taker_fee, side: side,
        leverage: levIn, leverageMax: LEVERAGE_CAP, riskMode: 'pct', riskValue: effRp / 100.0,
        exitSlippage: slip, exitFeeRate: info.taker_fee, pair: info.name
      });
    }
    out.reason = calc.reason || '';
    out.qty = calc.qty;
    out.notional = calc.notional;
    out.position_value = calc.notional;
    out.margin = calc.margin;
    out.borrowed = calc.borrowed;
    out.leverage_used = calc.leverage_used;
    out.leverage_capped = !!calc.leverage_capped;
    out.liq_capped = !!calc.liq_capped;
    out.bracket_capped = !!calc.bracket_capped;
    out.effective_leverage_cap = calc.effective_leverage_cap;
    out.bracket = calc.bracket;
    out.bracket_max_leverage = calc.bracket_max_leverage;
    out.maintenance_margin_rate = calc.maintenance_margin_rate;
    out.maintenance_margin_usd = calc.maintenance_margin_usd;
    out.skip_code = calc.skip_code || '';
    out.liquidation_price = calc.liquidation_price;
    out.liq_distance = calc.liq_distance;
    out.liq_distance_pct = calc.liq_distance_pct;
    out.liq_gap = calc.liq_gap;
    out.risk_amount = calc.risk_amount;
    out.risk_planned = calc.risk_planned;
    out.risk_after = calc.risk_after;
    out.entry_fee = calc.entry_fee;
    out.exit_fee_est = calc.exit_fee_est;

    var qty = calc.qty;
    if (!calc.skip && qty > 0) {
      out.ok = true;
      out.skip = false;
      out.exit_fee = qty * stopFill * info.taker_fee;
      out.fees_total = out.entry_fee + out.exit_fee;
      out.entry_slippage_usd = qty * Math.abs(entryFill - px);
      out.exit_slippage_usd = qty * Math.abs(stopValue - stopFill);
      out.slippage_usd = out.entry_slippage_usd + out.exit_slippage_usd;
      out.total_cost = out.fees_total + out.slippage_usd;
      out.stop_loss_usd = qty * Math.abs(entryFill - stopFill) + out.entry_fee + out.exit_fee;
    }

    var underMin = false;
    if (planned > 0 && bal > 0) {
      if (qty <= 0 || qty < info.min_qty - 1e-12 || qty * entryFill < info.min_notional - 1e-12) {
        underMin = true;
        warnings.push('Position is under the venue minimum order size (' + info.min_qty + ' ' + info.key +
          ' and $' + info.min_notional.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ').');
      }
    }
    out.under_min_order = underMin;

    var tpRaw = number(takeProfit);
    if (tpRaw !== null && tpRaw > 0) {
      var tpWrong = (side === 'long' && tpRaw <= px) || (side === 'short' && tpRaw >= px);
      if (tpWrong) {
        warnings.push('Take profit is on the wrong side of entry.');
      } else {
        var tpFill = side === 'long' ? tpRaw * (1.0 - slip) : tpRaw * (1.0 + slip);
        out.take_profit = tpRaw;
        out.take_profit_fill = tpFill;
        out.take_profit_move_pct = side === 'long' ? (tpRaw - px) / px * 100.0 : (px - tpRaw) / px * 100.0;
        if (qty > 0 && !calc.skip) {
          var tpGross = qty * (side === 'long' ? (tpFill - entryFill) : (entryFill - tpFill));
          var tpExitFee = qty * tpFill * info.taker_fee;
          var tpNet = tpGross - out.entry_fee - tpExitFee;
          var tpExitSlip = qty * Math.abs(tpRaw - tpFill);
          out.take_profit_gross_usd = tpGross;
          out.take_profit_exit_fee = tpExitFee;
          out.take_profit_usd = tpNet;
          out.take_profit_pct = tpNet / bal * 100.0;
          out.take_profit_cost = out.fees_total - out.exit_fee + tpExitFee + out.entry_slippage_usd + tpExitSlip;
          out.take_profit_net_pct_of_margin = out.margin ? tpNet / out.margin * 100.0 : 0.0;
        }
      }
    }

    var caps = [];
    if (riskLimitCapped || lossLimitCapped) { caps.push('risk limit'); }
    if (!calc.skip && qty > 0) {
      var lossPerUnit = qty ? calc.risk_after / qty : 0.0;
      var qtyRisk = lossPerUnit > 0 ? floorQty(calc.risk_planned / lossPerUnit) : 0.0;
      var maxNotional = Math.min(bal / (1.0 / calc.leverage_used + info.taker_fee), bal * LEVERAGE_CAP);
      if (calc.liq_capped) { caps.push('liquidation gap'); }
      if (calc.bracket_capped) { caps.push('Binance bracket cap'); }
      if (qty < qtyRisk - 1e-12 && qtyRisk * entryFill > maxNotional + 1e-9) {
        if (levIn > LEVERAGE_CAP + 1e-9) { caps.push(LEVERAGE_CAP + 'x leverage cap'); }
        caps.push('available margin');
      }
      if (qty < qtyRisk - 1e-12 && !calc.liq_capped && qtyRisk * entryFill <= maxNotional + 1e-9) {
        caps.push('leverage cap');
      }
    }
    var seen = {}, uniq = [];
    for (var i = 0; i < caps.length; i++) {
      if (!seen[caps[i]]) { seen[caps[i]] = true; uniq.push(caps[i]); }
    }
    out.caps = uniq;
    out.cap_bound = uniq.join(', ');
    out.cap_reason = out.cap_bound ? 'Size limited by ' + out.cap_bound + '.' : '';
    // Plain-words exit plan: the watched exit average (if given), stop, and
    // break-even/trailing wording when that rule is on.
    var exitLevel = number(opts.exitLevel !== undefined ? opts.exitLevel : opts.exit_level);
    var exitMa = number(opts.exitMa !== undefined ? opts.exitMa : opts.exit_ma) || 10;
    var timeframe = opts.timeframe || '15m';
    var shortSide = side === 'short';
    var feeRoundTrip = Number(info.taker_fee || 0) * 2.0;
    var plainPrice = function (value) {
      var v = Number(value);
      if (!isFinite(v)) return 'n/a';
      if (Math.abs(v) >= 1000) return Math.round(v).toLocaleString('en-US');
      if (Math.abs(v) >= 1) return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      return v.toFixed(6);
    };
    var ruleLine = (exitLevel && exitLevel > 0)
      ? 'exits if a ' + timeframe + ' candle closes ' + (shortSide ? 'above' : 'below') + ' ' + plainPrice(exitLevel)
      : 'exits if a ' + timeframe + ' candle closes ' + (shortSide ? 'above' : 'below') + ' the ' + exitMa + '-bar average';
    var lines = [ruleLine];
    if (out.stop && out.stop > 0) lines.push('stop at ' + plainPrice(out.stop));
    var beOn = opts.breakEven !== undefined ? !!opts.breakEven : !!opts.break_even;
    var trailRaw = opts.trailAtr !== undefined ? opts.trailAtr : (opts.trail_atr !== undefined ? opts.trail_atr : opts.trailing_atr);
    var trailAtr = number(trailRaw);
    if (out.entry && out.entry > 0 && (beOn || (trailAtr && trailAtr > 0))) {
      var bePrice = shortSide ? out.entry * (1.0 - feeRoundTrip) : out.entry * (1.0 + feeRoundTrip);
      if (trailAtr && trailAtr > 0) {
        lines.push('trailing stop moves to ' + plainPrice(bePrice) + ' once the gain covers fees, then follows the best price by ' + trailAtr + ' ATR');
      } else {
        lines.push('stop moves to ' + plainPrice(bePrice) + ' once the gain covers fees');
      }
    }
    var tpR = number(opts.takeProfitR !== undefined ? opts.takeProfitR : opts.take_profit_r);
    if (tpR && tpR > 0 && out.entry && out.stop) {
      var rDist = Math.abs(out.entry - out.stop);
      var tp = shortSide ? out.entry - rDist * tpR : out.entry + rDist * tpR;
      lines.push('take profit at ' + tpR + 'R (' + plainPrice(tp) + ')');
    }
    out.exit_plan_lines = lines;
    out.exit_plan_text = lines.join('; ') + '.';
    out.exit_level = (exitLevel && exitLevel > 0) ? exitLevel : null;
    out.exit_plan = { side: side, timeframe: timeframe, exit_ma: exitMa, level: out.exit_level, stop: out.stop, entry: out.entry, lines: lines };
    out.warnings = warnings;
    return out;
  }

  return {
    TAKER_FEE: TAKER_FEE, MAKER_FEE: MAKER_FEE, SLIPPAGE: SLIPPAGE,
    FUNDING_RATE_ANNUAL: FUNDING_RATE_ANNUAL, LIQ_GAP: LIQ_GAP, LIQ_STOP_FRACTION: LIQ_STOP_FRACTION,
    QTY_DECIMALS: QTY_DECIMALS, MAX_RISK_PCT: MAX_RISK_PCT, LEVERAGE_CAP: LEVERAGE_CAP,
    DEFAULT_LEVERAGE: DEFAULT_LEVERAGE, MAX_TOTAL_DRAWDOWN_PCT: MAX_TOTAL_DRAWDOWN_PCT,
    MARKETS: MARKETS, MARKET_ORDER: MARKET_ORDER,
    floorQty: floorQty, liquidationPrice: liquidationPrice, riskAmountFor: riskAmountFor,
    bracketForNotional: bracketForNotional, hasBrackets: hasBrackets, bracketSymbol: bracketSymbol,
    calcTrade: calcTrade, marketKey: marketKey, marketDetails: marketDetails, calculate: calculate
  };
});
