/**
 * 震動節奏的名字對不對得上，還有舊系統的錶會不會震。不用手錶、不用編譯，直接讀原始碼。跑法：node buzzer.test.js
 *
 * 為什麼要有這支：Buzzer.buzz() 遇到不認得的名字不會出錯，會默默改放 medical_high。
 * 改名字時漏掉一個呼叫的地方，編譯照過，日誌還照樣寫著原本要的那個名字，手腕上卻是另一種節奏 ——
 * 只有戴著的人感覺得出來。所以每一個寫死的名字都拿去跟 Buzzer 的表對一遍。
 */
"use strict";
const assert = require("assert"), fs = require("fs"), path = require("path");
const SRC = path.join(__dirname, "..", "..", "main", "java", "com", "example", "watchbridge");
const read = f => fs.readFileSync(path.join(SRC, f), "utf8").replace(/\r\n/g, "\n").replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");   // 註解裡的不算

const buzzer = read("Buzzer.kt");
const TABLE = [...buzzer.matchAll(/"([a-z0-9_]+)"\s+to\s+\(\s*longArrayOf\(([^)]*)\)\s*to\s*intArrayOf\(([^)]*)\)/g)]
  .map(([, name, times, amps]) => ({ name, times: count(times), amps: count(amps) }));
function count(list) { return list.split(",").filter(x => x.trim()).length; }

/** 全部的 .kt 裡，寫死名字的地方：直接叫的，和「沒說要哪一種就用這個」的預設值。 */
const CALLS = fs.readdirSync(SRC).filter(f => f.endsWith(".kt")).flatMap(f =>
  [...read(f).matchAll(/Buzzer\.buzz\([^,()]*,\s*"([^"]+)"|getStringExtra\("pattern"\)\s*\?:\s*"([^"]+)"/g)].map(m => ({ file: f, name: m[1] || m[2] })));

let ok = 0, bad = 0;
function test(name, f) {
  try { f(); ok++; console.log("PASS " + name); } catch (e) { bad++; console.log("FAIL " + name + "：" + String(e.message).split("\n")[0]); }
}
test("讀得到節奏表，也找得到呼叫的地方（不然下面幾條等於沒測）", () => {
  assert.ok(TABLE.length >= 5, `節奏表只讀到 ${TABLE.length} 種`); assert.ok(CALLS.length >= 5, `呼叫的地方只找到 ${CALLS.length} 個`);
});
test("★ 每一個寫死的名字，節奏表裡都有", () => {
  const known = new Set(TABLE.map(t => t.name)), lost = CALLS.filter(c => !known.has(c.name)).map(c => `${c.file} 用了 ${c.name}`);
  assert.deepStrictEqual(lost, [], lost.join("、"));
});
test("認不得名字時的退路 medical_high 一直都在", () => {
  assert.ok(TABLE.some(t => t.name === "medical_high")); assert.match(buzzer, /PATTERNS\[pattern\]\s*\?:\s*PATTERNS\["medical_high"\]/);
});
test("名字沒有重複（重複的話，後面那個會蓋掉前面的）", () => { assert.strictEqual(new Set(TABLE.map(t => t.name)).size, TABLE.length); });
test("每一種的時間和強度一樣多格（不一樣多，系統會丟例外，整個不震）", () => {
  const off = TABLE.filter(t => t.times !== t.amps).map(t => `${t.name}：時間 ${t.times} 格、強度 ${t.amps} 格`); assert.deepStrictEqual(off, [], off.join("、"));
});
test("★ 帶用途的震動只有 Buzzer.vibrate 碰系統（VibrationAttributes 要 Android 13，舊的錶呼叫了會丟例外、整個不震）", () => {
  const direct = fs.readdirSync(SRC).filter(f => f.endsWith(".kt") && f !== "Buzzer.kt" && /VibrationAttributes|VibratorManager/.test(read(f)));
  assert.deepStrictEqual(direct, [], `${direct.join("、")} 自己碰了，改叫 Buzzer.vibrate`);
  assert.match(buzzer, /SDK_INT\s*>=\s*33[\s\S]*VibrationAttributes[\s\S]*else[\s\S]*AudioAttributes/, "舊系統那條路不見了");
});
console.log(`buzzer.test.js: ${ok}/${ok + bad} passed`);
if (bad) process.exitCode = 1;
