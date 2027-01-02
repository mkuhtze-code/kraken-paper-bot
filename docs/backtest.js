/* Backtest page: forms, candlestick chart, equity, trades, compare. READ ONLY.
 * The rules engine lives in docs/backtest-engine.js (window.BT), loaded first.
 */
(function (global) {
  'use strict';
  var BT = global.BT;
  var normaliseParams = BT.normaliseParams, decodeSeries = BT.decodeSeries,
      simulate = BT.simulate, fmtPrice = BT._fmtPrice,
      normaliseOrbParams = BT.normaliseOrbParams, simulateOrb = BT.simulateOrb;
  var Search = global.BTSearch;
  var Send = global.BacktestSend;
  var Finder = global.StrategyFinder;
  var Agg = global.Aggressiveness;
  var SEND_REPO = 'mkuhtze-code/kraken-paper-bot';
  var SEND_BRANCH = 'main';
  var SEND_REGISTRY_URL = 'https://api.github.com/repos/' + SEND_REPO + '/contents/data/bots.json';
  var sendReqSeq = 0;

  // =========================================================================
  // Page
  // =========================================================================
  var $ = function (id) { return document.getElementById(id); };
  var COL = { bg: '#131a22', grid: '#263240', text: '#e6edf3', muted: '#8b98a5', up: '#3fb950', down: '#ff6b61',
              fast: '#58a6ff', slow: '#e3b341', stop: '#ff6b61', entry: '#3fb950', exit: '#ff9f1c', accent: '#58a6ff' };
  var state = {
    index: null, inst: null, seriesDocs: {}, seriesData: {}, result: null, settings: null,
    primary: 0, view: null, compare: [], crosshair: null, loading: 0, loadInfo: null,
    searchResult: null, send: null, strategies: null, strategyId: null, showAllTrades: false
  };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (text !== undefined && text !== null) { e.textContent = text; }
    return e;
  }
  function fmtMoney(v) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    var neg = v < 0;
    var s = Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (neg ? '-$' : '$') + s;
  }
  function fmtSignedMoney(v) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return (v > 0 ? '+' : '') + fmtMoney(v);
  }
  function fmtPct(v, digits) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    var d = digits === undefined ? 2 : digits;
    return (v > 0 ? '+' : '') + v.toFixed(d) + '%';
  }
  function fmtNum(v, digits) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return v.toFixed(digits === undefined ? 2 : digits);
  }
  function isoDay(ts) { return new Date(ts * 1000).toISOString().slice(0, 10); }
  function isoDayTime(ts) { return new Date(ts * 1000).toISOString().slice(0, 16).replace('T', ' ') + ' UTC'; }
  function shortDay(ts) { return new Date(ts * 1000).toISOString().slice(0, 10); }
  function pnlClass(v) { return v > 0 ? 'up' : (v < 0 ? 'down' : 'flat'); }

  function showWarnings() {
    var box = $('warn');
    box.textContent = '';
    box.className = 'banner warn hidden';
    if (!state.index) { return; }
    var sp = state.index.splits;
    var s = Math.floor(Date.parse($('start').value + 'T00:00:00Z') / 1000);
    var e = Math.floor(Date.parse($('end').value + 'T23:59:59Z') / 1000);
    var msgs = [];
    if (isFinite(s) && isFinite(e)) {
      if (s <= sp.dev_end && e >= sp.dev_start) {
        msgs.push(['Dates overlap the rules\u2019 test stretch. Not proof.',
          'These dates overlap ' + sp.dev_start_date + ' to ' + sp.dev_end_date +
          '. That is the stretch the current rules were picked on. A good result here is not proof: the rules already fit this data.']);
      } else if (s >= sp.holdout_start) {
        msgs.push(['Held-out dates. Trying settings fits this data.',
          'These dates are in the held-out part (' + sp.holdout_start_date + ' onward). The current rules were tested on it once. ' +
          'If you try many settings and keep the best, you are fitting this data too.']);
      }
    }
    if (msgs.length) {
      box.className = 'banner warn';
      var wd = el('details', 'warn-more');
      wd.appendChild(el('summary', null, msgs.map(function (m) { return m[0]; }).join(' ')));
      var wb = el('div', 'warn-body');
      wb.appendChild(el('p', 'small muted', msgs.map(function (m) { return m[1]; }).join(' ')));
      wd.appendChild(wb);
      box.appendChild(wd);
    }
    showFeeWarning();
  }

  // Fast bots (15m, 1h): the fee warning with the worked maths, and a labelled
  // maker-fee comparison. The fee matches the data venue of the candle series
  // (Coinbase Exchange for crypto: 0.40% maker / 0.60% taker; 0.10%/0.10%
  // default where no venue line exists) plus the measured slippage.
  function showFeeWarning() {
    var box = $('fee-warn');
    if (!box) { return; }
    box.textContent = '';
    box.className = 'banner warn hidden';
    var inst = state.inst;
    if (!inst || !inst.fee_warning) { return; }
    box.className = 'banner warn';
    var costs = inst.costs || {};
    var rt = costs.round_trip_taker_pct;
    var fd = el('details', 'warn-more');
    fd.appendChild(el('summary', null, 'Fast candles: high fees' + (rt ? ' (' + rt + '% round trip)' : '') + '.'));
    var fb = el('div', 'warn-body');
    fb.appendChild(el('p', 'small muted', inst.fee_warning + (inst.fee_range_note ? ' ' + inst.fee_range_note : '')));
    if (costs.maker_note) {
      fb.appendChild(el('p', 'small muted', costs.maker_note));
      var btn = el('button', 'btn', 'Use maker fee ' + (costs.maker_fee * 100).toFixed(2) + '% to compare');
      btn.type = 'button';
      btn.id = 'maker-fee';
      btn.addEventListener('click', function () {
        $('fee').value = +(costs.maker_fee * 100).toFixed(2);
        $('fee-note').textContent = 'Fee field is set to the maker rate (' + (costs.maker_fee * 100).toFixed(2) +
          '%) for comparison only: a limit order that rests in the book pays it, a maker fill is not guaranteed, ' +
          'and the live paper bots pay taker ' + (costs.fee * 100).toFixed(2) + '%. Press Run backtest or Add to compare.';
        runBacktest(false);
      });
      fb.appendChild(btn);
    }
    fd.appendChild(fb);
    box.appendChild(fd);
  }

  // Day trading table (precomputed by tools/daytrade_report.py). READ ONLY.
  function renderDaytrade(idx) {
    var box = $('daytrade');
    if (!box || !idx.daytrade) { return; }
    var dt = idx.daytrade, pr = dt.params || {}, fc = dt.fees || {}, st = dt.settings || {};
    var exL = st.exit_labels || {}, enL = st.entry_labels || {};
    box.textContent = '';
    $('dt-note').textContent = 'Rules: 4h trend filter (close above/below the ' + pr.filter_ma + '-bar average and the average ' +
      'rising/falling over ' + pr.filter_slope_lb + ' bars), then a 15m trigger: ' + pr.pullback + '-candle pullback and a close ' +
      'above the ' + pr.breakout + '-bar high (long), or bounce and close below the ' + pr.breakout + '-bar low (short). Hard stop ' +
      pr.stop_atr + ' x ATR(' + pr.atr_period + ') of the 15m candles, or the pullback/bounce swing when further. Size = risk ' +
      'per trade (here $' + st.risk_value + ') / stop distance, cut to the ' + st.leverage_max + 'x leverage ceiling, the margin ' +
      'available and the ' + st.liq_gap + 'x liquidation gap. 8 exit variants x 3 entry rules x taker/maker, all 48 rows per coin, ' +
      'nothing tuned. Fees: taker entry ' + fc.taker_pct + '% + ' + fc.slippage_exit_pct + '% slippage; maker entry ' +
      fc.maker_entry_pct + '% limit at the signal close (filled only if a later 15m candle trades through it within ' +
      fc.maker_fill_candles + ' candles, else cancelled); exit always ' + fc.taker_pct + '% + ' + fc.slippage_exit_pct +
      '% slippage. Round trip: taker ' + fc.round_trip_taker_pct + '%, maker ' + fc.round_trip_maker_pct +
      '% when filled. Funding: paper estimate ' + fc.funding_rate_annual_pct + '% a year on the borrowed part. Data: ' +
      dt.window.start_utc.slice(0, 10) + ' to ' + dt.window.end_utc.slice(0, 10) + ' (' + dt.window.days + ' days, ' +
      dt.window.bars_15m + ' 15m candles; ' + dt.source + ').';
    Object.keys(dt.symbols).forEach(function (pair) {
      var s = dt.symbols[pair];
      box.appendChild(el('h3', 'dt-pair', pair + ' - buy and hold ' + fmtPct(s.buy_hold_pct) + ' (' + fmtMoney(s.buy_hold_final) + ' on $10,000)'));
      var wrap = el('div', 'dt-wrap');
      var t = el('table', 'dt-table');
      var tr = el('tr');
      ['Entry rule', 'Exit', 'Entry', 'Trades', 'Win', 'Avg win', 'Avg loss', 'Fees', 'Worst DD', 'Return'].forEach(function (h) {
        tr.appendChild(el('th', null, h));
      });
      t.appendChild(tr);
      s.results.forEach(function (r) {
        var row = el('tr');
        row.appendChild(el('td', null, enL[r.entry_rule] || r.entry_rule));
        row.appendChild(el('td', null, exL[r.exit_rule] || r.exit_rule));
        row.appendChild(el('td', null, r.entry_mode));
        row.appendChild(el('td', null, String(r.trades)));
        row.appendChild(el('td', null, r.win_rate_pct === null ? 'n/a' : fmtNum(r.win_rate_pct, 1) + '%'));
        row.appendChild(el('td', null, fmtMoney(r.avg_win)));
        row.appendChild(el('td', null, fmtMoney(-(r.avg_loss || 0))));
        row.appendChild(el('td', null, fmtMoney(r.fees_paid)));
        row.appendChild(el('td', null, fmtNum(r.max_drawdown_pct, 1) + '%'));
        row.appendChild(el('td', pnlClass(r.return_pct), fmtPct(r.return_pct)));
        t.appendChild(row);
      });
      wrap.appendChild(t);
      box.appendChild(wrap);
    });
    if (dt.plain_words) { box.appendChild(el('p', 'small muted', dt.plain_words)); }
  }

  // Research loop runs (precomputed by research/run.js). READ ONLY.
  function renderResearch(idx) {
    var box = $('research');
    if (!box) { return; }
    var runs = idx.research || [];
    box.textContent = '';
    var note = $('rs-note');
    if (!runs.length) {
      if (note) { note.textContent = 'No research run yet. Run node research/run.js search --rule day --market crypto --population 300 --generations 3.'; }
      return;
    }
    if (note) {
      note.textContent = 'Median = median return after fees of all variants tried (fitness = the lower of the tune and prove return). ' +
        'Share beating fees = variants with fitness above 0 after fees. Chosen settings = centre of a broad cluster (all one-step ' +
        'neighbours good); a spike is rejected and no proposal is written. The sealed block is opened once, after the choice, ' +
        'and never changes it.';
    }
    var wrap = el('div', 'dt-wrap');
    var t = el('table', 'dt-table');
    var tr = el('tr');
    ['Date', 'Rule', 'Tried', 'Median', 'Beat fees', 'Chosen settings', 'Sealed block'].forEach(function (h) {
      tr.appendChild(el('th', null, h));
    });
    t.appendChild(tr);
    runs.forEach(function (r) {
      var row = el('tr');
      row.appendChild(el('td', null, (r.created_at || '').slice(0, 10)));
      row.appendChild(el('td', null, r.rule + ' / ' + r.market + (r.timeframe ? ' ' + r.timeframe : '')));
      row.appendChild(el('td', null, String(r.variants_tried)));
      row.appendChild(el('td', pnlClass(r.median_fitness_pct), fmtPct(r.median_fitness_pct)));
      row.appendChild(el('td', null, r.share_beat_fees === null ? 'n/a' : fmtNum(r.share_beat_fees * 100, 1) + '%'));
      row.appendChild(el('td', null, r.chosen ? r.chosen.settings_text : 'No proposal (spike or no edge)'));
      var sealedText = 'Not opened yet';
      if (r.sealed) {
        sealedText = fmtPct(r.sealed.score_pct) + ' vs hold ' + fmtPct(r.sealed.hold_pct) + ' | ' + r.variants_tried + ' tried';
      }
      row.appendChild(el('td', null, sealedText));
      t.appendChild(row);
    });
    wrap.appendChild(t);
    box.appendChild(wrap);
    runs.forEach(function (r) {
      var line = (r.run_id || '') + ': ';
      if (r.chosen) {
        line += 'chosen ' + r.chosen.settings_text + ' (fitness ' + fmtPct(r.chosen.fitness_pct) + ', tune ' +
          fmtPct(r.chosen.tune_pct) + ', prove ' + fmtPct(r.chosen.prove_pct) + ', ' + r.chosen.neighbours + ' good neighbours). ';
      } else {
        line += 'no proposal: ' + (r.spike_reason || 'no broad cluster') + ' ';
      }
      line += 'Proposal only: nothing here changes a live bot.';
      box.appendChild(el('p', 'small muted', line));
    });
  }

  var PICKABLE_IDS = ['trend-breakout', 'crypto-volume-breakout', 'crypto-pinbar', 'fifty-ema-breakout'];
  var PAGE_ENGINES = ['trend', 'volume-breakout', 'pinbar', 'fifty-ema-breakout'];
  function strategyList() {
    return (state.strategies && state.strategies.strategies) || [];
  }
  function strategyById(id) {
    var list = strategyList();
    for (var i = 0; i < list.length; i++) { if (list[i].id === id) { return list[i]; } }
    return null;
  }
  function isPickableStrategy(st) {
    return !!(st && PICKABLE_IDS.indexOf(st.id) >= 0 && st.status === 'passed on unseen data' &&
              PAGE_ENGINES.indexOf(st.engine) >= 0);
  }
  function currentStrategy() {
    var sid = state.strategyId || (state.strategies && state.strategies.default_strategy) || 'trend-breakout';
    return strategyById(sid);
  }
  function defaultStrategyFor(inst) {
    if (inst && inst.strategy_id && isPickableStrategy(strategyById(inst.strategy_id))) { return inst.strategy_id; }
    if (isPickableStrategy(strategyById('trend-breakout'))) { return 'trend-breakout'; }
    for (var i = 0; i < PICKABLE_IDS.length; i++) { if (isPickableStrategy(strategyById(PICKABLE_IDS[i]))) { return PICKABLE_IDS[i]; } }
    return 'trend-breakout';
  }
  function strategyEngine() {
    var st = currentStrategy();
    return st ? st.engine : (isOrbInstrumentRaw() ? 'orb' : 'trend');
  }
  function isVolumeBreakout() { return strategyEngine() === 'volume-breakout'; }
  function isOrbInstrumentRaw() {
    return !!(state.inst && (state.inst.strategy === 'orb' || state.inst.profile === 'forex-orb'));
  }
  function isOrbInstrument() {
    return strategyEngine() === 'orb';
  }
  function strategyBlocker() {
    var st = currentStrategy();
    if (!st) { return 'Could not load the strategy list. Refresh the page.'; }
    if (st.engine === 'buy-hold') { return 'Buy and hold is the benchmark column, not a runnable strategy. Pick a passed strategy.'; }
    if (!isPickableStrategy(st)) {
      return 'This strategy is not available here: it did not pass the unseen test (Gate V2), so the page does not run it and no bot can be created from it. Pick a passed strategy.';
    }
    if (PAGE_ENGINES.indexOf(st.engine) < 0) {
      return 'The page does not run the ' + st.engine + ' rule yet. Pick a passed strategy that the page can run.';
    }
    if (!state.inst) { return 'Pick an asset first.'; }
    if ((st.markets || []).indexOf(state.inst.market) < 0) {
      return st.name + ' works on ' + (st.markets || []).join(', ') + ', not ' + state.inst.market + '. Pick an asset from a matching market.';
    }
    if ((st.timeframes || []).indexOf(state.inst.timeframe) < 0) {
      return st.name + ' works on ' + (st.timeframes || []).join(', ') + ' candles, not ' + state.inst.timeframe + '. Pick an asset on a matching timeframe.';
    }
    return '';
  }
  function strategyDefaults() {
    var st = currentStrategy();
    var out = {};
    ((st && st.settings) || []).forEach(function (x) { out[x.name] = x.default; });
    return out;
  }
  function showStrategyStatus() {
    var el = $('strategy-status');
    if (!el) { return; }
    var st = currentStrategy();
    if (!st) { el.textContent = 'Could not load the strategy list.'; return; }
    var block = strategyBlocker();
    el.textContent = 'Status: ' + st.status + '.' + (block ? ' ' + block : '');
    var full = $('strategy-status-full');
    if (full) { full.textContent = st.status_line || ''; }
  }
  function populateStrategies(keepId) {
    var sel = $('strategy-pick');
    if (!sel) { return; }
    sel.textContent = '';
    PICKABLE_IDS.forEach(function (id) {
      var st = strategyById(id);
      if (!isPickableStrategy(st)) { return; }
      var o = el('option', null, st.name + ' \u00b7 ' + st.status);
      o.value = st.id;
      sel.appendChild(o);
    });
    var want = keepId || state.strategyId || (state.strategies && state.strategies.default_strategy) || '';
    if (want && isPickableStrategy(strategyById(want))) { sel.value = want; state.strategyId = want; }
    else if (sel.options.length) { sel.value = sel.options[0].value; state.strategyId = sel.value; }
  }
  function searchSupported() {
    var engine = strategyEngine();
    return engine === 'trend' || engine === 'volume-breakout' || engine === 'orb';
  }
  function updateStrategyUi() {
    var engine = strategyEngine();
    var trendBox = $('trend-settings'), orbBox = $('orb-settings'), volBox = $('volume-settings'),
        vbBox = $('volume-breakout-settings'), pbBox = $('pinbar-settings'), feBox = $('fifty-settings');
    var isTrend = engine === 'trend';
    var isVolume = engine === 'volume-breakout';
    if (trendBox) { trendBox.classList.toggle('hidden', !isTrend); }
    if (orbBox) { orbBox.classList.toggle('hidden', engine !== 'orb'); }
    if (volBox) { volBox.classList.toggle('hidden', !isTrend); }
    if (vbBox) { vbBox.classList.toggle('hidden', !isVolume); }
    if (pbBox) { pbBox.classList.toggle('hidden', engine !== 'pinbar'); }
    if (feBox) { feBox.classList.toggle('hidden', engine !== 'fifty-ema-breakout'); }
    var block = strategyBlocker();
    var runBtn = $('run'), bestBtn = $('find-best'), resetBtn = $('reset');
    if (runBtn) { runBtn.disabled = !!block; }
    if (bestBtn) { bestBtn.disabled = !!block || !searchSupported(); }
    if (resetBtn) { resetBtn.disabled = !state.strategies; }
    showStrategyStatus();
  }
  function settingsFromForm() {
    if (strategyEngine() === 'pinbar') {
      var pds = state.inst.default_settings || {};
      return {
        strategy: 'pinbar',
        pivot_n: Number($('pb-pivot').value),
        wick_ratio: Number($('pb-wick').value),
        trend_ma: Number($('pb-trend-ma').value),
        exit_ma: Number($('pb-exit-ma').value),
        stop_atr: Number($('pb-stop-atr').value),
        atr_period: Number($('pb-atr-period').value),
        allow_shorts: $('pb-shorts').value === 'on',
        risk_pct: Number($('pb-risk').value) / 100.0,
        fee: Number($('pb-fee').value) / 100.0,
        slippage: Number($('pb-slip').value) / 100.0,
        starting_balance: pds.starting_balance, leverage: 1.0, leverage_max: 1.0
      };
    }
    if (strategyEngine() === 'fifty-ema-breakout') {
      var fds = state.inst.default_settings || {};
      return {
        strategy: 'fifty-ema-breakout',
        fresh_breakout: $('fe-fresh').value === 'on',
        pullback_n: Number($('fe-pullback-n').value),
        pullback_test: $('fe-pullback-test').value,
        stop_mode: $('fe-stop-mode').value,
        exit_mode: $('fe-exit-mode').value,
        risk_pct: Number($('fe-risk').value) / 100.0,
        fee: Number($('fe-fee').value) / 100.0,
        slippage: Number($('fe-slip').value) / 100.0,
        starting_balance: fds.starting_balance, leverage: 1.0, leverage_max: 1.0
      };
    }
    if (isVolumeBreakout()) {
      var vds = state.inst.default_settings || {};
      return {
        strategy: 'volume-breakout',
        breakout: Number($('vb-breakout').value),
        exit_ma: Number($('vb-exit-ma').value),
        volume_lookback: Number($('vb-volume-lookback').value),
        volume_factor: Number($('vb-volume-factor').value),
        volume_gate: false, volume_direction: false,
        stop_mode: 'atr', stop_atr: Number($('vb-stop-atr').value), stop_value: Number($('vb-stop-atr').value),
        atr_period: Number($('vb-atr-period').value),
        risk_pct: Number($('vb-risk').value) / 100.0,
        fee: Number($('vb-fee').value) / 100.0,
        slippage: Number($('vb-slip').value) / 100.0,
        allow_shorts: false,
        starting_balance: vds.starting_balance
      };
    }
    if (isOrbInstrument()) {
      var ds = state.inst.default_settings || {};
      return {
        strategy: 'orb',
        band_candle_minutes: Number($('orb-band').value), band_candles: 2,
        stop_mode: $('orb-stop-mode').value, stop_atr: Number($('orb-stop-atr').value),
        atr_period: Number($('orb-atr').value), exit_mode: $('orb-exit').value,
        max_band_atr: Number($('orb-max-band').value),
        risk_pct: Number($('orb-risk').value) / 100.0,
        slippage: Number($('orb-slip').value) / 100.0,
        starting_balance: ds.starting_balance, leverage: ds.leverage || 1,
        leverage_max: ds.leverage_max || 1
      };
    }
    var mode = $('stop-mode').value;
    var rawStop = Number($('stop-value').value);
    var idxFixed = (state.index && state.index.fixed) || {};
    return {
      entry_ma: Number($('entry-ma').value), exit_ma: Number($('exit-ma').value),
      entry_type: $('entry-type') ? $('entry-type').value : 'breakout',
      breakout: Number($('breakout').value),
      slope_lb: Number($('slope-lb').value),
      atr_period: Number($('atr-period').value),
      stop_mode: mode,
      stop_value: mode === 'pct' ? rawStop / 100.0 : rawStop,
      take_profit_r: $('take-profit-r') ? Number($('take-profit-r').value) : 0,
      risk_pct: Number($('risk').value) / 100.0,
      fee: Number($('fee').value) / 100.0,
      slippage: Number($('slip').value) / 100.0,
      volume_gate: $('volume-gate') ? $('volume-gate').value === 'on' : (state.strategyId === 'trend-volume-gated'),
      volume_lookback: Number($('volume-lookback').value),
      volume_factor: Number($('volume-factor').value),
      volume_direction: $('volume-direction').value === 'on',
      allow_shorts: $('allow-shorts') ? $('allow-shorts').value === 'on' : false,
      starting_balance: state.inst.default_settings.starting_balance
    };
  }

  function fillForm(settings) {
    var engine = strategyEngine();
    if (engine === 'buy-hold' || engine === 'daytrade') {
      if ($('trend-settings')) { $('trend-settings').classList.add('hidden'); }
      if ($('orb-settings')) { $('orb-settings').classList.add('hidden'); }
      updateStrategyUi();
      return;
    }
    if (engine === 'pinbar') {
      var pd = strategyDefaults();
      var pv = function (k, fallback) { return settings[k] != null ? settings[k] : (pd[k] != null ? pd[k] : fallback); };
      $('pb-pivot').value = pv('pivot_n', 3);
      $('pb-wick').value = pv('wick_ratio', 2.0);
      $('pb-trend-ma').value = pv('trend_ma', 20);
      $('pb-exit-ma').value = pv('exit_ma', 20);
      $('pb-stop-atr').value = pv('stop_atr', 0.25);
      $('pb-atr-period').value = pv('atr_period', 14);
      $('pb-shorts').value = (settings.allow_shorts != null ? settings.allow_shorts : true) ? 'on' : 'off';
      $('pb-risk').value = +((pv('risk_pct', 0.01)) * 100).toFixed(4);
      $('pb-fee').value = +((pv('fee', 0.001)) * 100).toFixed(4);
      $('pb-slip').value = +((pv('slippage', 0.000155)) * 100).toFixed(4);
      updateStrategyUi();
      return;
    }
    if (engine === 'fifty-ema-breakout') {
      var fd = strategyDefaults();
      var fv = function (k, fallback) { return settings[k] != null ? settings[k] : (fd[k] != null ? fd[k] : fallback); };
      $('fe-fresh').value = fv('fresh_breakout', true) ? 'on' : 'off';
      $('fe-pullback-n').value = fv('pullback_n', 2);
      $('fe-pullback-test').value = fv('pullback_test', 'either');
      $('fe-stop-mode').value = fd.stop_mode || 'pullback_low';
      $('fe-exit-mode').value = fd.exit_mode || 'ema_break';
      $('fe-risk').value = +((fv('risk_pct', 0.01)) * 100).toFixed(4);
      $('fe-fee').value = +((fv('fee', 0.001)) * 100).toFixed(4);
      $('fe-slip').value = +((fv('slippage', 0.000155)) * 100).toFixed(4);
      updateStrategyUi();
      return;
    }
    if (engine === 'volume-breakout') {
      var vd = strategyDefaults();
      var vs = function (k, fallback) { return settings[k] != null ? settings[k] : (vd[k] != null ? vd[k] : fallback); };
      $('vb-breakout').value = vs('breakout', 55);
      $('vb-exit-ma').value = vs('exit_ma', 20);
      $('vb-volume-lookback').value = vs('volume_lookback', 20);
      $('vb-volume-factor').value = vs('volume_factor', 1.5);
      $('vb-stop-atr').value = settings.stop_value != null ? settings.stop_value : vs('stop_atr', 1.5);
      $('vb-atr-period').value = vs('atr_period', 14);
      $('vb-risk').value = +((vs('risk_pct', 0.01)) * 100).toFixed(4);
      $('vb-fee').value = +((vs('fee', 0.001)) * 100).toFixed(4);
      $('vb-slip').value = +((vs('slippage', 0.000155)) * 100).toFixed(4);
      updateStrategyUi();
      return;
    }
    if (engine === 'orb') {
      $('trend-settings').classList.add('hidden');
      $('orb-settings').classList.remove('hidden');
      $('orb-band').value = String(settings.band_candle_minutes || 60);
      $('orb-stop-mode').value = settings.stop_mode || 'band';
      $('orb-stop-atr').value = settings.stop_atr || 1.5;
      $('orb-atr').value = settings.atr_period || 14;
      $('orb-exit').value = settings.exit_mode || 'day_close';
      $('orb-max-band').value = settings.max_band_atr || 6.0;
      $('orb-risk').value = +((settings.risk_pct || 0.01) * 100).toFixed(4);
      $('orb-slip').value = +((settings.slippage || 0.0005) * 100).toFixed(4);
      var on = $('orb-note');
      if (on && state.inst && state.inst.orb_note) { on.setAttribute('data-cost', state.inst.orb_note); }
      updateStrategyUi();
      return;
    }
    if ($('trend-settings')) { $('trend-settings').classList.remove('hidden'); }
    if ($('orb-settings')) { $('orb-settings').classList.add('hidden'); }
    var fixed = (state.index && state.index.fixed) || {};
    var sd = strategyDefaults();
    $('entry-ma').value = settings.entry_ma;
    $('exit-ma').value = settings.exit_ma;
    if ($('entry-type')) { $('entry-type').value = settings.entry_type === 'cross' ? 'cross' : 'breakout'; }
    if ($('take-profit-r')) { $('take-profit-r').value = settings.take_profit_r != null ? settings.take_profit_r : 0; }
    $('breakout').value = settings.breakout;
    $('slope-lb').value = settings.slope_lb != null ? settings.slope_lb : (sd.slope_lb != null ? sd.slope_lb : (fixed.slope_lb || 5));
    $('atr-period').value = settings.atr_period != null ? settings.atr_period : (sd.atr_period != null ? sd.atr_period : (fixed.atr_period || 14));
    $('stop-mode').value = settings.stop_mode;
    $('stop-value').value = settings.stop_mode === 'pct' ? +(settings.stop_value * 100).toFixed(4) : settings.stop_value;
    $('risk').value = +(settings.risk_pct * 100).toFixed(4);
    $('fee').value = +(settings.fee * 100).toFixed(4);
    $('slip').value = +(settings.slippage * 100).toFixed(4);
    if ($('volume-gate')) { $('volume-gate').value = ((settings.volume_gate != null ? settings.volume_gate : (sd.volume_gate != null ? sd.volume_gate : state.strategyId === 'trend-volume-gated')) ? 'on' : 'off'); }
    if ($('volume-lookback')) { $('volume-lookback').value = settings.volume_lookback != null ? settings.volume_lookback : (sd.volume_lookback != null ? sd.volume_lookback : 20); }
    if ($('volume-factor')) { $('volume-factor').value = settings.volume_factor != null ? settings.volume_factor : (sd.volume_factor != null ? sd.volume_factor : 1.2); }
    if ($('volume-direction')) { $('volume-direction').value = (settings.volume_direction != null ? settings.volume_direction : !!sd.volume_direction) ? 'on' : 'off'; }
    if ($('allow-shorts')) { $('allow-shorts').value = (settings.allow_shorts != null ? settings.allow_shorts : !!sd.allow_shorts) ? 'on' : 'off'; }
    var feeNote = $('fee-note');
    if (feeNote) {
      var inst = state.inst || {};
      var costs = inst.costs || {};
      var srcParts = [];
      if (inst.fee_label) srcParts.push('Fee model: ' + inst.fee_label + ' (' + (Number(costs.fee) * 100).toFixed(2) + '% taker / ' + (Number(costs.maker_fee) * 100).toFixed(2) + '% maker per fill).');
      if (inst.fee_source) srcParts.push('Source: ' + inst.fee_source + '.');
      srcParts.push('The fee matches the data venue of these candles.');
      feeNote.textContent = srcParts.join(' ');
    }
    updateStopUnit();
    updateStrategyUi();
  }

  function updateStopUnit() {
    var mode = $('stop-mode').value;
    var ap = $('atr-period') ? ($('atr-period').value || '14') : '14';
    $('stop-unit').textContent = mode === 'pct' ? '% of entry' : 'x ATR(' + ap + ')';
    $('stop-value').step = mode === 'pct' ? '0.1' : '0.1';
    $('stop-hint').textContent = mode === 'pct'
      ? 'Stop is this percent below the buy price. It never moves.'
      : 'Stop is this many ATR(' + ap + ') below the buy price. ATR is the normal size of a bar. It never moves.';
  }

  function rangeDates(inst) {
    return { min: inst.range.start_date, max: inst.range.end_date };
  }

  // Candles are loaded on demand: one file per symbol and timeframe.
  function csvNameFor(sid) {
    var meta = (state.index && state.index.series) ? state.index.series[sid] : null;
    if (!meta || meta.market !== 'crypto') { return null; }
    var mins = { '15m': 15, '1h': 60, '4h': 240, '1d': 1440 }[meta.tf];
    if (!mins || !meta.symbol) { return null; }
    return String(meta.symbol).replace('/', '') + '_' + mins + '.csv';
  }

  function attachCsvVolume(series, text) {
    var lines = String(text || '').trim().split(/\r?\n/);
    if (lines.length < 2) { return false; }
    var head = lines[0].split(',');
    var ti = head.indexOf('t'), vi = head.indexOf('v');
    if (ti < 0 || vi < 0) { return false; }
    var map = {};
    for (var i = 1; i < lines.length; i++) {
      var parts = lines[i].split(',');
      if (parts.length <= vi) { continue; }
      var t = Number(parts[ti]), v = Number(parts[vi]);
      if (isFinite(t) && isFinite(v)) { map[t] = Math.fround(v); }
    }
    var used = 0;
    (series.bars || []).forEach(function (b) {
      if (Object.prototype.hasOwnProperty.call(map, b.t)) { b.v = map[b.t]; used++; }
    });
    return used > 0;
  }

  // Page JSON files may omit volume to keep them small. For crypto series the
  // same history CSV is already on the page; load its volume lazily (rounded
  // to float32 like the packed JSON array) when a volume gate is used.
  function ensureVolume(sid) {
    var series = state.seriesData[sid];
    if (!series) { return Promise.resolve(null); }
    if ((series.bars || []).some(function (b) { return b.v != null; })) { return Promise.resolve(series); }
    state.volumeTried = state.volumeTried || {};
    state.volumeLoading = state.volumeLoading || {};
    if (state.volumeLoading[sid]) { return state.volumeLoading[sid]; }
    if (state.volumeTried[sid]) { return Promise.resolve(series); }
    var name = csvNameFor(sid);
    if (!name) { return Promise.resolve(series); }
    state.volumeTried[sid] = true;
    var p = fetch('data/backtest/' + name).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      return r.text();
    }).then(function (text) {
      attachCsvVolume(series, text);
      return series;
    }).catch(function () { return series; });
    state.volumeLoading[sid] = p;
    return p;
  }

  function ensureSeries(sid) {
    if (state.seriesData[sid]) { return Promise.resolve(state.seriesData[sid]); }
    if (state.loadingSeries && state.loadingSeries[sid]) { return state.loadingSeries[sid]; }
    state.loadingSeries = state.loadingSeries || {};
    var p = fetch('data/backtest/' + sid + '.json?v=1').then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status + ' for ' + sid); }
      return r.text();
    }).then(function (txt) {
      var doc = JSON.parse(txt);
      if (!doc || doc.key === undefined) { throw new Error('bad candle file for ' + sid); }
      state.seriesDocs[sid] = doc;
      state.seriesBytes = state.seriesBytes || {};
      state.seriesBytes[sid] = txt.length;
      state.seriesData[sid] = decodeSeries(doc);
      return state.seriesData[sid];
    });
    state.loadingSeries[sid] = p;
    return p;
  }

  function selectInstrument(id) {
    var inst = null, i;
    for (i = 0; i < state.index.instruments.length; i++) {
      if (state.index.instruments[i].id === id) { inst = state.index.instruments[i]; }
    }
    if (!inst) { return; }
    state.inst = inst;
    state.primary = 0;
    state.result = null;
    state.crosshair = null;
    state.searchResult = null;
    resetSearch();
    state.strategyId = defaultStrategyFor(inst);
    populateStrategies(state.strategyId);
    var rd = rangeDates(inst);
    $('start').min = rd.min; $('start').max = rd.max; $('start').value = rd.min;
    $('end').min = rd.min; $('end').max = rd.max; $('end').value = rd.max;
    fillForm(inst.default_settings);
    showWarnings();
    $('meta-line').textContent = inst.profile_label;
    setStatus('Loading candle data…');
    var need = inst.series.slice();
    Promise.all(need.map(ensureSeries)).then(function () {
      renderSymbolTabs();
      runBacktest(true);
    }).catch(function (err) {
      setStatus('Could not load the candle data: ' + err.message + '. Try Refresh.');
    });
  }

  function renderSymbolTabs() {
    var wrap = $('sym-tabs');
    wrap.textContent = '';
    if (state.inst.series.length < 2) { wrap.classList.add('hidden'); return; }
    wrap.classList.remove('hidden');
    state.inst.series.forEach(function (sid, i) {
      var b = el('button', 'tabbtn' + (i === state.primary ? ' active' : ''), state.index.series[sid].label);
      b.type = 'button';
      b.setAttribute('aria-pressed', i === state.primary ? 'true' : 'false');
      b.addEventListener('click', function () {
        state.primary = i; state.crosshair = null;
        renderSymbolTabs(); drawChart(); updateReadout();
      });
      wrap.appendChild(b);
    });
  }

  function setStatus(text) { $('status').textContent = text; }

  function runBacktest(silent) {
    if (!state.inst) { return; }
    showWarnings();
    var blocker = strategyBlocker();
    if (blocker) { setStatus(blocker); return; }
    var s = Math.floor(Date.parse($('start').value + 'T00:00:00Z') / 1000);
    var e = Math.floor(Date.parse($('end').value + 'T23:59:59Z') / 1000);
    if (!isFinite(s) || !isFinite(e) || e <= s) { setStatus('Pick a start date before the end date.'); return; }
    var settings;
    try { settings = isOrbInstrument() ? normaliseOrbParams(settingsFromForm()) : normaliseParams(settingsFromForm()); }
    catch (err) { setStatus(err.message); return; }
    var series = state.inst.series.map(function (sid) { return state.seriesData[sid]; });
    if (series.some(function (x) { return !x; })) { return; }
    if (!isOrbInstrument() && (settings.volume_gate || settings.strategy === 'volume-breakout')) {
      var needVol = state.inst.series.filter(function (sid) {
        var x = state.seriesData[sid];
        return x && x.bars && !x.bars.some(function (b) { return b.v != null; }) &&
          csvNameFor(sid) && !(state.volumeTried && state.volumeTried[sid]);
      });
      if (needVol.length) {
        Promise.all(needVol.map(ensureVolume)).then(function () { runBacktest(silent); });
        return;
      }
    }
    state.settings = settings;
    var res;
    try { res = isOrbInstrument() ? simulateOrb(series, settings, s, e) : simulate(series, settings, s, e); }
    catch (err) { setStatus('Backtest failed: ' + err.message); return; }
    state.result = res;
    state.view = null;
    state.crosshair = null;
    state.showAllTrades = false;
    renderResult(res, settings);
    if (!silent) { $('results').scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  }

  function renderResult(res, settings) {
    var st = res.stats;
    var inst = state.inst;
    setStatus(st.bars_in_range ? '' : 'No candles in those dates. Pick a wider range.');
    $('results').classList.toggle('hidden', !st.bars_in_range);
    if (!st.bars_in_range) { return; }

    // Venue, range and costs
    var venueParts = [];
    inst.series.forEach(function (sid) {
      var m = state.index.series[sid];
      venueParts.push(m.symbol + ': ' + m.venue + ', ' + m.tf + ' candles');
    });
    var firstBar = st.first_bar_t;
    var lastBar = st.last_bar_t;
    var rangeNotes = [];
    inst.series.forEach(function (sid) {
      var rn = state.index.series[sid].range_note;
      if (rn && rangeNotes.indexOf(rn) < 0) { rangeNotes.push(rn); }
    });
    $('meta-line').textContent = venueParts.join('; ') + '. ' + (rangeNotes.length ? rangeNotes.join(' ') + ' ' : '') +
      'Trading dates ' + isoDay(firstBar) + ' to ' + isoDay(lastBar) +
      ' (' + st.bars_in_range + ' candles in range). Prices rounded: ' +
      inst.series.map(function (sid) { return state.index.series[sid].symbol + ' ' + state.index.series[sid].dec + ' dp'; }).join(', ') + '.';

    renderStats(res);

    // Chart
    var doc = state.seriesDocs[inst.series[state.primary]];
    state.view = { i0: 0, i1: doc.n - 1 };
    $('chart').dataset.sym = state.index.series[inst.series[state.primary]].label;
    drawChart();
    updateReadout();

    renderTrades(res);
    renderBiggest(res);
    renderCompare();
    updateLoadNote();
  }

  function statCard(label, value, sub, cls) {
    var d = el('div', 'stat');
    d.appendChild(el('span', 'label', label));
    var b = el('b', cls || '', value);
    d.appendChild(b);
    if (sub) { d.appendChild(el('span', 'stat-sub', sub)); }
    return d;
  }

  function renderStats(res) {
    var st = res.stats;
    var box = $('stats');
    box.textContent = '';
    var more = $('stats-more');
    if (more) { more.textContent = ''; }
    var bh = st.buy_hold_pct;
    var spanDays = Math.max(1, (st.last_bar_t - st.first_bar_t) / 86400);
    box.appendChild(statCard('Total return after fees', fmtPct(st.total_return_pct), 'final ' + fmtMoney(st.final_equity), pnlClass(st.total_return_pct)));
    box.appendChild(statCard('Win rate', st.win_rate_pct === null ? 'n/a' : st.win_rate_pct.toFixed(1) + '%', null));
    box.appendChild(statCard('Profit factor', st.profit_factor === null ? 'n/a' : st.profit_factor.toFixed(2), 'gross win / gross loss'));
    box.appendChild(statCard('Worst drawdown', '-' + st.max_drawdown_pct.toFixed(2) + '%', 'peak to low'));
    box.appendChild(statCard('Trades', String(st.trades), st.wins + ' wins, ' + st.losses + ' losses'));
    box.appendChild(statCard('Longest losing streak', String(st.longest_losing_streak == null ? 'n/a' : st.longest_losing_streak),
      'losing trades in a row', (st.longest_losing_streak || 0) >= 5 ? 'down' : ''));
    box.appendChild(statCard('Avg win vs avg loss', st.avg_win == null || st.avg_loss == null
      ? 'n/a' : fmtMoney(st.avg_win) + ' vs ' + fmtMoney(st.avg_loss),
      st.avg_win_loss_ratio == null ? 'average win / average loss n/a' :
        'ratio ' + st.avg_win_loss_ratio.toFixed(2) + 'x' + (st.avg_win_loss_ratio >= 1 ? ' (wins cover losses)' : ' (wins do not cover losses)'),
      st.avg_win_loss_ratio == null ? '' : (st.avg_win_loss_ratio >= 1 ? 'up' : 'down')));
    box.appendChild(statCard('Worst losing days', String(st.worst_losing_days == null ? 'n/a' : st.worst_losing_days),
      'losing days in a row (UTC exit days)', (st.worst_losing_days || 0) >= 3 ? 'down' : ''));
    if (more) {
      more.appendChild(statCard('Trades a day', (st.trades / spanDays).toFixed(2), 'over ' + Math.round(spanDays) + ' days'));
      more.appendChild(statCard('Buy and hold', fmtPct(bh), 'same dates, fees once', pnlClass(bh === null ? 0 : bh)));
      more.appendChild(statCard('Fees paid', fmtMoney(st.fees_paid), null));
      more.appendChild(statCard('Time in market', st.exposure_pct.toFixed(0) + '%', 'CAGR ' + fmtPct(st.cagr_pct)));
    }
    var note = el('p', 'small muted stats-note');
    if (res.params && res.params.strategy === 'orb') {
      note.textContent = 'Start ' + fmtMoney(res.params.starting_balance) + ' total (' +
        fmtMoney(res.params.per_pair_balance || res.params.starting_balance) + ' per pair, each pair its own wallet) · ' +
        'cost = fixed spread estimate per pair (FX ask = bid + spread, not real quote history) + ' +
        (res.params.slippage * 100).toFixed(2) + '% slippage per fill · no taker fee · risk ' +
        (res.params.risk_pct * 100).toFixed(2) + '% of the pair wallet to the stop (size follows stop distance, 1x cap) · ' +
        'one trade per pair per day; no re-entry after a stop · 25% kill switch not simulated.';
    } else {
      var instFee = state.inst || {};
      note.textContent = 'Start ' + fmtMoney(res.params.starting_balance) + ' per bot · fee ' +
        (res.params.fee * 100).toFixed(2) + '% and slippage ' + (res.params.slippage * 100).toFixed(2) +
        '% on every fill' + (instFee.fee_label ? ' (' + instFee.fee_label + ')' : '') +
        ' · entry fills at the next candle\u2019s open after the signal candle · risk ' +
        (res.params.risk_pct * 100).toFixed(2) + '% of equity per trade (cap 1%) · ' +
        (res.params.allow_shorts ? 'trend shorts ON (mirror rule; borrow cost 0.03% of short notional per day, a paper assumption) · ' : 'long only · ') +
        (instFee.fee_source ? 'fee source: ' + instFee.fee_source + ' · ' : '') +
        'the 25% drawdown kill switch is not simulated.';
    }
    (more || box).appendChild(note);
    // Result fee honesty line: name the venue fee model, the candle venue, and
    // flag a custom fee instead of hiding a venue mismatch.
    var feeLine = document.createElement('p');
    feeLine.id = 'result-fee-line';
    feeLine.className = 'small muted result-fee-line';
    if (res.params && res.params.strategy === 'orb') {
      feeLine.textContent = 'Fee used in this result: no taker fee. Cost is the fixed spread estimate per pair plus ' +
        (res.params.slippage * 100).toFixed(2) + '% slippage per fill; the spread is not real quote history.';
    } else {
      var fi = state.inst || {};
      var usedFee = Number(res.params.fee || 0);
      var venueFee = fi.costs && fi.costs.fee != null ? Number(fi.costs.fee) : null;
      var firstSeries = inst.series && inst.series.length ? state.index.series[inst.series[0]] : null;
      var candleVenue = firstSeries && firstSeries.venue ? firstSeries.venue : 'candle data venue not listed';
      var modelText = fi.fee_label ? fi.fee_label : 'no venue fee model set for this instrument';
      var differs = venueFee !== null && Math.abs(usedFee - venueFee) > 1e-12;
      feeLine.textContent = 'Fee used in this result: ' + (usedFee * 100).toFixed(2) +
        '% taker on each fill (entry and exit). Candle venue: ' + candleVenue + '. Venue fee model: ' + modelText + '.' +
        (venueFee === null ? '' : ' Venue taker fee: ' + (venueFee * 100).toFixed(2) + '%.') +
        (differs
          ? ' This is a CUSTOM fee, not the venue fee for these candles: the result is a what-if with your fee-field value.'
          : ' This fee is the venue fee for these candles.');
    }
    (more || box).appendChild(feeLine);
    if (st.skips) {
      var parts = [];
      Object.keys(st.skips).forEach(function (k) { if (st.skips[k] > 0) { parts.push(k + ' ' + st.skips[k]); } });
      var skipNote = el('p', 'small muted stats-note');
      skipNote.textContent = 'Days skipped (' + st.days_considered + ' days considered; ' + (st.skipped_total || 0) +
        ' skips): ' + (parts.length ? parts.join(', ') : 'none') + '.';
      (more || box).appendChild(skipNote);
    }
  }

  // ---------------- chart ----------------
  function setupCanvas(cv, cssH) {
    var rect = cv.getBoundingClientRect();
    var w = Math.max(200, Math.floor(rect.width || cv.parentNode.clientWidth || 320));
    var dpr = global.devicePixelRatio || 1;
    cv.width = Math.floor(w * dpr);
    cv.height = Math.floor(cssH * dpr);
    cv.style.height = cssH + 'px';
    var ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx: ctx, w: w, h: cssH };
  }

  function visibleBars() {
    var inst = state.inst, sid = inst.series[state.primary];
    var data = state.seriesData[sid];
    var v = state.view;
    var i0 = Math.max(0, Math.floor(v.i0)), i1 = Math.min(data.bars.length - 1, Math.ceil(v.i1));
    return { data: data, i0: i0, i1: i1, sid: sid };
  }

  function drawChart() {
    if (!state.result || !state.view || !state.inst) { return; }
    var vb = visibleBars();
    var bars = vb.data.bars;
    var i0 = vb.i0, i1 = vb.i1, n = i1 - i0 + 1;
    var c = setupCanvas($('chart'), 330);
    var ctx = c.ctx, W = c.w, H = c.h;
    var padR = 8, padT = 22, padB = 20, padL = 6;
    var plotL = padL, plotR = W - padR, plotW = plotR - plotL;
    var priceT = padT, priceB = H - padB, priceH = priceB - priceT;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#0f151c';
    ctx.fillRect(0, 0, W, H);

    var ma = state.result.ma[vb.data.key];
    var lo = Infinity, hi = -Infinity, i, b;
    for (i = i0; i <= i1; i++) {
      b = bars[i];
      if (b.l < lo) { lo = b.l; }
      if (b.h > hi) { hi = b.h; }
    }
    var trades = state.result.trades.filter(function (t) { return t.symbol === vb.data.key; });
    var stopLo = Infinity, stopHi = -Infinity;
    trades.forEach(function (t) {
      var a = Math.max(t.entry_i, i0), z = Math.min(t.exit_i, i1);
      if (z < i0 || a > i1) { return; }
      if (t.stop < stopLo) { stopLo = t.stop; }
      if (t.exit_price < stopLo) { stopLo = t.exit_price; }
      if (t.entry_price > stopHi) { stopHi = t.entry_price; }
      if (t.exit_price > stopHi) { stopHi = t.exit_price; }
    });
    if (stopLo < lo) { lo = stopLo; }
    if (stopHi > hi) { hi = stopHi; }
    if (!isFinite(lo) || !isFinite(hi) || hi <= lo) { hi = lo + 1; }
    var pad = (hi - lo) * 0.06;
    lo -= pad; hi += pad;
    var xOf = function (i2) { return plotL + ((i2 - i0) + 0.5) / n * plotW; };
    var yOf = function (p) { return priceB - (p - lo) / (hi - lo) * priceH; };
    var dec = state.index.series[vb.sid].dec;
    var pLabels = function (p) { return p.toFixed(Math.min(dec, 6)); };

    // horizontal grid + price labels
    ctx.strokeStyle = COL.grid;
    ctx.fillStyle = COL.muted;
    ctx.lineWidth = 1;
    ctx.font = '10px system-ui, sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    var priceLabels = [];
    for (i = 0; i <= 3; i++) {
      var yy = priceT + priceH * i / 3;
      var pv = hi - (hi - lo) * i / 3;
      ctx.beginPath(); ctx.moveTo(plotL, yy + 0.5); ctx.lineTo(plotR, yy + 0.5); ctx.stroke();
      priceLabels.push({ yy: yy, text: pLabels(pv) });
    }
    // date labels
    ctx.textAlign = 'left'; ctx.textBaseline = 'bottom';
    ctx.fillText(isoDay(bars[i0].t), plotL + 2, H - 4);
    ctx.textAlign = 'center';
    ctx.fillText(isoDay(bars[Math.floor((i0 + i1) / 2)].t), plotL + plotW / 2, H - 4);
    ctx.textAlign = 'right';
    ctx.fillText(isoDay(bars[i1].t), plotR - 2, H - 4);

    // candles: step up when the window is dense so each bar gets >= 2px
    var step = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(plotW / 2.2))));
    var bw = Math.max(1, Math.min(11, (plotW / n) * step * 0.66));
    for (i = i0; i <= i1; i += step) {
      b = bars[i];
      var x = xOf(i);
      var up = b.c >= b.o;
      ctx.strokeStyle = up ? COL.up : COL.down;
      ctx.fillStyle = up ? COL.up : COL.down;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x + 0.5 - 0.5, yOf(b.h)); ctx.lineTo(x + 0.5 - 0.5, yOf(b.l)); ctx.stroke();
      var yO = yOf(b.o), yC = yOf(b.c);
      var top = Math.min(yO, yC), hgt = Math.max(1, Math.abs(yC - yO));
      ctx.fillRect(x - bw / 2, top, bw, hgt);
    }

    // moving averages
    function drawMa(arr, color) {
      if (!arr) { return; }
      ctx.strokeStyle = color; ctx.lineWidth = 1.3;
      ctx.beginPath();
      var started = false;
      for (i = i0; i <= i1; i++) {
        var v = arr[i];
        if (v === null || v === undefined) { started = false; continue; }
        var px = xOf(i), py = yOf(v);
        if (!started) { ctx.moveTo(px, py); started = true; } else { ctx.lineTo(px, py); }
      }
      ctx.stroke();
    }
    drawMa(ma.fast, COL.fast);
    drawMa(ma.slow, COL.slow);

    // stop lines and trade markers
    ctx.lineWidth = 1.4;
    trades.forEach(function (t) {
      if (t.exit_i < i0 || t.entry_i > i1) { return; }
      var a = Math.max(t.entry_i, i0), z = Math.min(t.exit_i, i1);
      var xa = xOf(a), xz = xOf(z), ys = yOf(t.stop);
      ctx.save();
      ctx.strokeStyle = COL.stop; ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(xa, ys); ctx.lineTo(xz, ys); ctx.stroke();
      ctx.restore();
      if (t.entry_i >= i0 && t.entry_i <= i1) {
        // green triangle under the buy price
        var xe = xOf(t.entry_i), ye = yOf(t.entry_price) + 8;
        ctx.fillStyle = COL.entry;
        ctx.beginPath(); ctx.moveTo(xe, ye); ctx.lineTo(xe - 4.5, ye + 8); ctx.lineTo(xe + 4.5, ye + 8); ctx.closePath(); ctx.fill();
      }
      if (t.exit_i >= i0 && t.exit_i <= i1) {
        // orange triangle above the sell price
        var xx = xOf(t.exit_i), yx = yOf(t.exit_price) - 8;
        ctx.fillStyle = COL.exit;
        ctx.beginPath(); ctx.moveTo(xx, yx); ctx.lineTo(xx - 4.5, yx - 8); ctx.lineTo(xx + 4.5, yx - 8); ctx.closePath(); ctx.fill();
      }
    });

    // price labels on top of the candles, with a dark backing so they stay readable
    ctx.font = '10px system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'right';
    priceLabels.forEach(function (pl) {
      var ty = Math.max(8, pl.yy - 8);
      var tw = ctx.measureText(pl.text).width;
      ctx.fillStyle = 'rgba(15,21,24,0.82)';
      ctx.fillRect(plotR - tw - 6, ty - 6, tw + 8, 12);
      ctx.fillStyle = COL.muted;
      ctx.fillText(pl.text, plotR - 2, ty);
    });

    // legend line at top (left side, short so it never meets the price labels)
    ctx.font = '10px system-ui, sans-serif';
    ctx.textBaseline = 'top';
    ctx.textAlign = 'left';
    if (state.settings && state.settings.strategy === 'orb') {
      ctx.fillStyle = COL.fast; ctx.fillText('ORB ' + state.settings.band_candle_minutes + 'm band', plotL + 2, 4);
    } else if (state.settings && state.settings.strategy === 'volume-breakout') {
      ctx.fillStyle = COL.fast; ctx.fillText('Vol ' + state.settings.volume_factor + 'x avg' + state.settings.volume_lookback, plotL + 2, 4);
      ctx.fillStyle = COL.slow; ctx.fillText('MA' + state.settings.exit_ma, plotL + 78, 4);
    } else {
      ctx.fillStyle = COL.fast; ctx.fillText('MA' + state.settings.entry_ma, plotL + 2, 4);
      ctx.fillStyle = COL.slow; ctx.fillText('MA' + state.settings.exit_ma, plotL + 46, 4);
    }
    ctx.fillStyle = COL.entry; ctx.fillText('▲ buy', plotL + 92, 4);
    ctx.fillStyle = COL.exit; ctx.fillText('▼ sell', plotL + 124, 4);
    ctx.fillStyle = COL.stop; ctx.fillText('stop', plotL + 158, 4);

    // crosshair
    if (state.crosshair !== null && state.crosshair >= i0 && state.crosshair <= i1) {
      var cx = xOf(state.crosshair);
      ctx.save();
      ctx.strokeStyle = 'rgba(230,237,243,0.45)'; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(cx, priceT); ctx.lineTo(cx, priceB); ctx.stroke();
      ctx.restore();
    }

    state.chartGeom = { plotL: plotL, plotW: plotW, i0: i0, i1: i1, n: n };

    // equity curve under the price chart, same view
    drawEquity(vb);
  }

  function drawEquity(vb) {
    var c = setupCanvas($('eq'), 110);
    var ctx = c.ctx, W = c.w, H = c.h;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#0f151c'; ctx.fillRect(0, 0, W, H);
    var bars = vb.data.bars;
    var t0 = bars[vb.i0].t, t1 = bars[vb.i1].t;
    var curve = state.result.curve;
    // curve value at or before each visible bar time
    var pts = [], j = 0;
    var k = 0;
    // binary search first curve point with t >= t0; then carry last value before it
    var loI = 0, hiI = curve.length - 1, first = curve.length;
    while (loI <= hiI) {
      var mid = (loI + hiI) >> 1;
      if (curve[mid][0] >= t0) { first = mid; hiI = mid - 1; } else { loI = mid + 1; }
    }
    var startEq = state.result.params.starting_balance;
    if (first > 0) { startEq = curve[first - 1][1]; }
    k = first;
    for (var i = vb.i0; i <= vb.i1; i += 1) {
      var bt = bars[i].t;
      while (k < curve.length && curve[k][0] <= bt) { startEq = curve[k][1]; k++; }
      pts.push([bt, startEq]);
    }
    var lo = startEq, hi = startEq;
    pts.forEach(function (p) { if (p[1] < lo) { lo = p[1]; } if (p[1] > hi) { hi = p[1]; } });
    var base = state.result.params.starting_balance;
    lo = Math.min(lo, base); hi = Math.max(hi, base);
    if (hi <= lo) { hi = lo + 1; }
    var pad = (hi - lo) * 0.1; lo -= pad; hi += pad;
    var padT = 16, padB = 6, padL = 6, padR = 8;
    var yOf = function (v) { return H - padB - (v - lo) / (hi - lo) * (H - padT - padB); };
    var xOf = function (t) { return padL + (t - t0) / Math.max(1, t1 - t0) * (W - padR - padL); };
    ctx.strokeStyle = COL.grid; ctx.lineWidth = 1;
    ctx.save(); ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(padL, yOf(base)); ctx.lineTo(W - padR, yOf(base)); ctx.stroke();
    ctx.restore();
    if (pts.length > 1) {
      // downsample to at most 2 points per pixel
      var stride = Math.max(1, Math.ceil(pts.length / (W * 2)));
      ctx.strokeStyle = state.result.stats.total_return_pct >= 0 ? COL.up : COL.down;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      for (var q = 0; q < pts.length; q += stride) {
        var px = xOf(pts[q][0]), py = yOf(pts[q][1]);
        if (q === 0) { ctx.moveTo(px, py); } else { ctx.lineTo(px, py); }
      }
      ctx.lineTo(xOf(pts[pts.length - 1][0]), yOf(pts[pts.length - 1][1]));
      ctx.stroke();
    }
    ctx.font = '10px system-ui, sans-serif';
    ctx.fillStyle = COL.muted; ctx.textBaseline = 'top'; ctx.textAlign = 'left';
    ctx.fillText('Equity (start ' + fmtMoney(base) + ')', padL + 2, 3);
    ctx.textAlign = 'right';
    ctx.fillText(fmtMoney(pts.length ? pts[pts.length - 1][1] : base), W - padR - 2, 3);
  }

  function updateReadout() {
    if (!state.result || !state.view) { return; }
    var vb = visibleBars();
    var bars = vb.data.bars;
    var out = $('readout');
    if (state.crosshair !== null && state.crosshair >= 0 && state.crosshair < bars.length) {
      var b = bars[state.crosshair];
      out.textContent = isoDayTime(b.t) + '  O ' + fmtPrice(b.o) + '  H ' + fmtPrice(b.h) + '  L ' + fmtPrice(b.l) + '  C ' + fmtPrice(b.c);
    } else {
      out.textContent = 'Drag to pan · pinch or + / − to zoom · tap for a price';
    }
  }

  function clampView(v) {
    var doc = state.seriesDocs[state.inst.series[state.primary]];
    var n = doc.n;
    var span = v.i1 - v.i0;
    var minSpan = Math.min(10, n - 1);
    if (span < minSpan) {
      var mid = (v.i0 + v.i1) / 2;
      v.i0 = mid - minSpan / 2; v.i1 = mid + minSpan / 2;
    } else if (span > n - 1) {
      v.i0 = 0; v.i1 = n - 1;
    }
    if (v.i0 < 0) { v.i1 -= v.i0; v.i0 = 0; }
    if (v.i1 > n - 1) { v.i0 -= (v.i1 - (n - 1)); v.i1 = n - 1; }
    if (v.i0 < 0) { v.i0 = 0; }
    return v;
  }

  function zoomBy(factor, centerFrac) {
    if (!state.view) { return; }
    var v = state.view;
    var span = v.i1 - v.i0;
    var mid = v.i0 + span * (centerFrac === undefined ? 0.5 : centerFrac);
    var newSpan = span * factor;
    state.view = clampView({ i0: mid - newSpan * (mid - v.i0) / span, i1: mid + newSpan * (v.i1 - mid) / span });
    drawChart(); updateReadout();
  }

  function installChartGestures() {
    var cv = $('chart');
    var pointers = {};
    var drag = null;
    var pinch = null;

    function count() { return Object.keys(pointers).length; }
    function dist() {
      var ks = Object.keys(pointers);
      var a = pointers[ks[0]], b = pointers[ks[1]];
      return Math.hypot(a.x - b.x, a.y - b.y);
    }
    function midX() {
      var ks = Object.keys(pointers);
      return (pointers[ks[0]].x + pointers[ks[1]].x) / 2;
    }
    function localX(ev) {
      var r = cv.getBoundingClientRect();
      return ev.clientX - r.left;
    }
    cv.addEventListener('pointerdown', function (ev) {
      if (!state.view) { return; }
      cv.setPointerCapture(ev.pointerId);
      pointers[ev.pointerId] = { x: ev.clientX, y: ev.clientY };
      if (count() === 1) {
        drag = { x0: localX(ev), moved: false, view: { i0: state.view.i0, i1: state.view.i1 } };
        pinch = null;
      } else if (count() === 2) {
        drag = null;
        pinch = { d0: dist(), view: { i0: state.view.i0, i1: state.view.i1 } };
      }
    });
    cv.addEventListener('pointermove', function (ev) {
      if (!pointers[ev.pointerId] || !state.view) { return; }
      pointers[ev.pointerId] = { x: ev.clientX, y: ev.clientY };
      var g = state.chartGeom;
      if (count() === 2 && pinch && pinch.d0 > 0) {
        var d = dist();
        if (d > 0) {
          var factor = pinch.d0 / d; // fingers apart -> smaller span -> zoom in
          var frac = Math.min(1, Math.max(0, (midX() - cv.getBoundingClientRect().left - g.plotL) / g.plotW));
          var span0 = pinch.view.i1 - pinch.view.i0;
          var mid0 = pinch.view.i0 + span0 * frac;
          var newSpan = span0 * factor;
          state.view = clampView({ i0: mid0 - newSpan * frac, i1: mid0 + newSpan * (1 - frac) });
          drawChart(); updateReadout();
        }
      } else if (drag && g) {
        var dx = localX(ev) - drag.x0;
        if (Math.abs(dx) > 5) { drag.moved = true; }
        if (drag.moved) {
          var span = drag.view.i1 - drag.view.i0;
          var shift = -dx / Math.max(1, g.plotW) * span;
          state.view = clampView({ i0: drag.view.i0 + shift, i1: drag.view.i1 + shift });
          drawChart(); updateReadout();
        }
      }
    });
    function end(ev) {
      if (!pointers[ev.pointerId]) { return; }
      var wasSingle = count() === 1;
      delete pointers[ev.pointerId];
      if (wasSingle && drag && !drag.moved && state.view) {
        // tap: show the price of that candle
        var g = state.chartGeom;
        var x = localX(ev);
        if (g && x >= g.plotL && x <= g.plotL + g.plotW) {
          var idx = Math.floor(g.i0 + (x - g.plotL) / g.plotW * g.n);
          var doc = state.seriesDocs[state.inst.series[state.primary]];
          state.crosshair = Math.min(doc.n - 1, Math.max(0, idx));
          drawChart(); updateReadout();
        }
      }
      drag = null; pinch = null;
      if (count() === 1) {
        var ks = Object.keys(pointers);
        drag = { x0: localX({ clientX: pointers[ks[0]].x }), moved: true, view: { i0: state.view.i0, i1: state.view.i1 } };
      }
    }
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', end);
    cv.addEventListener('wheel', function (ev) {
      if (!state.view) { return; }
      ev.preventDefault();
      var r = cv.getBoundingClientRect(), g = state.chartGeom;
      var frac = g ? Math.min(1, Math.max(0, (ev.clientX - r.left - g.plotL) / g.plotW)) : 0.5;
      zoomBy(ev.deltaY < 0 ? 0.8 : 1.25, frac);
    }, { passive: false });
  }

  // ---------------- lists ----------------
  function exitTag(kind) {
    if (kind === 'stop') { return ['buy', 'STOP HIT']; }
    if (kind === 'stop_gap') { return ['err', 'STOP GAP']; }
    if (kind === 'trend_break' || kind === 'ema_break') { return ['sell', 'TREND BREAK']; }
    if (kind === 'target' || kind === 'take_profit') { return ['info', 'TARGET']; }
    if (kind === 'max_hold') { return ['info', 'MAX HOLD']; }
    if (kind === 'pinbar_exit') { return ['sell', 'PINBAR EXIT']; }
    if (kind === 'day_close') { return ['info', 'DAY CLOSE']; }
    return ['info', 'END OF DATA'];
  }

  function renderTrades(res) {
    var box = $('trades');
    box.textContent = '';
    var count = $('trade-count');
    count.textContent = res.trades.length + ' closed trade' + (res.trades.length === 1 ? '' : 's') + ' (exact list for these dates and settings)';
    if (!res.trades.length) {
      box.appendChild(el('div', 'empty', 'No trades: the buy tests never passed on these dates with these settings.'));
      return;
    }
    var trades = state.showAllTrades ? res.trades : res.trades.slice(0, 20);
    trades.forEach(function (t, n) {
      var card = el('div', 'trade ' + (t.pnl > 0 ? 'win' : (t.pnl < 0 ? 'loss' : '')));
      var head = el('div', 'trade-head');
      var left = el('span', 'trade-pair');
      left.textContent = '#' + (n + 1) + ' ' + t.label;
      head.appendChild(left);
      head.appendChild(el('span', 'trade-pnl ' + pnlClass(t.pnl), fmtSignedMoney(t.pnl) + ' (' + fmtPct(t.pnl_pct) + ')'));
      card.appendChild(head);
      var line1 = el('div', 'trade-line');
      var openWord = t.side === 'short' ? 'Sold ' : 'Bought ';
      var closeWord = t.side === 'short' ? 'bought back ' : 'sold ';
      line1.textContent = openWord + fmtPrice(t.entry_price) + ' on ' + isoDayTime(t.entry_t) + ' · ' + closeWord +
        fmtPrice(t.exit_price) + ' on ' + isoDayTime(t.exit_t) + ' (' + t.bars + ' candles held) · fees ' + fmtMoney(t.fees) +
        (t.borrow ? ' · borrow ' + fmtMoney(t.borrow) : '');
      card.appendChild(line1);
      var tagWrap = el('div', 'trade-line');
      var tg = exitTag(t.exit_kind);
      var tag = el('span', 'tag ' + tg[0], tg[1]);
      tagWrap.appendChild(tag);
      tagWrap.appendChild(el('span', 'muted', ' hard stop at ' + fmtPrice(t.stop)));
      card.appendChild(tagWrap);
      card.appendChild(el('p', 'reason', (t.side === 'short' ? 'Why it shorted: ' : 'Why it bought: ') + t.entry_reason));
      card.appendChild(el('p', 'reason', (t.side === 'short' ? 'Why it covered: ' : 'Why it sold: ') + t.exit_reason));
      box.appendChild(card);
    });
    if (!state.showAllTrades && res.trades.length > 20) {
      var showBtn = el('button', 'btn show-all', 'Show all ' + res.trades.length + ' trades');
      showBtn.type = 'button';
      showBtn.id = 'trades-show-all';
      showBtn.addEventListener('click', function () {
        state.showAllTrades = true;
        renderTrades(state.result);
      });
      box.appendChild(showBtn);
    }
  }

  function renderBiggest(res) {
    var box = $('biggest');
    box.textContent = '';
    var st = res.stats;
    function group(title, items, cls) {
      var h = el('div', 'big-head', title);
      box.appendChild(h);
      if (!items.length) { box.appendChild(el('div', 'small muted big-none', 'None yet.')); return; }
      items.forEach(function (t) {
        var row = el('div', 'big-row');
        var l = el('div', 'big-left');
        l.appendChild(el('b', null, t.label + ' ' + shortDay(t.entry_t) + ' → ' + shortDay(t.exit_t)));
        l.appendChild(el('span', 'small muted', fmtPrice(t.entry_price) + ' → ' + fmtPrice(t.exit_price)));
        row.appendChild(l);
        row.appendChild(el('b', 'trade-pnl ' + cls, fmtSignedMoney(t.pnl) + ' (' + fmtPct(t.pnl_pct) + ')'));
        box.appendChild(row);
      });
    }
    group('Biggest wins', st.biggest_wins, 'up');
    group('Biggest losses', st.biggest_losses, 'down');
  }

  function addToCompare() {
    if (!state.result || !state.settings) { return; }
    if (state.compare.length >= 3) {
      $('compare-note').textContent = 'Compare is full (3 settings). Remove one first.';
      return;
    }
    var s = state.settings;
    var sig = JSON.stringify([s.entry_ma, s.exit_ma, s.breakout, s.stop_mode, s.stop_value, s.risk_pct, s.fee, s.slippage, !!s.allow_shorts]);
    for (var i = 0; i < state.compare.length; i++) {
      if (state.compare[i].sig === sig) { $('compare-note').textContent = 'That setting is already in compare.'; return; }
    }
    var labels = ['A', 'B', 'C'];
    state.compare.push({ sig: sig, tag: labels[state.compare.length], settings: s, result: state.result,
                         instId: state.inst.id, start: $('start').value, end: $('end').value });
    $('compare-note').textContent = '';
    renderCompare();
  }

  function renderCompare() {
    var wrap = $('compare-wrap');
    var box = $('compare');
    box.textContent = '';
    if (!state.compare.length) { wrap.classList.add('hidden'); return; }
    wrap.classList.remove('hidden');
    var table = el('table', 'cmp');
    var thead = el('thead');
    var hr = el('tr');
    hr.appendChild(el('th', null, 'Metric'));
    state.compare.forEach(function (c, idx) {
      var th = el('th');
      th.appendChild(el('div', 'cmp-tag', c.tag));
      var rm = el('button', 'cmp-rm', '✕');
      rm.type = 'button'; rm.setAttribute('aria-label', 'Remove setting ' + c.tag);
      rm.addEventListener('click', function () { state.compare.splice(idx, 1); relabelCompare(); renderCompare(); });
      th.appendChild(rm);
      hr.appendChild(th);
    });
    thead.appendChild(hr);
    table.appendChild(thead);
    var tbody = el('tbody');
    function row(label, fn, cls) {
      var tr = el('tr');
      var td0 = el('td', 'cmp-label', label);
      tr.appendChild(td0);
      state.compare.forEach(function (c) {
        var td = el('td', cls || '', fn(c));
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    }
    function stopText(s) { return s.stop_mode === 'pct' ? (s.stop_value * 100).toFixed(2) + '%' : s.stop_value + ' x ATR'; }
    row('Instrument', function (c) { return c.instId; }, 'small');
    row('Dates', function (c) { return c.start + ' → ' + c.end; }, 'small');
    row('Fast avg (bars)', function (c) { return String(c.settings.entry_ma); });
    row('Slow avg (bars)', function (c) { return String(c.settings.exit_ma); });
    row('Entry lookback', function (c) { return String(c.settings.breakout); });
    row('Stop', function (c) { return stopText(c.settings); }, 'small');
    row('Risk per trade', function (c) { return (c.settings.risk_pct * 100).toFixed(2) + '%'; });
    row('Fee / slippage', function (c) { return (c.settings.fee * 100).toFixed(2) + '% / ' + (c.settings.slippage * 100).toFixed(2) + '%'; }, 'small');
    row('Trades', function (c) { return String(c.result.stats.trades); }, 'num');
    row('Trades a day', function (c) {
      var s2 = c.result.stats;
      var dd = Math.max(1, (s2.last_bar_t - s2.first_bar_t) / 86400);
      return (s2.trades / dd).toFixed(2);
    }, 'num');
    row('Win rate', function (c) { return c.result.stats.win_rate_pct === null ? 'n/a' : c.result.stats.win_rate_pct.toFixed(1) + '%'; }, 'num');
    row('Total return', function (c) { return fmtPct(c.result.stats.total_return_pct); }, 'num');
    row('Max drawdown', function (c) { return '-' + c.result.stats.max_drawdown_pct.toFixed(1) + '%'; }, 'num');
    row('Fees paid', function (c) { return fmtMoney(c.result.stats.fees_paid); }, 'num');
    row('Profit factor', function (c) { return c.result.stats.profit_factor === null ? 'n/a' : c.result.stats.profit_factor.toFixed(2); }, 'num');
    row('Longest losing streak', function (c) { return c.result.stats.longest_losing_streak == null ? 'n/a' : String(c.result.stats.longest_losing_streak); }, 'num');
    row('Avg win vs avg loss', function (c) {
      var s3 = c.result.stats;
      if (s3.avg_win == null || s3.avg_loss == null) { return 'n/a'; }
      return fmtMoney(s3.avg_win) + ' vs ' + fmtMoney(s3.avg_loss) + (s3.avg_win_loss_ratio == null ? '' : ' (' + s3.avg_win_loss_ratio.toFixed(2) + 'x)');
    }, 'num');
    row('Worst losing days', function (c) { return c.result.stats.worst_losing_days == null ? 'n/a' : String(c.result.stats.worst_losing_days); }, 'num');
    row('Buy and hold', function (c) { return fmtPct(c.result.stats.buy_hold_pct); }, 'num');
    row('Final equity', function (c) { return fmtMoney(c.result.stats.final_equity); }, 'num');
    if (state.compare.length > 1) {
      row('Return vs A', function (c) {
        var base = state.compare[0].result.stats.total_return_pct;
        var d = c.result.stats.total_return_pct - base;
        return (d > 0 ? '+' : '') + d.toFixed(2) + ' pts';
      }, 'num');
    }
    table.appendChild(tbody);
    box.appendChild(table);
    var note = el('p', 'small muted');
    note.textContent = 'A and B differ by one setting? Then the gap is about that setting. Many settings tried on the same dates make the best one look better than it is.';
    box.appendChild(note);
  }

  function relabelCompare() {
    var labels = ['A', 'B', 'C'];
    state.compare.forEach(function (c, i) { c.tag = labels[i]; });
  }

  function updateLoadNote() {
    var note = $('load-note');
    if (!note || !state.inst) { return; }
    var pageBytes = 0;
    if (global.performance && global.performance.getEntriesByType) {
      global.performance.getEntriesByType('resource').forEach(function (r) {
        var n = r.name || '';
        if (n.indexOf('/data/backtest/') >= 0) { return; }
        if (n.indexOf('backtest') >= 0 || n.indexOf('style.css') >= 0) {
          pageBytes += r.transferSize || r.encodedBodySize || 0;
        }
      });
      try { pageBytes += (global.performance.getEntriesByType('navigation')[0] || {}).transferSize || 0; } catch (e) { /* older browsers */ }
    }
    var dataBytes = 0, files = 0;
    state.inst.series.forEach(function (sid) {
      dataBytes += (state.seriesBytes || {})[sid] || 0;
      files++;
    });
    var picked = state.inst.series.map(function (sid) { return state.index.series[sid].label + ' ' + (state.seriesBytes[sid] / 1024).toFixed(0) + ' KB'; }).join(', ');
    note.textContent = 'Size: page ' + (pageBytes / 1024).toFixed(0) + ' KB (HTML, CSS, script, index) plus candle data ' +
      (dataBytes / 1024).toFixed(0) + ' KB for ' + files + ' symbol file' + (files === 1 ? '' : 's') + ' (' + picked +
      '), loaded on demand. Shown on the wire here: this browser\'s own count.';
  }

  // ---------------- Strategy Finder (server-side search) ----------------
  var FINDER_WORKFLOW = 'strategy-finder.yml';
  var FINDER_RAW = 'https://raw.githubusercontent.com/' + SEND_REPO + '/main/';
  function finderKey(seriesId, funds, level) {
    var lv = Agg ? Agg.normalise(level) : (Finder ? Finder.levelId(level) : 'balanced');
    return String(seriesId || '').replace(/[^a-z0-9-]/gi, '-') + '__' + Math.round(Number(funds) || 0) + '__' + lv;
  }
  function finderFmtPct(v, d) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return (v > 0 ? '+' : '') + Number(v).toFixed(d === undefined ? 2 : d) + '%';
  }
  function finderFmtNum(v, d) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return Number(v).toFixed(d === undefined ? 2 : d);
  }
  function finderLevelInfo(level, maxLev) {
    if (Agg) { return Agg.apply(level, { max_leverage: maxLev || 5 }); }
    return Finder ? Finder.aggressiveness(level, { leverage_max: maxLev || 5 }) : { label: 'Balanced', summary: '' };
  }
  function finderFetchJson(path, rawPath) {
    function get(url) {
      return fetch(url + (url.indexOf('?') >= 0 ? '&' : '?') + 't=' + Date.now(), { cache: 'no-store' })
        .then(function (r) { if (!r.ok) { return null; } return r.json(); }).catch(function () { return null; });
    }
    return get(path).then(function (v) {
      if (v) { return v; }
      if (rawPath) { return get(FINDER_RAW + rawPath); }
      return null;
    });
  }
  function finderEls() {
    return { series: $('finder-series'), funds: $('finder-funds'), level: $('finder-level'),
      note: $('finder-level-note'), run: $('finder-run'), progress: $('finder-progress'), result: $('finder-result') };
  }
  function finderUpdateLevelNote() {
    var e = finderEls();
    if (!e.note || !e.level) { return; }
    var info = finderLevelInfo(e.level.value, 5);
    e.note.textContent = 'Sets money risk and drawdown pause only: ' + info.summary +
      '. The pass test is identical at every level, so Aggressive never lets a losing rule through.';
  }
  function finderLoadCache(key) {
    try {
      var raw = global.localStorage.getItem('paperbot_finder_result_' + key);
      if (raw) { return JSON.parse(raw); }
    } catch (err) { /* private mode */ }
    return null;
  }
  function finderSaveCache(key, res) {
    try { global.localStorage.setItem('paperbot_finder_result_' + key, JSON.stringify(res)); } catch (err) { /* too big or private */ }
  }
  function finderStopPoll() {
    if (state.finder && state.finder.timer) { clearTimeout(state.finder.timer); state.finder.timer = null; }
    if (state.finder && state.finder.tick) { clearInterval(state.finder.tick); state.finder.tick = null; }
  }
  function finderSetProgress(text, cls) {
    var p = $('finder-progress');
    if (!p) { return; }
    p.textContent = text || '';
    p.className = 'finder-progress' + (cls ? ' ' + cls : '');
  }
  function finderMetric(label, value, cls) {
    var d = el('div');
    d.appendChild(el('span', 'muted', label + ' '));
    d.appendChild(el('b', cls || '', value));
    return d;
  }
  function finderSettingsNode(exact) {
    var box = el('div', 'finder-exact');
    box.appendChild(el('b', null, 'Exact settings'));
    (exact || []).forEach(function (x) {
      box.appendChild(el('span', null, x.label + ': ' + x.value));
    });
    return box;
  }
  function finderSendRun(res, row) {
    return {
      market: res.request.market, timeframe: res.request.timeframe,
      strategy: row.strategy_id === 'orb' ? 'orb' : (row.strategy_id === 'daytrade' ? 'daytrade' : 'trend'),
      isOrb: row.strategy_id === 'orb', symbols: [res.request.symbol],
      instrumentId: res.request.series_id, profile: ''
    };
  }
  function finderFillBacktest(row, res) {
    var sid = res.request.series_id;
    if (row.strategy_id === 'daytrade') {
      finderSetProgress('Day trade settings are shown above. The interactive backtest form runs trend or ORB rules, not day trading.', 'finder-warn');
      var dtFold = $('daytrade-fold'); if (dtFold) { dtFold.open = true; }
      return;
    }
    var inst = null;
    if (state.index && state.index.instruments) {
      state.index.instruments.forEach(function (x) {
        if (!inst && (x.series || []).indexOf(sid) >= 0) { inst = x; }
      });
    }
    if (!inst) { finderSetProgress('This series has no matching backtest form asset.', 'finder-error'); return; }
    function apply() {
      state.strategyId = row.strategy_id === 'orb' ? 'orb'
        : (row.strategy_id === 'trend-volume-gated' ? 'trend-volume-gated' : 'trend-breakout');
      if (!strategyById(state.strategyId) && row.strategy_id === 'trend-volume-gated') { state.strategyId = 'trend-breakout'; }
      populateStrategies(state.strategyId);
      try { fillForm(row.settings); } catch (err) { finderSetProgress('Could not fill the form: ' + err.message, 'finder-error'); return; }
      if ($('more-settings')) { $('more-settings').open = true; }
      showWarnings();
      finderSetProgress(row.strategy_name + ' put in the backtest form below. Press Run backtest to see the full result. No live bot was changed.', 'finder-ok');
      try { $('run').scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (err2) { /* older browsers */ }
    }
    if (state.inst && state.inst.id === inst.id) { apply(); return; }
    selectInstrument(inst.id);
    ensureSeries(sid).then(function () { apply(); }).catch(function () { apply(); });
  }
  function renderFinderResult(res) {
    var box = $('finder-result');
    if (!box) { return; }
    box.classList.remove('hidden');
    box.textContent = '';
    if (!res) { return; }
    var req = res.request || {};
    var title = res.title || ('Winning strategies for ' + (req.asset || req.series_id || 'this asset') + ' with $' + Number(req.funds || 0).toLocaleString('en-US'));
    box.appendChild(el('h2', null, title));
    var fees = res.fees || {};
    var feeText = (fees.fee_label || 'venue fee') + (fees.fee_pct != null ? ' (' + finderFmtNum(fees.fee_pct, 2) + '% taker' : '') +
      (fees.maker_fee_pct != null ? ', ' + finderFmtNum(fees.maker_fee_pct, 2) + '% maker' : '') +
      (fees.fee_pct != null ? ')' : '') + ', slippage ' + finderFmtNum(Number(fees.slippage_pct || 0), 3) + '% per fill';
    var dates = res.dates || {};
    var meta = el('p', 'small muted finder-meta');
    meta.textContent = 'Fees used: ' + feeText + '. Dates tested: Tune ' + (dates.tune || '') +
      '; Prove ' + (dates.prove || '') + '; Unseen ' + (dates.unseen || '') +
      '. Buy and hold is on the same unseen dates. Past results do not promise future profit. Paper only.';
    box.appendChild(meta);

    var winners = res.winners || [];
    if (winners.length) {
      box.appendChild(el('p', 'small finder-ok', winners.length + ' winning strateg' + (winners.length === 1 ? 'y' : 'ies') +
        ' passed every slice and the holdout. Ranked by unseen-slice return, then profit factor, then drawdown, then trades.'));
      winners.forEach(function (row) {
        var card = el('article', 'finder-row');
        var head = el('div', 'finder-row-head');
        head.appendChild(el('b', null, row.strategy_name));
        head.appendChild(el('span', 'small muted', (row.timeframe || req.timeframe || '') + (req.asset ? ' · ' + req.asset : '')));
        card.appendChild(head);
        card.appendChild(finderSettingsNode(row.exact_settings));
        var metrics = el('div', 'finder-metrics');
        metrics.appendChild(finderMetric('Return after fees on unseen dates', finderFmtPct(row.unseen_return_pct), pnlClass(row.unseen_return_pct)));
        metrics.appendChild(finderMetric('Win rate', row.win_rate_pct == null ? 'n/a' : finderFmtNum(row.win_rate_pct, 1) + '%'));
        metrics.appendChild(finderMetric('Profit factor', finderFmtNum(row.profit_factor)));
        metrics.appendChild(finderMetric('Worst drawdown', '-' + finderFmtNum(row.max_drawdown_pct, 1) + '%'));
        metrics.appendChild(finderMetric('Trades', String(row.trades)));
        metrics.appendChild(finderMetric('Buy and hold', finderFmtPct(row.buy_hold_pct), pnlClass(row.buy_hold_pct)));
        card.appendChild(metrics);
        var info = row.aggressiveness || finderLevelInfo(req.level, 5);
        var lvl = el('p', 'finder-level', 'Aggressiveness: ' + (row.risk_summary || info.summary || row.level_label || ''));
        card.appendChild(lvl);
        var actions = el('div', 'finder-actions');
        var sendBtn = el('button', 'btn send-bot', 'Send to a bot');
        sendBtn.type = 'button';
        sendBtn.setAttribute('aria-label', 'Send ' + row.strategy_name + ' settings for ' + (req.asset || '') + ' to a live paper bot');
        sendBtn.addEventListener('click', function () {
          openSendToBot(row.settings, {
            run: finderSendRun(res, row),
            sourceLabel: 'Strategy Finder: ' + row.strategy_name + ' on ' + (req.asset || ''),
            searchSummary: 'Strategy Finder result: unseen return after fees ' + finderFmtPct(row.unseen_return_pct) +
              ', profit factor ' + finderFmtNum(row.profit_factor) + ', worst drawdown ' + finderFmtNum(row.max_drawdown_pct, 1) +
              '%, ' + row.trades + ' trades. Level ' + (row.risk_summary || info.summary) + '.',
            verdict: 'strategy-finder'
          });
        });
        actions.appendChild(sendBtn);
        var fillBtn = el('button', 'btn use-settings', 'Fill backtest');
        fillBtn.type = 'button';
        fillBtn.setAttribute('aria-label', 'Fill the backtest form with ' + row.strategy_name);
        fillBtn.addEventListener('click', function () { finderFillBacktest(row, res); });
        actions.appendChild(fillBtn);
        card.appendChild(actions);
        box.appendChild(card);
      });
    } else {
      box.appendChild(el('p', 'verdict', 'No strategy passed on unseen data for this asset: ' + (req.asset || 'this asset') + '.'));
      var failed = res.failed_best || [];
      if (failed.length) {
        box.appendChild(el('p', 'small muted', 'Best ' + failed.length + ' with the slice that failed and why:'));
        failed.forEach(function (row) {
          var card = el('div', 'finder-best');
          card.appendChild(el('b', null, row.strategy_name + ' · ' + (row.timeframe || req.timeframe || '')));
          card.appendChild(el('span', 'small', 'Failed at ' + (row.failed_slice || 'a slice') + ': ' + (row.reason || 'failed the gate')));
          card.appendChild(finderSettingsNode(row.exact_settings));
          var m = el('div', 'finder-metrics');
          m.appendChild(finderMetric('Unseen return', finderFmtPct(row.unseen_return_pct), pnlClass(row.unseen_return_pct)));
          m.appendChild(finderMetric('Trades', String(row.trades)));
          m.appendChild(finderMetric('Profit factor', finderFmtNum(row.profit_factor)));
          m.appendChild(finderMetric('Worst drawdown', '-' + finderFmtNum(row.max_drawdown_pct, 1) + '%'));
          card.appendChild(m);
          box.appendChild(card);
        });
      }
    }
    box.appendChild(el('p', 'finder-note', res.disclaimer || 'Past results do not promise future profit. Paper only.'));
    if (res.note) { box.appendChild(el('p', 'finder-note', res.note)); }
  }
  function finderDone(key, res, message) {
    finderStopPoll();
    finderSaveCache(key, res);
    renderFinderResult(res);
    finderSetProgress(message || ('Done. ' + ((res.winners || []).length ? ((res.winners || []).length + ' winning strategies found.') : 'No strategy passed on unseen data for this asset.')), (res.winners || []).length ? 'finder-ok' : 'finder-warn');
  }
  function finderPoll(key, started) {
    if (!state.finder || state.finder.key !== key) { return; }
    var elapsed = Math.max(0, Math.round((Date.now() - started) / 1000));
    var elapsedText = Math.floor(elapsed / 60) + ':' + String(elapsed % 60).padStart(2, '0');
    Promise.all([
      finderFetchJson('data/finder/progress/' + key + '.json', 'docs/data/finder/progress/' + key + '.json'),
      finderFetchJson('data/finder/results/' + key + '.json', 'docs/data/finder/results/' + key + '.json')
    ]).then(function (both) {
      if (!state.finder || state.finder.key !== key) { return; }
      var prog = both[0], res = both[1];
      if (res) { finderDone(key, res, 'Done. ' + ((res.winners || []).length ? ((res.winners || []).length + ' winning strategies found.') : 'No strategy passed on unseen data for this asset.')); return; }
      var msg = (prog && prog.message) ? prog.message : 'Running, about 2 minutes. Searching settings on the server.';
      finderSetProgress(msg + ' Elapsed ' + elapsedText + '. The search runs on GitHub Actions, not in this phone browser.');
      if (elapsed > 15 * 60) {
        finderStopPoll();
        finderSetProgress('The server search is still running or did not finish. Try again in a minute, or pick a slower timeframe.', 'finder-error');
        return;
      }
      state.finder.timer = setTimeout(function () { finderPoll(key, started); }, 3000);
    });
  }
  function finderTrigger(key, seriesId, funds, level) {
    var token = sendToken();
    if (!token) {
      finderSetProgress(Send ? Send.MISSING_TOKEN_MESSAGE : 'Save the GitHub token on the dashboard first.', 'finder-error');
      return;
    }
    var url = 'https://api.github.com/repos/' + SEND_REPO + '/actions/workflows/' + FINDER_WORKFLOW + '/dispatches';
    finderSetProgress('Starting the server search on GitHub Actions. Running, about 2 minutes.');
    fetch(url, {
      method: 'POST', cache: 'no-store', headers: ghSendHeaders(token),
      body: JSON.stringify({ ref: SEND_BRANCH, inputs: { series: seriesId, funds: String(funds), level: level, request_id: key } })
    }).then(function (r) {
      if (r.status === 204 || r.status === 200) {
        var started = Date.now();
        state.finder.started = started;
        finderPoll(key, started);
        return;
      }
      return r.text().then(function (txt) {
        var msg = 'Could not start the server search (HTTP ' + r.status + ').';
        if (r.status === 401) { msg += ' GitHub rejected the token (401).'; }
        else if (r.status === 403) { msg += ' GitHub refused the request (403). Check the token has Actions access.'; }
        else if (r.status === 404) { msg += ' The ' + FINDER_WORKFLOW + ' workflow was not found on main yet.'; }
        if (txt) { msg += ' ' + txt.slice(0, 180); }
        finderSetProgress(msg, 'finder-error');
      });
    }).catch(function (err) {
      finderSetProgress('Could not start the server search: ' + (err && err.message ? err.message : 'network error') + '.', 'finder-error');
    });
  }
  function finderRun() {
    var e = finderEls();
    if (!e.series || !e.funds || !e.level || !e.run) { return; }
    if (!$('finder-series').value) { finderSetProgress('Pick one asset first.', 'finder-error'); return; }
    var funds = Number(e.funds.value);
    if (!isFinite(funds) || funds < 10) { finderSetProgress('Enter starting money of at least $10.', 'finder-error'); return; }
    var seriesId = e.series.value;
    var level = (Agg ? Agg.normalise(e.level.value) : Finder.levelId(e.level.value));
    var key = finderKey(seriesId, funds, level);
    finderStopPoll();
    state.finder = { key: key, seriesId: seriesId, funds: funds, level: level, timer: null, started: 0 };
    renderFinderResult(null);
    var box = $('finder-result'); if (box) { box.classList.add('hidden'); }
    var cached = finderLoadCache(key);
    if (cached && cached.title) {
      finderDone(key, cached, 'Loaded the saved result for this asset, money and level.');
      return;
    }
    finderSetProgress('Checking for a saved result...');
    finderFetchJson('data/finder/results/' + key + '.json', 'docs/data/finder/results/' + key + '.json').then(function (saved) {
      if (!state.finder || state.finder.key !== key) { return; }
      if (saved) { finderDone(key, saved, 'Loaded the saved result for this asset, money and level.'); return; }
      finderTrigger(key, seriesId, funds, level);
    });
  }
  function initFinder(idx) {
    var e = finderEls();
    if (!e.series || !idx || !idx.series) { return; }
    var marketOrder = [['crypto', 'Crypto'], ['stock', 'Stocks'], ['forex', 'Forex']];
    var tfOrder = ['15m', '1h', '4h', '1d'];
    var keys = Object.keys(idx.series);
    function sortKey(id) {
      var m = idx.series[id];
      var mi = marketOrder.map(function (x) { return x[0]; }).indexOf(m.market);
      var ti = tfOrder.indexOf(m.tf);
      return (mi < 0 ? 9 : mi) * 100 + (ti < 0 ? 9 : ti) * 10 + (m.label || id);
    }
    keys.sort(function (a, b) { return String(sortKey(a)).localeCompare(String(sortKey(b))); });
    e.series.textContent = '';
    marketOrder.forEach(function (g) {
      var items = keys.filter(function (id) { return idx.series[id].market === g[0]; });
      if (!items.length) { return; }
      var og = el('optgroup');
      og.label = g[1];
      items.forEach(function (id) {
        var m = idx.series[id];
        var o = el('option', null, (m.label || m.symbol || id) + ' \u00b7 ' + m.tf + (m.symbol && m.label !== m.symbol ? ' (' + m.symbol + ')' : ''));
        o.value = id;
        og.appendChild(o);
      });
      e.series.appendChild(og);
    });
    var others = keys.filter(function (id) { return !marketOrder.some(function (g) { return g[0] === idx.series[id].market; }); });
    if (others.length) {
      var og2 = el('optgroup'); og2.label = 'Other';
      others.forEach(function (id) {
        var m = idx.series[id];
        var o = el('option', null, (m.label || m.symbol || id) + ' \u00b7 ' + m.tf); o.value = id; og2.appendChild(o);
      });
      e.series.appendChild(og2);
    }
    var hint = $('finder-series-hint');
    if (hint) { hint.textContent = keys.length + ' series from the backtest data, grouped by market and timeframe.'; }
    if (idx.costs && idx.costs.starting_balance && e.funds) { e.funds.value = String(idx.costs.starting_balance); }
    finderUpdateLevelNote();
    e.level.addEventListener('change', finderUpdateLevelNote);
    e.series.addEventListener('change', function () {
      var m = idx.series[e.series.value];
      if (hint && m) {
        hint.textContent = (m.venue || '') + ' · ' + (m.start_utc || '').slice(0, 10) + ' to ' + (m.end_utc || '').slice(0, 10) +
          (m.range_note ? ' · ' + m.range_note : '');
      }
    });
    e.run.addEventListener('click', finderRun);
    var m0 = idx.series[e.series.value];
    if (hint && m0) {
      hint.textContent = (m0.venue || '') + ' · ' + (m0.start_utc || '').slice(0, 10) + ' to ' + (m0.end_utc || '').slice(0, 10) +
        (m0.range_note ? ' · ' + m0.range_note : '');
    }
  }

  // ---------------- best settings search ----------------
  function resetSearch() {
    ['search-card', 'search-verdict', 'search-detail', 'search-split', 'search-fields', 'search-note', 'search-status', 'search-table'].forEach(function (id) {
      var e = $(id);
      if (!e) { return; }
      if (id === 'search-card') { e.classList.add('hidden'); }
      else if (id === 'search-table') { e.textContent = ''; }
      else { e.textContent = ''; }
    });
  }

  function useSearchSettings(row) {
    fillForm(row.settings);
    if ($('more-settings')) { $('more-settings').open = true; }
    showWarnings();
    $('search-status').textContent = row.label + ' put in the form above. Press Run backtest to see the full result. No live bot was changed.';
    try { $('run').scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) { /* older browsers */ }
  }

  function currentSearchSummary() {
    var res = state.searchResult;
    if (!res) { return ''; }
    var bits = [];
    if (res.verdict && res.verdict.text) { bits.push(res.verdict.text); }
    bits.push('(' + (res.tried != null ? res.tried : '?') + ' settings tried, ' + ((res.periods || []).length) + ' unseen periods).');
    return bits.join(' ');
  }

  // ---------------- send settings to a live paper bot ----------------
  function sendToken() {
    try {
      var t = global.localStorage.getItem(Send ? Send.TOKEN_KEY : 'paperbot_github_token');
      return t && t.trim() ? t.trim() : '';
    } catch (e) { return ''; }
  }
  function b64encodeUtf8(text) {
    var bytes = new TextEncoder().encode(String(text));
    var bin = '';
    for (var i = 0; i < bytes.length; i++) { bin += String.fromCharCode(bytes[i]); }
    return btoa(bin);
  }
  function b64decodeUtf8(b64) {
    var bin = atob(String(b64).replace(/\s/g, ''));
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) { bytes[i] = bin.charCodeAt(i); }
    return new TextDecoder().decode(bytes);
  }
  function ghSendHeaders(token) {
    return { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json', 'Content-Type': 'application/json' };
  }
  function ghSendError(status, text) {
    if (status === 401) { return 'GitHub rejected the token (401). Save a valid GitHub token on the dashboard first.'; }
    if (status === 403) { return 'GitHub refused the write (403). Save a GitHub token with repo access on the dashboard first.'; }
    if (status === 404) { return 'GitHub could not find data/bots.json or the token cannot see the repo (404). Save a valid token on the dashboard first.'; }
    if (status === 409) { return 'The bot file changed while sending. Nothing was changed here; try again.'; }
    return 'GitHub error ' + status + (text ? ': ' + String(text).slice(0, 140) : '');
  }
  function readSendRegistry(token) {
    return fetch(SEND_REGISTRY_URL + '?ref=' + SEND_BRANCH + '&t=' + Date.now(), {
      cache: 'no-store', headers: ghSendHeaders(token)
    }).then(function (r) {
      if (!r.ok) { return r.text().then(function (t) { throw new Error(ghSendError(r.status, t)); }); }
      return r.json();
    }).then(function (j) {
      if (!j || !j.content) { throw new Error('GitHub did not return data/bots.json.'); }
      var doc = JSON.parse(b64decodeUtf8(j.content));
      if (!doc || !Array.isArray(doc.bots)) { throw new Error('data/bots.json has no bot list.'); }
      return { doc: doc, sha: j.sha };
    });
  }
  function writeSendRegistry(token, doc, sha, message) {
    var body = {
      message: message,
      content: b64encodeUtf8(JSON.stringify(doc, null, 2) + '\n'),
      branch: SEND_BRANCH
    };
    if (sha) { body.sha = sha; }
    return fetch(SEND_REGISTRY_URL, {
      method: 'PUT', cache: 'no-store', headers: ghSendHeaders(token), body: JSON.stringify(body)
    }).then(function (r) {
      if (!r.ok) { return r.text().then(function (t) { throw new Error(ghSendError(r.status, t)); }); }
      return r.json();
    });
  }
  function setSendResult(text, cls) {
    var e = $('send-result');
    if (!e) { return; }
    e.textContent = text || '';
    e.className = 'small send-result' + (cls ? ' ' + cls : '');
  }
  function sendShow(id, show) {
    var e = $(id);
    if (e) { e.classList.toggle('hidden', !show); }
  }
  function botMetaText(b) {
    var syms = (b.symbols || []).join(', ') || 'no symbol';
    return b.market + ' \u00b7 ' + syms + ' \u00b7 ' + b.timeframe + ' \u00b7 profile ' + b.profile + ' \u00b7 ' + (b.enabled ? 'Enabled' : 'Disabled');
  }
  function renderSendBots(list) {
    var box = $('send-bots');
    box.textContent = '';
    list.forEach(function (b) {
      var lab = el('label', 'send-bot-row' + (b.enabled ? '' : ' disabled'));
      var radio = document.createElement('input');
      radio.type = 'radio';
      radio.name = 'send-bot';
      radio.value = b.id;
      radio.addEventListener('change', function () {
        if (!state.send) { return; }
        state.send.selectedId = b.id;
        $('send-continue').disabled = false;
      });
      var info = el('span', 'send-bot-info');
      info.appendChild(el('strong', null, b.name));
      info.appendChild(el('span', 'small muted', botMetaText(b)));
      lab.appendChild(radio);
      lab.appendChild(info);
      box.appendChild(lab);
    });
  }

  function openSendToBot(settings, opts) {
    opts = opts || {};
    var card = $('send-card');
    if (!card || !state.inst) { return; }
    card.classList.remove('hidden');
    sendShow('send-pick', true);
    sendShow('send-confirm', false);
    setSendResult('');
    $('send-continue').disabled = true;
    $('send-back').disabled = false;
    $('send-write').disabled = false;
    $('send-bots').textContent = '';
    $('send-note').textContent = '';
    var run = opts.run || (Send ? Send.runInfoFromInstrument(state.inst) : null);
    state.send = {
      req: ++sendReqSeq, settings: settings, opts: opts, run: run,
      isOrb: !!(run && run.isOrb), selectedId: null, selectedBot: null,
      eligible: [], dashboardBots: [], registry: null, plan: null
    };
    $('send-source').textContent = 'From: ' + (opts.sourceLabel || 'backtest settings') + '. This changes a live paper bot. It is a paper account only. No real money.';
    try { card.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { /* older browsers */ }
    if (!Send) {
      sendShow('send-pick', false);
      setSendResult('Send to a bot is not loaded. Reload the page.', 'bad');
      return;
    }
    var token = sendToken();
    if (!token) {
      sendShow('send-pick', false);
      setSendResult(Send.MISSING_TOKEN_MESSAGE, 'bad');
      return;
    }
    var req = state.send.req;
    $('send-note').textContent = 'Loading your bots\u2026';
    fetch('data/dashboard.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      return r.json();
    }).then(function (d) {
      if (!state.send || state.send.req !== req) { return; }
      var bots = (d && d.bots) || [];
      var elig = Send.eligibleBots(bots, run);
      state.send.dashboardBots = bots;
      state.send.eligible = elig;
      renderSendBots(elig);
      if (!elig.length) {
        $('send-note').textContent = 'No bot matches this run (' + run.market + ', ' + run.timeframe + ', ' + (run.isOrb ? 'ORB' : 'trend') + ' rules). Only matching trend or ORB bots are offered; day-trade bots and crypto-day-median are never offered.';
      } else {
        $('send-note').textContent = 'Pick a bot to change. Only ' + (run.isOrb ? 'ORB' : 'trend') + ' bots on ' + run.market + ' ' + run.timeframe + ' are offered. Disabled bots are shown with their status.';
      }
    }).catch(function (err) {
      if (!state.send || state.send.req !== req) { return; }
      setSendResult('Could not load the bot list: ' + err.message, 'bad');
    });
  }

  function sendContinue() {
    var s = state.send;
    if (!s || !s.selectedId) { return; }
    var chosen = s.eligible.filter(function (b) { return b.id === s.selectedId; })[0];
    if (!chosen) { return; }
    var token = sendToken();
    if (!token) { setSendResult(Send.MISSING_TOKEN_MESSAGE, 'bad'); return; }
    var req = s.req;
    $('send-continue').disabled = true;
    $('send-write').disabled = true;
    setSendResult('Checking the bot file on GitHub\u2026');
    readSendRegistry(token).then(function (reg) {
      if (!state.send || state.send.req !== req) { return; }
      var dashBot = s.dashboardBots.filter(function (b) { return b && b.id === chosen.id; })[0] || chosen;
      var regBot = (reg.doc.bots || []).filter(function (b) { return b && b.id === chosen.id; })[0];
      if (!regBot) { throw new Error(chosen.name + ' is not in data/bots.json.'); }
      var merged = Object.assign({}, dashBot, regBot);
      var plan = Send.planSend(merged, s.settings, {
        isOrb: s.isOrb, run: s.run,
        searchSummary: s.opts.searchSummary || '',
        verdict: s.opts.verdict || 'backtest'
      });
      s.registry = { doc: reg.doc, sha: reg.sha, regBot: regBot };
      s.plan = plan;
      s.selectedBot = chosen;
      if (!plan.ok) {
        setSendResult(plan.reason || 'These settings cannot be sent to this bot.', 'bad');
        sendShow('send-pick', true);
        sendShow('send-confirm', false);
        $('send-continue').disabled = false;
        return;
      }
      $('send-confirm-title').textContent = 'Send these settings to ' + chosen.name + '?';
      $('send-confirm-note').textContent = "This changes a live paper bot (" + chosen.name + "). It is a paper account only. No real money. The bot will use the new rule settings on its next run. Risk, fee mode and slippage stay at the bot's current values and never get looser.";
      var lines = Send.assignmentLines(plan);
      var text = 'Bot: ' + chosen.name + ' (' + chosen.id + ')\n' +
        'Market/timeframe: ' + chosen.market + ' ' + chosen.timeframe + '\n' +
        'Rules written to auto_tune.assigned:\n' + lines.map(function (l) { return '  ' + l; }).join('\n') + '\n' +
        'Plain meaning: ' + (plan.assignedText || plan.changedText);
      if (plan.costNotes.length) {
        text += "\n\nKept at the bot's current values:\n" + plan.costNotes.map(function (n) { return '  ' + n; }).join('\n');
      }
      $('send-confirm-settings').textContent = text;
      $('send-confirm-costs').textContent = plan.costNotes.length
        ? plan.costNotes.join(' ')
        : "Risk, fee mode and slippage stay at the bot's current values (never looser).";
      sendShow('send-pick', false);
      sendShow('send-confirm', true);
      $('send-write').disabled = false;
      setSendResult('');
      try { $('send-card').scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { /* older browsers */ }
    }).catch(function (err) {
      if (!state.send || state.send.req !== req) { return; }
      setSendResult('Could not prepare the send: ' + err.message, 'bad');
      $('send-continue').disabled = false;
      $('send-write').disabled = true;
    });
  }

  function sendWrite() {
    var s = state.send;
    if (!s || !s.plan || !s.plan.ok || !s.registry || !s.selectedBot) { return; }
    var token = sendToken();
    if (!token) { setSendResult(Send.MISSING_TOKEN_MESSAGE, 'bad'); return; }
    var req = s.req;
    var plan = s.plan;
    var chosen = s.selectedBot;
    $('send-write').disabled = true;
    $('send-back').disabled = true;
    var applied = Send.applyPlanToDoc(s.registry.doc, chosen.id, plan);
    if (!applied.ok) {
      setSendResult(applied.reason || 'This bot cannot be changed from the backtest page.', 'bad');
      $('send-write').disabled = false;
      $('send-back').disabled = false;
      return;
    }
    setSendResult('Writing to ' + chosen.name + '\u2026');
    writeSendRegistry(token, applied.doc, s.registry.sha, 'backtest: send rule settings to ' + chosen.id).then(function () {
      if (!state.send || state.send.req !== req) { return; }
      sendShow('send-pick', false);
      sendShow('send-confirm', false);
      var msg = 'Settings sent to ' + chosen.name + '. Changed fields: ' + (plan.changedText || 'none') + '.';
      if (plan.costNotes.length) { msg += ' ' + plan.costNotes.join(' '); }
      msg += ' The bot will use them on its next run.';
      setSendResult(msg, 'ok');
      $('send-back').disabled = false;
    }).catch(function (err) {
      if (!state.send || state.send.req !== req) { return; }
      setSendResult('Could not send settings: ' + err.message, 'bad');
      $('send-write').disabled = false;
      $('send-back').disabled = false;
    });
  }

  function searchMetricText(m) {
    if (!m) { return 'n/a'; }
    var pf = m.profit_factor === null || m.profit_factor === undefined ? 'n/a' : Number(m.profit_factor).toFixed(2);
    return 'Trades ' + m.trades + ' · Median trade ' + fmtPct(m.median_trade_pct) + ' · Profit factor ' + pf +
      ' · Worst stretch ' + fmtNum(m.max_drawdown_pct, 1) + '% · Total return ' + fmtPct(m.total_return_pct, 1);
  }

  function renderSearch(res) {
    var card = $('search-card');
    card.classList.remove('hidden');
    var sp = res.split;
    var trainPct = Math.round(sp.frac * 100);
    if (res.incomplete) {
      $('search-split').textContent = 'Partial progress only: ' + res.tried + ' of ' + res.cap +
        ' settings tried on the tune block before the browser time limit. No unseen periods were run.';
      var fieldsElP = $('search-fields');
      if (fieldsElP) {
        var variedP = (res.variedFields || []).map(function (f) { return f.label + ': ' + f.range; }).join('; ');
        var fixedP = (res.fixedFields || []).map(function (f) { return f.label + ' ' + f.value + ' (' + f.note + ')'; }).join(', ');
        fieldsElP.textContent = 'Fields searched jointly: ' + variedP + '. Held fixed at your values: ' + fixedP + '.';
      }
      var verdictP = $('search-verdict');
      verdictP.textContent = res.verdict.text;
      verdictP.className = 'verdict';
      $('search-detail').textContent = res.verdictDetail || 'No setting is offered and no unseen verdict is available from a partial run.';
      $('search-table').textContent = '';
      return;
    }
    var periods = res.periods || [];
    var slices = periods.filter(function (p) { return p.kind === 'walk_forward'; });
    var hold = periods.filter(function (p) { return p.kind === 'holdout'; })[0];
    var sliceRange = slices.length
      ? isoDay(slices[0].start) + ' to ' + isoDay(slices[slices.length - 1].end)
      : isoDay(sp.test.start) + ' to ' + isoDay(sp.test.end);
    $('search-split').textContent = 'Tune block (in sample): ' + isoDay(sp.train.start) + ' to ' + isoDay(sp.train.end) +
      ' (first ' + trainPct + '%). ' + res.tried + ' settings tried on the tune block within a compute budget of ' + res.cap +
      ' settings (fixed seed ' + (res.budget ? res.budget.seed : '') + '). ' + Math.max(0, res.rows.length - 1) +
      ' best candidates checked across ' + periods.length + ' unseen periods: ' + slices.length + ' walk-forward slices (' +
      sliceRange + ') plus the newest ' + (100 - trainPct) + '% holdout (' +
      isoDay((hold || sp.test).start) + ' to ' + isoDay((hold || sp.test).end) + ').';
    var fieldsEl = $('search-fields');
    if (fieldsEl) {
      var varied = (res.variedFields || []).map(function (f) { return f.label + ': ' + f.range; }).join('; ');
      var fixed = (res.fixedFields || []).map(function (f) { return f.label + ' ' + f.value + ' (' + f.note + ')'; }).join(', ');
      fieldsEl.textContent = 'Fields varied jointly: ' + varied + '. Held at your values, never cheaper or higher risk: ' + fixed + '.';
    }
    var verdict = $('search-verdict');
    verdict.textContent = res.verdict.text;
    verdict.className = 'verdict';
    $('search-detail').textContent = res.verdictDetail || '';
    var table = $('search-table');
    table.textContent = '';
    var thead = el('thead');
    var hr = el('tr');
    ['Settings', 'Tune block (in sample)', 'Walk-forward slices (unseen)', 'Newest ' + (100 - trainPct) + '% holdout (unseen)'].forEach(function (h) {
      hr.appendChild(el('th', null, h));
    });
    thead.appendChild(hr);
    table.appendChild(thead);
    var tbody = el('tbody');
    res.rows.forEach(function (row) {
      var tr = el('tr');
      var tdS = el('td', 'search-settings');
      tdS.appendChild(el('strong', null, row.label));
      if (row.isBase) {
        tdS.appendChild(el('div', 'small muted', 'The settings in the form now.'));
        if (row.train.reject) { tdS.appendChild(el('div', 'small muted', 'In sample: rejected (' + row.train.reject + ')')); }
        if (row.test.reject) { tdS.appendChild(el('div', 'small muted', 'Out of sample: rejected (' + row.test.reject + ')')); }
      } else {
        tdS.appendChild(el('div', 'small muted', row.changesText));
        if (row.train.reject) { tdS.appendChild(el('div', 'small muted', 'In sample: rejected (' + row.train.reject + ')')); }
        if (row.test.reject) { tdS.appendChild(el('div', 'small muted', 'Out of sample: rejected (' + row.test.reject + ')')); }
        if (row.status) { tdS.appendChild(el('div', 'small muted search-status-line', row.status)); }
        if (row.use) {
          var actions = el('div', 'search-actions');
          var btn = el('button', 'btn use-settings', 'Use these settings');
          btn.type = 'button';
          btn.setAttribute('aria-label', 'Use these settings from ' + row.label + ' in the form');
          btn.addEventListener('click', function () { useSearchSettings(row); });
          actions.appendChild(btn);
          var sbtn = el('button', 'btn send-bot', 'Send to a bot');
          sbtn.type = 'button';
          sbtn.setAttribute('aria-label', 'Send settings from ' + row.label + ' to a live paper bot');
          sbtn.addEventListener('click', function () {
            openSendToBot(row.settings, {
              sourceLabel: row.label + ' from the best settings search',
              searchSummary: currentSearchSummary(),
              verdict: state.searchResult && state.searchResult.verdict ? state.searchResult.verdict.kind : 'backtest'
            });
          });
          actions.appendChild(sbtn);
          tdS.appendChild(actions);
        }
      }
      tr.appendChild(tdS);
      tr.appendChild(el('td', 'search-metrics', searchMetricText(row.train)));
      tr.appendChild(el('td', 'search-metrics', searchMetricText(row.folds)));
      tr.appendChild(el('td', 'search-metrics', searchMetricText(row.test)));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
  }

  function findBestSettings() {
    if (!state.inst || !Search) { return; }
    var blocker = strategyBlocker();
    if (blocker) { setStatus(blocker); return; }
    if (!searchSupported()) {
      setStatus('Find best settings is not available for this rule yet. Press Run backtest to test the settings above.');
      return;
    }
    var s = Math.floor(Date.parse($('start').value + 'T00:00:00Z') / 1000);
    var e = Math.floor(Date.parse($('end').value + 'T23:59:59Z') / 1000);
    if (!isFinite(s) || !isFinite(e) || e <= s) { setStatus('Pick a start date before the end date.'); return; }
    var settings;
    try { settings = isOrbInstrument() ? normaliseOrbParams(settingsFromForm()) : normaliseParams(settingsFromForm()); }
    catch (err) { setStatus(err.message); return; }
    var series = state.inst.series.map(function (sid) { return state.seriesData[sid]; });
    if (series.some(function (x) { return !x; })) { return; }
    var isOrb = isOrbInstrument();
    var card = $('search-card');
    card.classList.remove('hidden');
    function beginSearch() {
    state.searchResult = null;
    $('search-split').textContent = '';
    if ($('search-fields')) { $('search-fields').textContent = ''; }
    $('search-detail').textContent = '';
    $('search-note').textContent = '';
    $('search-table').textContent = '';
    $('search-verdict').className = 'verdict';
    $('search-verdict').textContent = 'Searching all trade-changing rule fields across wide value lists on the first 70% of these dates, then checking the best across walk-forward unseen slices and the newest 30% holdout...';
    $('search-status').textContent = 'Working. Thorough search: up to ' + Search.MAX_CANDIDATES + ' settings on the tune block (coarse sweep, then one-field coordinate refinement, then neighbours of the top few), then the top ' + Search.VALIDATE_TOP + ' on ' + (Search.WALK_SLICES + 1) + ' unseen periods. Fixed seed ' + Search.SEED + '. Stops at the browser time limit (' + Math.round((Search.BROWSER_TIME_MS || 0) / 1000) + 's) and shows partial progress only.';
    // Let the status paint before the synchronous search starts.
    setTimeout(function () {
      try {
        var res = Search.runSearch({ series: series, baseSettings: settings, isOrb: isOrb, startTs: s, endTs: e, strategyId: state.strategyId, timeLimitMs: Search.BROWSER_TIME_MS });
        state.searchResult = res;
        renderSearch(res);
        $('search-note').textContent = res.note + ' ' + res.assessment;
        if (res.incomplete) {
          $('search-status').textContent = 'Stopped at the browser time limit: ' + res.tried + ' of ' + res.cap +
            ' settings tried on the tune block. No setting is offered and there is no unseen verdict. Fixed seed ' +
            (res.budget ? res.budget.seed : '') + '.';
          try { card.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (errIncomplete) { /* older browsers */ }
          return;
        }
        $('search-status').textContent = 'Done. ' + res.tried + ' settings tried on the tune block' +
          (res.rejected_train ? '; ' + res.rejected_train + ' rejected for too few trades or for not making money after fees' : '') +
          '. Top ' + Math.max(0, res.rows.length - 1) + ' checked on ' + (res.periods || []).length +
          ' unseen periods. ' + (res.challenger ? 'One setting is offered for use.' : 'No setting is offered for use.') +
          ' Compute budget ' + res.cap + ' settings, fixed seed ' + (res.budget ? res.budget.seed : '') + '.';
        try { card.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (err2) { /* older browsers */ }
      } catch (err) {
        $('search-verdict').textContent = 'Search failed: ' + err.message;
        $('search-status').textContent = '';
      }
    }, 40);
    }
    if (!isOrb) {
      var needVol = state.inst.series.filter(function (sid) {
        var x = state.seriesData[sid];
        return x && x.bars && !x.bars.some(function (b) { return b.v != null; }) &&
          csvNameFor(sid) && !(state.volumeTried && state.volumeTried[sid]);
      });
      if (needVol.length) {
        $('search-verdict').textContent = 'Loading candle volume for the volume gate search...';
        $('search-status').textContent = 'Loading volume from the history file, then starting the search.';
        Promise.all(needVol.map(ensureVolume)).then(beginSearch).catch(beginSearch);
        return;
      }
    }
    beginSearch();
  }

  function initUI() {
    var strategiesP = fetch('data/strategies.json?t=' + Date.now()).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      return r.json();
    }).catch(function () { return null; });
    Promise.all([fetch('data/backtest/index.json?t=' + Date.now()).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      return r.json();
    }), strategiesP]).then(function (both) {
      var idx = both[0];
      state.strategies = both[1];
      state.index = idx;
      var sel = $('inst');
      var groups = [['crypto', 'Crypto'], ['stock', 'Stocks'], ['forex', 'Forex']];
      function menuLabel(inst) { return inst.menu_label || (inst.label + ' \u00b7 ' + inst.timeframe); }
      function matches(inst, q) {
        if (!q) { return true; }
        var hay = [inst.label, menuLabel(inst), inst.id, inst.market_label || inst.market,
                   inst.timeframe, (inst.symbols || []).join(' ')].join(' ').toLowerCase();
        return hay.indexOf(q) >= 0;
      }
      function populateInstruments(q, keepId) {
        var query = String(q || '').trim().toLowerCase();
        sel.textContent = '';
        var shown = 0;
        groups.forEach(function (g) {
          var items = idx.instruments.filter(function (x) { return x.market === g[0] && matches(x, query); });
          if (!items.length) { return; }
          var og = el('optgroup');
          og.label = g[1];
          items.forEach(function (inst) {
            var o = el('option', null, menuLabel(inst));
            o.value = inst.id;
            og.appendChild(o);
            shown++;
          });
          sel.appendChild(og);
        });
        var others = idx.instruments.filter(function (x) {
          return !groups.some(function (g) { return g[0] === x.market; }) && matches(x, query);
        });
        if (others.length) {
          var og2 = el('optgroup');
          og2.label = 'Other';
          others.forEach(function (inst) {
            var o = el('option', null, menuLabel(inst));
            o.value = inst.id;
            og2.appendChild(o);
            shown++;
          });
          sel.appendChild(og2);
        }
        var count = $('inst-count');
        if (count) {
          count.textContent = query ? (shown + ' of ' + idx.instruments.length + ' match')
                                    : (idx.instruments.length + ' choices');
        }
        if (!shown) {
          var o = el('option', null, 'No match \u2014 clear the filter');
          o.value = '';
          sel.appendChild(o);
          return;
        }
        var opts = Array.prototype.slice.call(sel.options);
        if (keepId && opts.some(function (o) { return o.value === keepId; })) {
          sel.value = keepId;
        } else if (opts.length) {
          sel.value = opts[0].value;
        }
      }
      populateInstruments('', null);
      var sp = idx.splits;
      $('splits-note').textContent = 'Rules were picked on ' + sp.dev_start_date + ' to ' + sp.dev_end_date +
        '; tested once on ' + sp.holdout_start_date + ' to ' + sp.holdout_end_date + '.';
      $('fixed-note').textContent = idx.fixed.note || '';
      renderDaytrade(idx);
      renderResearch(idx);
      $('reset').title = 'Put back the settings the live bot runs';
      var spSel = $('strategy-pick');
      if (spSel) {
        spSel.addEventListener('change', function () {
          state.strategyId = spSel.value;
          var st = currentStrategy();
          if (st) {
            var base = state.inst ? state.inst.default_settings : {};
            base = Object.assign({}, base, strategyDefaults());
            if (st.engine === 'trend') {
              var sd0 = strategyDefaults();
              if (sd0.ma_period != null) { base.entry_ma = sd0.ma_period; }
              if (sd0.stop_mode === 'pct') { base.stop_value = sd0.stop_value; } else { base.stop_value = sd0.stop_value; }
            }
            fillForm(base);
          } else { updateStrategyUi(); }
          resetSearch();
          if (state.inst && !strategyBlocker()) { runBacktest(true); }
          else if (state.inst) { showStrategyStatus(); setStatus(strategyBlocker()); }
        });
      }
      sel.addEventListener('change', function () { if (sel.value) { selectInstrument(sel.value); } });
      var filterEl = $('inst-filter');
      if (filterEl) {
        filterEl.addEventListener('input', function () {
          var cur = state.inst ? state.inst.id : sel.value;
          populateInstruments(filterEl.value, cur);
          if (sel.value && sel.value !== cur && state.inst) { selectInstrument(sel.value); }
        });
      }
      $('run').addEventListener('click', function () { runBacktest(false); });
      $('reset').addEventListener('click', function () {
        state.strategyId = defaultStrategyFor(state.inst);
        populateStrategies(state.strategyId);
        fillForm(state.inst.default_settings);
        showWarnings();
        runBacktest(false);
      });
      $('add-compare').addEventListener('click', addToCompare);
      $('clear-compare').addEventListener('click', function () { state.compare = []; renderCompare(); });
      $('find-best').addEventListener('click', findBestSettings);
      if ($('send-result-bot')) {
        $('send-result-bot').addEventListener('click', function () {
          if (!state.settings || !state.result || !state.result.stats) {
            setSendResult('Run a backtest first, then press Send to a bot.', 'bad');
            var card = $('send-card');
            if (card) { card.classList.remove('hidden'); }
            return;
          }
          var st = state.result.stats;
          var summary = 'Backtest result: ' + fmtPct(st.total_return_pct, 1) + ' total return, ' + st.trades + ' trades, worst stretch ' + fmtNum(st.max_drawdown_pct, 1) + '%';
          if (st.first_bar_t && st.last_bar_t) { summary += ' (' + isoDay(st.first_bar_t) + ' to ' + isoDay(st.last_bar_t) + ')'; }
          openSendToBot(state.settings, {
            sourceLabel: 'the main backtest result',
            searchSummary: summary + '.',
            verdict: 'backtest'
          });
        });
      }
      $('send-continue').addEventListener('click', sendContinue);
      $('send-write').addEventListener('click', sendWrite);
      $('send-back').addEventListener('click', function () {
        sendShow('send-confirm', false);
        sendShow('send-pick', true);
        if (state.send) { $('send-continue').disabled = !state.send.selectedId; }
        $('send-write').disabled = false;
        $('send-back').disabled = false;
        setSendResult('');
      });
      $('send-cancel').addEventListener('click', function () {
        var card = $('send-card');
        if (card) { card.classList.add('hidden'); }
        state.send = null;
        setSendResult('');
      });
      $('stop-mode').addEventListener('change', updateStopUnit);
      if ($('atr-period')) { $('atr-period').addEventListener('input', updateStopUnit); }
      ['start', 'end'].forEach(function (id) { $(id).addEventListener('change', showWarnings); });
      $('zoom-in').addEventListener('click', function () { zoomBy(0.6, 0.5); });
      $('zoom-out').addEventListener('click', function () { zoomBy(1.6, 0.5); });
      $('zoom-reset').addEventListener('click', function () {
        var doc = state.seriesDocs[state.inst.series[state.primary]];
        state.view = { i0: 0, i1: doc.n - 1 }; state.crosshair = null; drawChart(); updateReadout();
      });
      installChartGestures();
      global.addEventListener('resize', function () { if (state.result) { drawChart(); } });
      $('gen-note').textContent = 'Data built ' + idx.generated_at;
      var hash = (location.hash || '').replace('#', '');
      var want = null;
      idx.instruments.forEach(function (x) { if (x.id === hash) { want = x.id; } });
      populateInstruments('', want || idx.instruments[0].id);
      sel.value = want || idx.instruments[0].id;
      selectInstrument(sel.value);
      initFinder(idx);
    }).catch(function (err) {
      setStatus('Could not load backtest data: ' + err.message);
    });
  }

  // Small read-only hook for the browser checks (not used by the page).
  global.__btDebug = function () {
    return { view: state.view ? { i0: state.view.i0, i1: state.view.i1 } : null, geom: state.chartGeom || null,
             crosshair: state.crosshair, compare: state.compare.length, inst: state.inst ? state.inst.id : null,
             search: state.searchResult ? { verdict: state.searchResult.verdict.text, rows: state.searchResult.rows.length,
               tried: state.searchResult.tried } : null };
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initUI);
  } else {
    initUI();
  }
})(typeof window !== 'undefined' ? window : globalThis);
