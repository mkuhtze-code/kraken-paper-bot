/* Node harness for the dashboard auto-tune worker.
 * Loads docs/auto-tune-worker.js exactly as the browser does (importScripts),
 * feeds it the recorded BTC/USD 4h series and checks that one auto-tune call
 * returns a valid decision without a missing-script or calcTrade error.
 */
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');
const DOCS = path.join(ROOT, 'docs');
const loadedScripts = [];
let resolveResult = null;
const sandbox = {
  console: console,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  Promise: Promise,
  Date: Date,
  Math: Math,
  JSON: JSON,
  Number: Number,
  String: String,
  Array: Array,
  Object: Object,
  Error: Error,
  TypeError: TypeError,
  isFinite: isFinite,
  parseFloat: parseFloat,
  parseInt: parseInt,
  Uint8Array: Uint8Array,
  ArrayBuffer: ArrayBuffer,
  DataView: DataView,
  Float64Array: Float64Array,
  Int32Array: Int32Array,
  atob: typeof atob === 'function' ? atob : function (s) { return Buffer.from(String(s), 'base64').toString('binary'); },
  btoa: typeof btoa === 'function' ? btoa : function (s) { return Buffer.from(String(s), 'binary').toString('base64'); },
  fetch: async function (url) {
    const clean = String(url).split('?')[0];
    const file = path.join(DOCS, clean);
    if (!fs.existsSync(file)) return { ok: false, status: 404, json: async function () { return {}; } };
    const text = fs.readFileSync(file, 'utf8');
    return {
      ok: true, status: 200,
      json: async function () { return JSON.parse(text); },
      text: async function () { return text; }
    };
  },
  importScripts: function () {
    for (let i = 0; i < arguments.length; i++) {
      const raw = String(arguments[i]);
      loadedScripts.push(raw);
      const file = raw.split('?')[0];
      const code = fs.readFileSync(path.join(DOCS, file), 'utf8');
      vm.runInContext(code, context, { filename: file });
    }
  },
  postMessage: function (msg) {
    if (resolveResult) resolveResult(msg);
  }
};
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
sandbox.window = sandbox;
const context = vm.createContext(sandbox);

(async function main() {
  try {
    vm.runInContext(fs.readFileSync(path.join(DOCS, 'auto-tune-worker.js'), 'utf8'), context,
      { filename: 'auto-tune-worker.js' });
    assert.ok(loadedScripts.some(function (u) { return /^binance_brackets\.js\?v=\d+/.test(u); }), loadedScripts.join(', '));
    assert.ok(loadedScripts.some(function (u) { return /^loss-calculator\.js\?v=\d+/.test(u); }), loadedScripts.join(', '));
    assert.ok(loadedScripts.some(function (u) { return /^backtest-engine\.js\?v=\d+/.test(u); }), loadedScripts.join(', '));
    assert.ok(loadedScripts.some(function (u) { return /^backtest-search\.js\?v=\d+/.test(u); }), loadedScripts.join(', '));
    assert.ok(loadedScripts.some(function (u) { return /^auto-tune\.js\?v=\d+/.test(u); }), loadedScripts.join(', '));
    assert.strictEqual(typeof sandbox.self.onmessage, 'function');

    const index = JSON.parse(fs.readFileSync(path.join(DOCS, 'data', 'backtest', 'index.json'), 'utf8'));
    const inst = index.instruments.filter(function (i) { return i.id === 'challenge-50-to-1000'; })[0];
    assert.ok(inst, 'challenge instrument missing from backtest index');
    const req = {
      seriesIds: ['btc-4h'],
      baseSettings: inst.default_settings,
      isOrb: false,
      strategyId: inst.bot_strategy_id,
      startTs: Math.max(inst.range.start_ts, inst.range.end_ts - 2 * 365 * 86400),
      endTs: inst.range.end_ts
    };
    const msg = await new Promise(function (resolve, reject) {
      resolveResult = resolve;
      sandbox.self.onmessage({ data: req });
      setTimeout(function () { reject(new Error('auto-tune worker timed out')); }, 60000);
    });
    assert.strictEqual(msg.ok, true, JSON.stringify(msg));
    assert.ok(msg.result && typeof msg.result.action === 'string', JSON.stringify(msg.result));
    assert.notStrictEqual(msg.result.action, 'failed', JSON.stringify(msg.result));
    console.log('auto-tune worker loaded ' + loadedScripts.join(', '));
    console.log('auto-tune worker result: ' + msg.result.action + ' - ' + msg.result.summary);
  } catch (err) {
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
})();
