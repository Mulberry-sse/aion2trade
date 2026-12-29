/* Node test harness for the AION2 CP-estimation core embedded in th_widget.html.
 * Mirrors aion2-cp-handoff/verify.py: acceptance values, full gear sweep,
 * KR rounding parity (Decimal ROUND_HALF_UP vs exact BigInt), invalid inputs,
 * CSV split counts, refit coefficients and holdout metrics.
 * Usage: node cp_estimate.test.mjs   (expects th_widget.html + cp_tw_sample.csv beside it) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const html = readFileSync(path.join(__dirname, "th_widget.html"), "utf8");
const core = /\/\*==CP-CORE-START==\*\/([\s\S]*?)\/\*==CP-CORE-END==\*\//.exec(html);
if (!core) { console.error("FAIL: CP-CORE markers not found in th_widget.html"); process.exit(1); }
const CP = new Function(core[1] + "\nreturn CPEstimate;")();

let pass = 0; const fails = [];
function eq(actual, expected, label) {
  if (actual === expected) pass++;
  else fails.push(`${label}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}
function throwsCode(fn, code, label) {
  try { fn(); fails.push(`${label}: expected throw (${code}), none`); }
  catch (e) {
    if (code && e.code !== code) fails.push(`${label}: expected code ${code}, got ${e.code}`);
    else pass++;
  }
}

/* 1. model ids */
eq(CP.twModel, "tw_gear_202612_v1", "tw model id");
eq(CP.krModel, "kr_daevanion_subset_202612_v1", "kr model id");

/* 2. TW acceptance values (README section 5) */
for (const [lv, gear, expected] of [
  [50, 3500, 338800], [55, 5500, 650000], [55, 6000, 791800],
  [55, 6500, 959200], [55, 7000, 1152200], [55, 7340, 1298063], [55, 7500, 1370800],
]) eq(CP.estimateTwCp(lv, gear), expected, `tw(${lv},${gear})`);

/* 3. display formatting for 1298063 → "1,298,063" / ≈1298.1K */
eq((1298063).toLocaleString("en-US"), "1,298,063", "display comma format");
eq((1298063 / 1000).toFixed(1), "1298.1", "display K format");

/* 4. full gear sweep 3500..7500 vs float reference round(650000+258d+0.0512d²) */
for (let gear = 3500; gear <= 7500; gear++) {
  const d = gear - 5500;
  eq(CP.estimateTwCp(55, gear), Math.round(650000 + 258 * d + 0.0512 * d * d), `sweep gear ${gear}`);
}

/* 5. invalid TW inputs */
for (const [lv, gear] of [
  [49, 5500], [56, 5500], [55, 3499], [55, 7501], [55, 6000.1],
  [55, null], [true, 6000], ["55", 6000], [55, "6000"], [55, NaN], [50.5, 6000],
]) throwsCode(() => CP.estimateTwCp(lv, gear), "tw_range", `tw invalid (${lv},${gear})`);

/* 6. KR delta / after (README 3.3 examples) */
const nodes = [{ extra_atk: 50 }, { crit: 100 }, { damage_amp_pp: 5 }, { combat_speed_pp: 3 }];
eq(CP.estimateKrDelta([], nodes), 13600, "kr four-node delta");
eq(CP.estimateKrAfter(800000, [nodes[0]], [nodes[2]]), 801000, "kr after example");
eq(CP.estimateKrDelta([nodes[2]], [nodes[0]]), -1000, "kr reverse delta");
eq(CP.estimateKrDelta([], []), 0, "kr empty delta");

/* 7. KR per-node rounding (ROUND_HALF_UP parity with Python Decimal) */
eq(CP.krNodeScore({ extra_def: 1, hp: 1 }), 1, "node 0.48+0.3 → 1");
eq(CP.estimateKrDelta([], [{ extra_def: 1 }, { hp: 1 }]), 0, "split nodes → 0");
eq(CP.krNodeScore({ hp: 5 }), 2, "node hp 5 → 2");
eq(CP.krNodeScore({ hp: 25 }), 8, "node hp 25 → 8 (7.5 half-up)");
eq(CP.krNodeScore({ atk_pp: 0.5 }), 1334, "node atk_pp 0.5 → 1334 (1333.5 half-up)");
eq(CP.krNodeScore({ atk_pp: 0.1 }), 267, "node atk_pp 0.1 → 267");
eq(CP.krNodeScore({ extra_def: 25 }), 12, "node extra_def 25 → 12");
eq(CP.krNodeScore({ hp: 0.5 }), 0, "node hp 0.5 → 0");
eq(CP.krNodeScore({ perfect_pp: 1.5 }), 1050, "node perfect_pp 1.5 → 1050");
eq(CP.krNodeScore({ extra_atk: 123456.789 }), Math.round(123456.789 * 80), "node large amount");
/* informational: what naive float math would have given for the 7.5 case */
console.log(`info: naive float 25*0.3 = ${25 * 0.3} → Math.round = ${Math.round(25 * 0.3)}`);

