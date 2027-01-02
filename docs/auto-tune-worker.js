/* Background worker for dashboard auto-tuning. Loads the recorded series and
   runs the same thorough backtest parameter search as the Backtest page, then
   returns the assign-or-keep decision. The page terminates this worker on
   timeout. */
importScripts("binance_brackets.js?v=1", "loss-calculator.js?v=2", "backtest-engine.js?v=6",
  "backtest-search.js?v=4", "auto-tune.js?v=4");

self.onmessage = function (ev) {
  var req = ev.data || {};
  function fail(err) {
    self.postMessage({ ok: false, error: String(err && err.message ? err.message : err) });
  }
  fetch("data/backtest/index.json?t=" + Date.now(), { cache: "no-store" })
    .then(function (res) { if (!res.ok) throw new Error("history index HTTP " + res.status); return res.json(); })
    .then(function (index) {
      var metas = (req.seriesIds || []).map(function (id) {
        var m = index && index.series ? index.series[id] : null;
        if (!m || !m.file) throw new Error("history file missing for " + id);
        return m;
      });
      if (!metas.length) throw new Error("no history series selected");
      return Promise.all(metas.map(function (m) {
        return fetch("data/backtest/" + m.file + "?t=" + Date.now(), { cache: "no-store" })
          .then(function (res) { if (!res.ok) throw new Error("history HTTP " + res.status); return res.json(); })
          .then(function (doc) { return BT.decodeSeries(doc); });
      }));
    })
    .then(function (series) {
      if (!series.length || series.every(function (s) { return !s.bars || !s.bars.length; })) {
        throw new Error("history files have no candles");
      }
      var result = AutoTune.runSearchAndDecide({
        series: series,
        baseSettings: req.baseSettings,
        isOrb: !!req.isOrb,
        strategyId: req.strategyId || null,
        startTs: req.startTs,
        endTs: req.endTs
      });
      self.postMessage({ ok: true, result: result });
    })
    .catch(fail);
};
