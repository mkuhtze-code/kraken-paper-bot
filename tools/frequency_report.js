'use strict';
/* Summarize the intraday frequency research grids across tune, prove and sealed. */
const fs = require('fs');
const path = require('path');
const dir = path.join(__dirname, '..', 'data', 'research_frequency');

const TFS = ['15m', '5m'];
const FAMS = ['breakout', 'zmean', 'rsi', 'orb', 'tod', 'ignite', 'stretch'];
const BLOCKS = ['tune', 'prove', 'sealed'];

function load(tf, fam, blk) {
  const p = path.join(dir, `${tf}_${fam}_${blk}.json`);
  try { return JSON.parse(fs.readFileSync(p))[0]; } catch (e) { return null; }
}
function med(a) { const s = a.slice().sort((x, y) => x - y); return s.length ? (s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2) : null; }
function gate(x) { return x.trades >= 10 && x.pf > 1 && x.returnPct > 0 && x.medianTradePct > 0; }
function keyOf(p) { return JSON.stringify(p); }

const out = {};
for (const tf of TFS) {
  out[tf] = {};
  for (const fam of FAMS) {
    const docs = {};
    for (const blk of BLOCKS) docs[blk] = load(tf, fam, blk);
    const t = docs.tune;
    if (!t) continue;
    const coins = Object.keys(t.rows[0].r);
    const rec = { tf, family: fam, coins: coins.length, variants: t.rows.length, blocks: {} };
    for (const blk of BLOCKS) {
      const d = docs[blk];
      if (!d) continue;
      let cells = 0, passCells = 0, passVariants = 0;
      const variantMeds = [], cellReturns = [];
      let bestCell = null;
      for (const row of d.rows) {
        let passInRow = 0;
        const rets = [];
        for (const c of coins) {
          const x = row.r[c];
          if (!x) continue;
          cells++; rets.push(x.returnPct); cellReturns.push(x.returnPct);
          if (gate(x)) { passCells++; passInRow++; }
          if (!bestCell || x.returnPct > bestCell.x.returnPct) bestCell = { c, p: row.p, x };
        }
        variantMeds.push(med(rets));
        if (passInRow === coins.length) passVariants++;
      }
      rec.blocks[blk] = {
        variants: d.rows.length, cells, passCells, passVariants,
        gridMedianOfVariantMedianReturn: med(variantMeds),
        bestCellReturn: bestCell ? bestCell.x.returnPct : null,
        bestCell: bestCell ? { coin: bestCell.c, p: bestCell.p, ...bestCell.x } : null,
      };
    }
    // Pick one finalist on tune only: the variant with the highest median-across-coins return
    // that has at least 10 trades on every coin in tune. Report it on all blocks.
    let finalist = null;
    for (const row of t.rows) {
      const vals = Object.values(row.r);
      if (vals.some(x => x.trades < 10)) continue;
      const m = med(vals.map(x => x.returnPct));
      if (!finalist || m > finalist.m) finalist = { p: row.p, m };
    }
    if (finalist) {
      rec.finalist = { p: finalist.p, tuneMedianReturn: finalist.m, byBlock: {} };
      for (const blk of BLOCKS) {
        const d = docs[blk];
        if (!d) continue;
        const row = d.rows.find(r => keyOf(r.p) === keyOf(finalist.p));
        if (row) rec.finalist.byBlock[blk] = row.r;
      }
    }
    out[tf][fam] = rec;
    console.log(`\n${tf} ${fam}: ${rec.variants} variants x ${rec.coins} coins`);
    for (const blk of BLOCKS) {
      const b = rec.blocks[blk];
      if (!b) continue;
      console.log(`  ${blk}: passCells=${b.passCells}/${b.cells} passVariants(all coins)=${b.passVariants}/${b.variants} gridMedian=${b.gridMedianOfVariantMedianReturn.toFixed(1)}% bestCell=${b.bestCellReturn.toFixed(1)}% (${b.bestCell.coin}, tr=${b.bestCell.trades}, pf=${b.bestCell.pf.toFixed(2)}, med=${b.bestCell.medianTradePct.toFixed(2)})`);
    }
    if (rec.finalist) {
      console.log('  tune-best variant:', JSON.stringify(rec.finalist.p));
      for (const blk of BLOCKS) {
        const r = rec.finalist.byBlock[blk];
        if (!r) continue;
        const s = Object.entries(r).map(([c, x]) => `${c} tr${x.trades} ret${x.returnPct.toFixed(1)} pf${x.pf.toFixed(2)} med${x.medianTradePct.toFixed(2)}`).join(' | ');
        console.log(`    ${blk}: ${s}`);
      }
    }
  }
}
fs.writeFileSync(path.join(dir, 'summary.json'), JSON.stringify(out, null, 2));
console.log('\nwrote summary.json');
