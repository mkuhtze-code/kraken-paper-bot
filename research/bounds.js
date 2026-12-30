/* Bounded parameter space for the research loop. READ ONLY research helper.
 *
 * Each rule family lists the settings it may move. A setting is either:
 *   number: a value from min to max in steps of `step` (values off the step
 *           grid and values outside min/max are REJECTED, never clipped)
 *   choice: one of a fixed list of words
 * Settings that are not in the list are rejected too (no lever, no fee cut,
 * no change to the risk setting, no extra coins).
 */
'use strict';

class SettingsError extends Error {}

const RULES = {
  day: {
    id: 'day',
    label: 'Day trading rule (15m trigger, 4h filter)',
    markets: ['crypto'],
    min_population: 300,
    default_population: 300,
    startingBalance: 10000.0,
    fixed: {
      risk_mode: 'usd', risk_value: 250.0, leverage: 2.0, leverage_max: 50.0,
      confirm_entry_bars: 4, fresh_breakout_4h: 20, fresh_window_15m: 24
    },
    settings: [
      { name: 'filter_ma', type: 'number', min: 50, max: 200, step: 10, default: 100 },
      { name: 'filter_slope_lb', type: 'number', min: 1, max: 10, step: 1, default: 5 },
      { name: 'breakout', type: 'number', min: 10, max: 40, step: 5, default: 20 },
      { name: 'pullback', type: 'number', min: 1, max: 4, step: 1, default: 3 },
      { name: 'stop_atr', type: 'number', min: 1.0, max: 3.0, step: 0.25, default: 1.5 },
      { name: 'atr_period', type: 'number', min: 10, max: 20, step: 2, default: 14 },
      { name: 'confirm_candles', type: 'number', min: 0, max: 3, step: 1, default: 2 },
      { name: 'exit_mode', type: 'choice', values: ['filter_flip', 'target_1.5', 'target_2', 'trail_4h', 'time_16'], default: 'filter_flip' },
      { name: 'fee_mode', type: 'choice', values: ['taker', 'maker'], default: 'taker' }
    ]
  },
  trend: {
    id: 'trend',
    label: 'Plain trend rule (long only: above average, fresh breakout, exit below average)',
    markets: ['crypto', 'stock', 'forex'],
    timeframes: { crypto: ['4h', '1d'], stock: ['1d'], forex: ['1d'] },
    min_population: 300,
    default_population: 300,
    startingBalance: 10000.0,
    fixed: {
      risk_mode: 'pct', risk_value: 0.01, leverage: 1.0, leverage_max: 1.0
    },
    settings: [
      { name: 'entry_ma', type: 'number', min: 20, max: 200, step: 10, default: 100 },
      { name: 'exit_ma', type: 'number', min: 20, max: 200, step: 10, default: 100 },
      { name: 'breakout', type: 'number', min: 10, max: 120, step: 5, default: 55 },
      { name: 'slope_lb', type: 'number', min: 1, max: 10, step: 1, default: 5 },
      { name: 'stop_atr', type: 'number', min: 1.0, max: 4.0, step: 0.25, default: 3.0 },
      { name: 'atr_period', type: 'number', min: 10, max: 20, step: 2, default: 14 },
      { name: 'fee_mode', type: 'choice', values: ['taker', 'maker'], default: 'taker' }
    ]
  },
  orb: {
    id: 'orb',
    label: 'Forex opening range breakout (17:00 New York open, last two candles band, first 15m close outside)',
    markets: ['forex'],
    timeframes: { forex: ['15m'] },
    min_population: 24,
    default_population: 24,
    startingBalance: 10000.0,
    fixed: {
      risk_mode: 'pct', risk_value: 0.01, leverage: 1.0, leverage_max: 1.0,
      band_candles: 2, max_band_atr: 6.0, stop_atr: 1.5, atr_period: 14,
      risk_pct: 0.01, fee: 0.0
    },
    settings: [
      { name: 'band_candle_minutes', type: 'choice', values: [15, 60, 240], default: 60 },
      { name: 'stop_mode', type: 'choice', values: ['band', 'atr'], default: 'band' },
      { name: 'exit_mode', type: 'choice', values: ['day_close', 'target_1.5', 'target_2', 'target_3'], default: 'day_close' }
    ]
  },
  xsec: {
    id: 'xsec',
    label: 'Cross-sectional momentum across coins (rank by lookback return, hold strongest few, equal weight)',
    markets: ['crypto'],
    timeframes: { crypto: ['1d'] },
    min_population: 144,
    default_population: 144,
    startingBalance: 10000.0,
    fixed: {
      leverage: 1.0, leverage_max: 2.0, fee_mode: 'taker', funding: 0.0,
      execution: 'UTC day open after previous UTC day close', filter_days: 200
    },
    settings: [
      { name: 'lookback_days', type: 'choice', values: [3, 5, 10, 20], default: 10 },
      { name: 'hold_count', type: 'choice', values: [1, 2, 3], default: 2 },
      { name: 'rebalance', type: 'choice', values: ['daily', 'weekly'], default: 'weekly' },
      { name: 'bear_mode', type: 'choice', values: ['flat', 'short'], default: 'flat' },
      { name: 'market_filter', type: 'choice', values: ['off', 'spy_200', 'btc_200'], default: 'spy_200' }
    ]
  },
  carry: {
    id: 'carry',
    label: 'Funding carry (crowded long perps when 8h funding is high, reverse when negative)',
    markets: ['crypto'],
    timeframes: { crypto: ['1d'] },
    min_population: 72,
    default_population: 72,
    startingBalance: 10000.0,
    fixed: {
      leverage: 1.0, leverage_max: 1.0, fee_mode: 'taker', stop_mode: 'none', start_utc_day: 'next daily close'
    },
    settings: [
      { name: 'entry_threshold', type: 'choice', values: [0.0001, 0.0003, 0.0005], default: 0.0003 },
      { name: 'lookback_days', type: 'choice', values: [1, 3, 7], default: 3 },
      { name: 'hold', type: 'choice', values: ['until_flip', '1', '3', '7'], default: 'until_flip' },
      { name: 'funding_mode', type: 'choice', values: ['spot', 'perp'], default: 'spot' }
    ]
  },
  oi: {
    id: 'oi',
    label: 'Open-interest regime (OI change and price direction as a trend gate or standalone signal)',
    markets: ['crypto'],
    timeframes: { crypto: ['1d'] },
    min_population: 48,
    default_population: 48,
    startingBalance: 10000.0,
    fixed: {
      leverage: 1.0, leverage_max: 1.0, fee_mode: 'taker', stop_mode: 'none', start_utc_day: 'next daily close',
      trend_ma: 100, trend_breakout: 20
    },
    settings: [
      { name: 'oi_lookback', type: 'choice', values: [1, 3, 7], default: 3 },
      { name: 'quadrant', type: 'choice', values: ['new_longs', 'new_shorts', 'short_covering', 'long_liquidation'], default: 'new_longs' },
      { name: 'mode', type: 'choice', values: ['gate', 'standalone'], default: 'gate' },
      { name: 'funding_mode', type: 'choice', values: ['spot', 'perp'], default: 'spot' }
    ]
  },
  regime: {
    id: 'regime',
    label: 'Hold while above the moving average (daily close above the N-day average, exit below)',
    markets: ['crypto', 'stock', 'forex'],
    timeframes: { crypto: ['1d'], stock: ['1d'], forex: ['1d'] },
    min_population: 40,
    default_population: 100,
    startingBalance: 10000.0,
    fixed: {
      leverage: 1.0, leverage_max: 1.0, sizing: 'full_equity', stop_mode: 'none'
    },
    settings: [
      { name: 'ma_days', type: 'number', min: 50, max: 300, step: 25, default: 200 },
      { name: 'band_pct', type: 'number', min: 0, max: 5, step: 1, default: 0 },
      { name: 'fee_mode', type: 'choice', values: ['taker', 'maker'], default: 'taker' }
    ]
  }
};

