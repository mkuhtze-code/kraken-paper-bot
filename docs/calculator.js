/* Position calculator page binding. The maths lives in loss-calculator.js. */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }

  function money(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    return '$' + Math.abs(Number(n)).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function moneyWhole(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    return '$' + Math.round(Number(n)).toLocaleString('en-US');
  }
  function moneySigned(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    var v = Number(n);
    return (v > 0 ? '+' : v < 0 ? '-' : '') + money(Math.abs(v));
  }
  function qtyText(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    var v = Number(n);
    if (v === 0) return '0';
    var d = Math.abs(v) >= 1 ? 6 : 8;
    return v.toLocaleString('en-US', { maximumFractionDigits: d });
  }
  function priceText(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    var v = Number(n);
    var d = Math.abs(v) >= 1 ? 2 : 6;
    return '$' + v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function pctText(n) {
    if (n === null || n === undefined || !isFinite(Number(n))) return '\u2014';
    return Number(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + '%';
  }
  function setText(id, text) { var el = $(id); if (el) el.textContent = text; }
  function trimLev(value) {
    return Number(value || 1).toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1');
  }

  function readInputs() {
    var mode = $('calc-stop-mode') ? $('calc-stop-mode').value : 'price';
    var o = {
      balance: $('calc-balance').value,
      riskPct: $('calc-risk').value,
      market: $('calc-market').value,
      entry: $('calc-entry').value,
      stop: mode === 'price' ? $('calc-stop').value : null,
      stopAtr: mode === 'atr' ? $('calc-stop-atr').value : null,
      atr: mode === 'atr' ? $('calc-atr').value : null,
      takeProfit: $('calc-tp').value,
      leverage: $('calc-leverage').value,
      exitLevel: $('calc-exit-level') ? $('calc-exit-level').value : null,
      timeframe: '15m',
      exitMa: 10,
      trailAtr: ($('calc-exit-rule') && $('calc-exit-rule').value === 'trail') ? 1 : null,
      breakEven: !!($('calc-exit-rule') && $('calc-exit-rule').value === 'trail')
    };
    return o;
  }

  function render() {
    if (!$('calc-balance')) return;
    var mode = $('calc-stop-mode').value;
    $('calc-price-fields').classList.toggle('hidden', mode !== 'price');
    $('calc-atr-fields').classList.toggle('hidden', mode !== 'atr');

    var res = window.PositionCalculator.calculate(readInputs());
    var warn = $('calc-warnings');
    if (res.warnings && res.warnings.length) {
      warn.textContent = res.warnings.join('\n');
      warn.classList.remove('hidden');
    } else {
      warn.textContent = '';
      warn.classList.add('hidden');
    }

    setText('calc-market-note', res.fee_label
      ? res.symbol + ' · ' + res.fee_label + ' · ' + Number(res.fee_pct).toFixed(2) + '% fee per side · ' +
        Number(res.slippage_bps).toFixed(2) + ' bps slippage per side'
      : '');
    var cap = $('out-cap');
    if (res.cap_bound) {
      var capText = 'Size limited by ' + res.cap_bound + '.';
      if (/leverage|margin/i.test(res.cap_bound) && res.ok && res.risk_planned > 0) {
        var actualRiskPct = res.balance ? res.stop_loss_usd / res.balance * 100 : 0;
        capText = 'At ' + trimLev(res.leverage_used) + 'x leverage the largest position is ' + money(res.notional) +
          ', so this trade risks ' + pctText(actualRiskPct) + ' of equity. Your setting is ' + pctText(res.risk_pct) + '.';
      }
      cap.textContent = capText;
      cap.classList.remove('hidden');
    } else {
      cap.textContent = '';
      cap.classList.add('hidden');
    }

    if (!res.ok) {
      ['out-qty', 'out-notional', 'out-margin', 'out-liq', 'out-risk', 'out-tp', 'out-entry-fee', 'out-exit-fee',
       'out-slippage', 'out-total-cost', 'out-exit-plan'].forEach(function (id) { setText(id, '\u2014'); });
      ['out-qty-sub', 'out-notional-sub', 'out-margin-sub', 'out-liq-sub', 'out-risk-sub', 'out-tp-sub', 'out-entry-fee-sub',
       'out-exit-fee-sub', 'out-slippage-sub', 'out-total-cost-sub', 'out-exit-plan-sub'].forEach(function (id) { setText(id, ''); });
      return;
    }

    setText('out-qty', qtyText(res.qty));
    setText('out-qty-sub', res.symbol);
    setText('out-notional', money(res.notional));
    setText('out-notional-sub', 'entry fill ' + priceText(res.entry_fill) + ' incl. slippage');
    setText('out-margin', money(res.margin));
    setText('out-margin-sub', 'leverage used ' + Number(res.leverage_used).toFixed(2).replace(/\.00$/, '') + 'x');
    if (res.liquidation_price) {
      setText('out-liq', priceText(res.liquidation_price));
      setText('out-liq-sub', (res.liq_distance_pct == null ? '' : Number(res.liq_distance_pct).toFixed(2) + '% away') +
        (res.effective_leverage_cap ? ' · effective cap ' + trimLev(res.effective_leverage_cap) + 'x' : '') +
        (res.maintenance_margin_rate != null ? ' · MMR ' + (Number(res.maintenance_margin_rate) * 100).toFixed(2) + '%' : ''));
    } else {
      setText('out-liq', '\u2014');
      setText('out-liq-sub', '');
    }
    var actualRiskPct = res.balance ? res.stop_loss_usd / res.balance * 100 : 0;
    setText('out-risk', money(res.stop_loss_usd) + ' (' + pctText(actualRiskPct) + ' of your ' + moneyWhole(res.balance) + ')');
    setText('out-risk-sub', 'Fees and slippage included · stop move on 1 ' + res.market + ': ' +
      priceText(res.stop_distance) + ' (' + pctText(res.stop_distance_pct) + ')');
    if (res.take_profit) {
      setText('out-tp', moneySigned(res.take_profit_usd));
      setText('out-tp-sub', (res.take_profit_pct >= 0 ? '+' : '') + pctText(res.take_profit_pct) + ' of account net · ' +
        pctText(res.take_profit_move_pct) + ' price move');
    } else {
      setText('out-tp', '\u2014');
      setText('out-tp-sub', '');
    }
    setText('out-entry-fee', money(res.entry_fee));
    setText('out-entry-fee-sub', Number(res.fee_pct).toFixed(2) + '% taker on entry fill');
    setText('out-exit-fee', money(res.exit_fee));
    setText('out-exit-fee-sub', Number(res.fee_pct).toFixed(2) + '% taker on stop fill');
    setText('out-slippage', money(res.slippage_usd));
    setText('out-slippage-sub', money(res.entry_slippage_usd) + ' in + ' + money(res.exit_slippage_usd) +
      ' out · ' + Number(res.slippage_bps).toFixed(2) + ' bps each side');
    setText('out-total-cost', money(res.total_cost));
    setText('out-total-cost-sub', 'fees ' + money(res.fees_total) + ' + slippage ' + money(res.slippage_usd));
    if (res.exit_plan_lines && res.exit_plan_lines.length) {
      setText('out-exit-plan', res.exit_plan_lines[0]);
      setText('out-exit-plan-sub', res.exit_plan_lines.slice(1).join(' \u00b7 ') +
        (res.exit_level != null ? ' \u00b7 watching level ' + priceText(res.exit_level) : ''));
    } else {
      setText('out-exit-plan', '\u2014');
      setText('out-exit-plan-sub', '');
    }
  }

  function init() {
    if (!$('calc-balance')) return;
    ['calc-balance', 'calc-risk', 'calc-market', 'calc-entry', 'calc-stop', 'calc-stop-atr', 'calc-atr',
     'calc-tp', 'calc-leverage', 'calc-stop-mode', 'calc-exit-level', 'calc-exit-rule'].forEach(function (id) {
      var el = $(id);
      if (!el) return;
      el.addEventListener('input', render);
      el.addEventListener('change', render);
    });
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
