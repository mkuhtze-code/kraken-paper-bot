/* Worker pool for the research loop. READ ONLY research helper.
 *
 * Spawns `workers` worker threads (default: CPU count - 1, at most 8). Each
 * worker loads the visible candles once and scores variants in parallel, so
 * one run can score hundreds of variants at once.
 */
'use strict';

const os = require('os');
const path = require('path');
const { Worker } = require('worker_threads');

function defaultWorkers() {
  const n = typeof os.availableParallelism === 'function' ? os.availableParallelism() : os.cpus().length;
  return Math.max(1, Math.min(8, Math.max(1, n)));
}

/* cfg: {rule, market, timeframe, blocks, cutoff, fixed, workers, label}
 * Returns {evaluate(variants) -> Promise<results aligned>, holds, close()}.
 * `holds` is known after the first evaluation (each worker sends the same). */
function makeEvaluator(cfg) {
  const nWorkers = Math.max(1, Math.min(cfg.workers || defaultWorkers(), 16));
  const workerFile = path.join(__dirname, 'worker.js');
  const workers = [];
  const holds = {};
  let readyCount = 0;
  let nextJob = 1;
  const pending = new Map(); // job id -> {resolve, reject}

  function spawn() {
    const w = new Worker(workerFile, {
      workerData: { rule: cfg.rule, market: cfg.market, timeframe: cfg.timeframe || null, blocks: cfg.blocks, cutoff: cfg.cutoff === undefined ? null : cfg.cutoff, fixed: cfg.fixed || null }
    });
    w.on('message', function (msg) {
      if (msg.ready) {
        Object.assign(holds, msg.holds || {});
        readyCount++;
        return;
      }
      const job = pending.get(msg.id);
      if (!job) { return; }
      pending.delete(msg.id);
      if (msg.error) { job.reject(new Error(msg.error)); } else { job.resolve(msg.result); }
    });
    w.on('error', function (err) {
      for (const [id, job] of Array.from(pending.entries())) {
        pending.delete(id);
        job.reject(err);
      }
    });
    workers.push(w);
    return w;
  }

  for (let i = 0; i < nWorkers; i++) { spawn(); }

  function waitReady() {
    return new Promise(function (resolve) {
      (function check() {
        if (readyCount >= nWorkers) { resolve(); } else { setTimeout(check, 5); }
      })();
    });
  }

  async function evaluate(variants) {
    await waitReady();
    const results = new Array(variants.length);
    let next = 0;
    const active = new Set();
    return new Promise(function (resolve, reject) {
      let failed = false;
      function fail(err) { if (!failed) { failed = true; reject(err); } }
      function dispatch() {
        if (failed) { return; }
        for (let wi = 0; wi < workers.length; wi++) {
          if (active.has(wi)) { continue; }
          if (next >= variants.length) { break; }
          const idx = next++;
          active.add(wi);
          const id = nextJob++;
          pending.set(id, {
            resolve: function (res) {
              active.delete(wi);
              results[idx] = res;
              if (results.filter(function (r) { return r !== undefined; }).length === variants.length) {
                resolve(results);
              } else {
                dispatch();
              }
            },
            reject: function (err) { active.delete(wi); fail(err); }
          });
          workers[wi].postMessage({ id: id, params: variants[idx] });
        }
        if (variants.length === 0) { resolve(results); }
        if (pending.size === 0 && next >= variants.length && active.size === 0 && variants.length > 0) {
          if (results.filter(function (r) { return r !== undefined; }).length === variants.length) { resolve(results); }
        }
      }
      dispatch();
    });
  }

  async function close() {
    await Promise.all(workers.map(function (w) { return w.terminate(); }));
  }

  return { evaluate: evaluate, close: close, holds: holds, workers: nWorkers };
}

module.exports = { makeEvaluator, defaultWorkers };