function getRule(ruleId) {
  const r = RULES[ruleId];
  if (!r) {
    throw new SettingsError('unknown rule family "' + ruleId + '" (use orb, day, trend, regime, xsec, carry or oi)');
  }
  return r;
}

function specFor(ruleId, name) {
  const rule = getRule(ruleId);
  for (const s of rule.settings) {
    if (s.name === name) { return s; }
  }
  return null;
}

function decimalsOf(step) {
  const s = String(step);
  const i = s.indexOf('.');
  return i < 0 ? 0 : s.length - i - 1;
}

function roundTo(value, decimals) {
  const f = Math.pow(10, decimals);
  return Math.round(value * f) / f;
}

/* Check one setting. Throws SettingsError; never clips. Returns the clean value. */
function checkSetting(ruleId, name, value) {
  const spec = specFor(ruleId, name);
  if (!spec) {
    throw new SettingsError('setting "' + name + '" is not in the ' + ruleId + ' rule bounds');
  }
  if (spec.type === 'choice') {
    if (spec.values.indexOf(value) < 0) {
      throw new SettingsError(name + ' must be one of ' + spec.values.join(', ') + ' (got ' + JSON.stringify(value) + ')');
    }
    return value;
  }
  if (typeof value !== 'number' || !isFinite(value)) {
    throw new SettingsError(name + ' must be a finite number (got ' + JSON.stringify(value) + ')');
  }
  if (value < spec.min - 1e-12 || value > spec.max + 1e-12) {
    throw new SettingsError(name + ' = ' + value + ' is outside its bounds ' + spec.min + ' to ' + spec.max);
  }
  const steps = (value - spec.min) / spec.step;
  if (Math.abs(steps - Math.round(steps)) > 1e-9) {
    throw new SettingsError(name + ' = ' + value + ' is not on its step grid (' + spec.min + ' + n x ' + spec.step + ')');
  }
  return roundTo(value, Math.max(decimalsOf(spec.step), 0) + 2);
}

