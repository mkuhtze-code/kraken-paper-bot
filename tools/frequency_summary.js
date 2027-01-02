'use strict';
const fs = require('fs');
const path = require('path');
const dir = path.join(__dirname, '..', 'data', 'research_frequency');
const files = process.argv.slice(2).length ? process.argv.slice(2) : fs.readdirSync(dir).filter(f => f.endsWith('.json'));
for (const f of files) {
  const doc = JSON.parse(fs.readFileSync(path.join(dir, f)));
  for (const out of doc) {
    const rows = out.rows;
    const coins = Object.keys(rows[0].r);
    const best = [];
    let passAll = 0;
    const meds = [];
    for (const row of rows) {
      const vals = Object.values(row.r);
      const rets = vals.map(x => x.returnPct).sort((a, b) => a - b);
      const medRet = rets[Math.floor(rets.length / 2)];
      meds.push(medRet);
      const passes = vals.filter(x => x.trades >= 10 && x.pf > 1 && x.returnPct > 0 && x.medianTradePct > 0).length;
      if (passes === coins.length) passAll++;
      best.push({ p: row.p, passes, medRet, vals: row.r });
    }
    meds.sort((a, b) => a - b);
    best.sort((a, b) => (b.passes - a.passes) || (b.medRet - a.medRet));
    console.log(`\n=== ${f} block=${out.blockName} coins=${coins.length} variants=${rows.length} passAll=${passAll} gridMedianReturn=${meds[Math.floor(meds.length / 2)].toFixed(2)}%`);
    for (const b of best.slice(0, 3)) {
      const s = Object.entries(b.vals).map(([c, x]) => `${c}: tr${x.trades} ret${x.returnPct.toFixed(1)} pf${x.pf.toFixed(2)} med${x.medianTradePct.toFixed(2)} dd${x.maxDD.toFixed(0)} tpd${x.tradesPerDay.toFixed(1)}`).join(' | ');
      console.log(`-- ${JSON.stringify(b.p)} (pass ${b.passes}/${coins.length})\n   ${s}`);
    }
    // best single-coin return for context
    const bestCoin = {};
    for (const c of coins) {
      let top = null;
      for (const row of rows) {
        const x = row.r[c];
        if (x.trades >= 10 && (!top || x.returnPct > top.x.returnPct)) top = { x, p: row.p };
      }
      if (top) bestCoin[c] = `${top.x.returnPct.toFixed(1)}% (pf ${top.x.pf.toFixed(2)}, tr ${top.x.trades}, tpd ${top.x.tradesPerDay.toFixed(1)}, med ${top.x.medianTradePct.toFixed(2)}) ${JSON.stringify(top.p)}`;
    }
    console.log('   best single-coin:', JSON.stringify(bestCoin));
  }
}
