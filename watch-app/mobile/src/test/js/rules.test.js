/**
 * 幾條讀原始碼就看得出來的規矩。壞掉的時候編譯照過、程式也不報錯，所以在這裡擋。
 * 不用手機、不用編譯。跑法：node rules.test.js
 */
"use strict";
const assert = require("assert"), fs = require("fs"), path = require("path");
const SRC = path.join(__dirname, "..", "..", "main", "java", "com", "example", "watchbridge", "phone");
const FILES = fs.readdirSync(SRC).filter(f => f.endsWith(".kt"));
const read = f => fs.readFileSync(path.join(SRC, f), "utf8").replace(/\r\n/g, "\n").replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");   // 註解裡的不算

let ok = 0, bad = 0;
function test(name, f) {
  try { f(); ok++; console.log("PASS " + name); } catch (e) { bad++; console.log("FAIL " + name + "：" + String(e.message).split("\n")[0]); }
}
test("★ 印鑰匙的那一行，中文標點和鑰匙中間有空格（沒有的話，中文版 Windows 接的時候會吃掉第一個字，鑰匙只剩 31 個字）", () => {
  const line = read("BridgeServer.kt").split("\n").find(l => l.includes("Log.") && l.includes("$fresh"));
  assert.ok(line, "找不到印鑰匙的那一行");
  assert.match(line, / \$fresh /);
});
test("★ 服務一啟動就把鑰匙準備好（等第一個請求才產生的話，電腦沒有鑰匙不會來敲門，鑰匙又要有人敲門才印，兩邊互相等）", () => {
  const start = read("BridgeServer.kt").split("override fun onCreate()")[1].split("override fun")[0];
  assert.match(start, /\btoken\b/);
});
test("★ 用到 VibratorManager 的地方都先看版本（Android 12 才有，舊手機一碰就丟例外、整個不震）", () => {
  const blind = FILES.filter(f => { const s = read(f); return /VibratorManager::class/.test(s) && !/SDK_INT\s*>=\s*(Build\.VERSION_CODES\.S|31)\b[\s\S]{0,120}VibratorManager::class/.test(s); });
  assert.deepStrictEqual(blind, [], blind.join("、"));
});
test("★ 哪一支是主錶，全 App 只有一套規矩（另外寫一份「名字有 Ultra 才算」的話，別款錶明明收到了，手機還是會再跳一則「錶沒收到」）", () => {
  const own = FILES.filter(f => !["MainWatchPolicy.kt", "WearReceiver.kt"].includes(f) && /contains\("Ultra"/.test(read(f)));
  assert.deepStrictEqual(own, [], own.join("、"));
  assert.match(read("Relay.kt"), /WearReceiver\.isMainWatch\(/);
});
test("★ 錶上打不通時，不替沒有附的程式打包票（送通行證那一支要自己寫，「幾分鐘內會補」是等不到的）", () => {
  const ends = [...read("WatchCall.kt").matchAll(/end\((?:"([^"]*通行證[^"]*)"|NO_PASS)\)/g)], text = read("WatchCall.kt").match(/NO_PASS = "([^"]*)"/);
  assert.strictEqual(ends.length, 2, "沒有通行證就掛斷的地方有兩處");
  for (const said of [...ends.map(m => m[1]).filter(Boolean), ...(text ? [text[1]] : [])]) { assert.doesNotMatch(said, /分鐘/); assert.match(said, /電腦再送/); }
});
console.log(`rules.test.js: ${ok}/${ok + bad} passed`);
if (bad) process.exitCode = 1;