/* Validate a full setting set. Missing settings are filled from the defaults;
 * unknown or out-of-bounds settings throw SettingsError (no silent clipping). */
function validateSettings(ruleId, settings) {
  const rule = getRule(ruleId);
  const input = settings || {};
  for (const key of Object.keys(input)) {
    if (!specFor(ruleId, key)) {
      throw new SettingsError('setting "' + key + '" is not in the ' + ruleId + ' rule bounds');
    }
  }
  const out = {};
  for (const spec of rule.settings) {
    const v = Object.prototype.hasOwnProperty.call(input, spec.name) ? input[spec.name] : spec.default;
    out[spec.name] = checkSetting(ruleId, spec.name, v);
  }
  return out;
}

function defaultSettings(ruleId) {
  return validateSettings(ruleId, {});
}

/* All allowed values of one setting, in order (small: the space is bounded). */
function valuesOf(spec) {
  if (spec.type === 'choice') { return spec.values.slice(); }
  const out = [];
  const n = Math.round((spec.max - spec.min) / spec.step);
  const dec = decimalsOf(spec.step) + 2;
  for (let i = 0; i <= n; i++) { out.push(roundTo(spec.min + i * spec.step, dec)); }
  return out;
}

/* Count of distinct setting sets in the space (for the report). */
function spaceSize(ruleId) {
  const rule = getRule(ruleId);
  let n = 1;
  for (const spec of rule.settings) { n *= valuesOf(spec).length; }
  return n;
}

/* Plain text of a setting set, e.g. "filter_ma 100, stop_atr 1.5, ...". */
function settingsText(ruleId, settings) {
  const rule = getRule(ruleId);
  return rule.settings.map(function (s) { return s.name + ' ' + settings[s.name]; }).join(', ');
}

function keyOf(ruleId, settings) {
  const rule = getRule(ruleId);
  return rule.settings.map(function (s) { return s.name + '=' + settings[s.name]; }).join('|');
}

module.exports = {
  SettingsError, RULES, getRule, specFor, checkSetting, validateSettings, defaultSettings,
  valuesOf, spaceSize, settingsText, keyOf, decimalsOf
};