/* 8. invalid KR nodes / lists / cp */
for (const [node, code] of [
  [{}, "kr_empty"], [{ invalid: 1 }, "kr_unknown"], [{ hp: -1 }, "kr_numeric"],
  [{ hp: Infinity }, "kr_numeric"], [{ hp: NaN }, "kr_numeric"], [{ hp: true }, "kr_numeric"],
  [{ atk_pp: "5%" }, "kr_numeric"], [[1], "kr_empty"], [null, "kr_empty"],
]) throwsCode(() => CP.krNodeScore(node), code, `kr node ${JSON.stringify(node)}`);
throwsCode(() => CP.estimateKrDelta("x", []), "kr_list", "kr delta non-list");
throwsCode(() => CP.estimateKrAfter(0, [], []), "kr_cp", "kr after cp 0");
throwsCode(() => CP.estimateKrAfter(-5, [], []), "kr_cp", "kr after cp -5");
throwsCode(() => CP.estimateKrAfter(800000.5, [], []), "kr_cp", "kr after cp fractional");
throwsCode(() => CP.estimateKrAfter(100, [{ damage_amp_pp: 5 }], []), "kr_neg", "kr after negative result");
eq(CP.estimateKrAfter(5000, [{ damage_amp_pp: 5 }], []), 0, "kr after exact zero");

/* 9. CSV split counts + range validity */
const csvText = readFileSync(path.join(__dirname, "cp_tw_sample.csv"), "utf8");
const lines = csvText.split(/\r?\n/).filter(l => l.length > 0);
eq(lines[0], "page,job,level,gear_level,actual_cp,split", "csv header");
const rows = lines.slice(1).map(l => {
  const f = l.split(",");
  return { level: Number(f[2]), gear: Number(f[3]), cp: Number(f[4]), split: f[5] };
});
eq(rows.length, 750, "csv row count");
const counts = { train: 0, test: 0, excluded: 0 };
for (const r of rows) counts[r.split]++;
eq(counts.train, 583, "train count"); eq(counts.test, 137, "test count"); eq(counts.excluded, 30, "excluded count");
for (const r of rows) {
  const valid = r.level >= 50 && r.level <= 55 && r.gear >= 3500 && r.gear <= 7500;
  eq(valid, r.split !== "excluded", `csv validity row gear ${r.gear}`);
}

/* 10. refit on train rows (Gauss-Jordan, mirrors verify.py refit) */
function refit(trainRows) {
  const points = trainRows.map(r => [(r.gear - 5500) / 1000, r.cp]);
  const sum = f => points.reduce((s, p) => s + f(p), 0);
  const m = [];
  for (let i = 0; i < 3; i++) {
    m.push([0, 1, 2].map(j => sum(([z]) => z ** (i + j))).concat([sum(([z, y]) => z ** i * y)]));
  }
  for (let i = 0; i < 3; i++) {
    const scale = m[i][i];
    m[i] = m[i].map(v => v / scale);
    for (let j = 0; j < 3; j++) {
      if (i !== j) { const q = m[j][i]; m[j] = m[j].map((v, k) => v - q * m[i][k]); }
    }
  }
  return [m[0][3], m[1][3] / 1000, m[2][3] / 1000000];
}
const coefs = refit(rows.filter(r => r.split === "train"));
eq(Math.round(coefs[0] / 1000) * 1000, 650000, "refit a → 650000");
eq(Math.round(coefs[1]), 258, "refit b → 258");
eq(Math.round(coefs[2] * 10000) / 10000, 0.0512, "refit c → 0.0512");

/* 11. holdout metrics on test rows */
const errors = [], pct = [];
for (const r of rows) {
  if (r.split !== "test") continue;
  const est = CP.estimateTwCp(r.level, r.gear);
  errors.push(Math.abs(est - r.cp));
  pct.push(100 * errors[errors.length - 1] / r.cp);
}
const mean = a => a.reduce((s, v) => s + v, 0) / a.length;
const sortedPct = [...pct].sort((a, b) => a - b);
const median = a => { const s = [...a].sort((x, y) => x - y); const n = s.length; return n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2; };
const idx = 0.9 * (pct.length - 1), lo = Math.floor(idx), frac = idx - lo;
const p90 = sortedPct[lo] + frac * (sortedPct[Math.min(lo + 1, sortedPct.length - 1)] - sortedPct[lo]);
const round2 = v => Math.round(v * 100) / 100;
eq(round2(median(pct)), 4.44, "MdAPE 4.44");
eq(round2(mean(pct)), 6.00, "MAPE 6.00");
eq(round2(p90), 11.90, "P90 11.90");
eq(round2(Math.max(...pct)), 45.26, "Max 45.26");
eq(Math.round(mean(errors)), 41718, "MAE 41718");
eq(pct.filter(v => v <= 10).length, 112, "within-10% count 112/137");

/* summary */
if (fails.length) {
  console.error(`FAIL | ${fails.length} of ${pass + fails.length} checks failed:`);
  for (const f of fails) console.error("  - " + f);
  process.exit(1);
}
console.log(`PASS | ${pass} checks | 750 rows | train 583 | test 137 | excluded 30`);