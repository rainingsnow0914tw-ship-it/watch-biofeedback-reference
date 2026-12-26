/** 首頁另外三頁：今天、控制、問題單，還有分頁切換。數字全部是編的。跑法：node pages.test.js */
"use strict";
const assert = require("assert");
const { open, bridge, run } = require("./fake_page.js");
const json = o => () => JSON.stringify(o);
const card = (p, i) => p.$("quiz").children[i];

run("pages.test.js", [
  // ── 今天 ──
  ["★ 沒有手錶資料 → 說看不到，不會冒出 0 或假的數字", () => {
    const p = open({ abao: bridge() }); p.tab("day");
    assert.strictEqual(p.text("hr"), "看不到"); assert.strictEqual(p.text("batt"), "看不到"); assert.strictEqual(p.text("skin"), "看不到"); assert.strictEqual(p.text("age"), "還沒有手錶資料"); assert.strictEqual(p.text("worn"), "");
  }],
  ["有資料：數字、幾分鐘前、戴著沒", () => {
    const p = open({ abao: bridge({ body: json({ data_age_min: 3, hr: { last: 71.6, age_min: 0, min: 60.2, max: 90.4 }, batt: 55, on_body: "on", skin: { last: 32.1 } }) }) }); p.tab("day");
    assert.strictEqual(p.text("hr"), "72"); assert.strictEqual(p.text("hr2"), "剛剛，最近 60～90"); assert.strictEqual(p.text("batt"), "55%"); assert.strictEqual(p.text("worn"), "戴著"); assert.strictEqual(p.text("skin"), "32.1°"); assert.strictEqual(p.text("age"), "手錶資料：3 分鐘前");
  }],
  ["充電中優先於戴著沒戴；不確定就什麼都不寫", () => {
    const worn = b => { const p = open({ abao: bridge({ body: json(b) }) }); p.tab("day"); return p.text("worn"); };
    assert.strictEqual(worn({ charging: true, on_body: "off" }), "充電中");
    // 手機真的會給的就是這四個字（BodyNow.kt）。以前這裡餵的是 true／false，測試一直是綠的，真的手機上那一格卻永遠是空的
    assert.deepStrictEqual(["on", "inferred_on", "off", "unknown"].map(x => worn({ charging: false, on_body: x })), ["戴著", "戴著", "沒戴", ""]);
  }],
  ["這週解讀：沒量到的那天畫「–」，不是 0", () => {
    const week = { head: "這一週", range: "一到日", cards: [{ t: "走路", n: "差不多", s: "普通" }], bars: [{ d: "一", v: 4 }, { d: "二", v: null }, { d: "三", v: 0 }], barTitle: "走路", barUnit: "千步", try: "多走一點" };
    const p = open({ abao: bridge({ home: json({ week }) }) }); p.tab("day");
    let bars = null; p.$("week").walk(e => { if (e.className === "bars") bars = e; }); assert.deepStrictEqual(bars.children.map(x => x.children[0].textContent), ["4", "–", "0"]); assert.match(p.text("week"), /多走一點/);
  }],
  ["今天的單子：有就出現、可以整段複製；下次沒有就收起來", () => {
    let home = { sheet: "買牛奶\n繳水費" }; const p = open({ abao: bridge({ home: () => JSON.stringify(home) }) }), copied = [];
    p.doc.execCommand = c => { copied.push([c, p.doc.body.children[p.doc.body.children.length - 1].value]); return true; };
    p.tab("day"); const s = p.$("sheet"); assert.strictEqual(s.hidden, false); p.button(s, "複製").click(); assert.deepStrictEqual(copied, [["copy", "買牛奶\n繳水費"]]); assert.match(s.textContent, /複製好了/);
    home = {}; p.tab("day"); assert.strictEqual(p.$("sheet").hidden, true);
  }],

  // ── 控制 ──
  ["燈：按下去先鎖住按鈕，回來才說開了還是關了", () => {
    const b = bridge({ lamp: json({ ok: true, action: "off" }) }), p = open({ abao: b }); p.$("lamp").click(); assert.strictEqual(p.$("lamp").disabled, true); p.$("lamp").click();
    p.tick(100); assert.strictEqual(b.did("lamp").length, 1, "鎖住的時候再按不算"); assert.strictEqual(p.text("ctl"), "燈關了"); assert.strictEqual(p.$("lamp").disabled, false);
  }],
  ["★ 摸不到燈 → 照實說，按鈕也要還回來", () => {
    const p = open({ abao: bridge({ lamp: json({ ok: false }) }) }); p.$("lamp").click(); p.tick(100); assert.match(p.text("ctl"), /摸不到燈/); assert.strictEqual(p.$("lamp").disabled, false);
  }],
  ["每一顆快速鍵都真的送出一句話，而且各不相同", () => {
    const b = bridge(), p = open({ abao: b }), keys = p.doc.querySelectorAll("[data-say]"); assert.ok(keys.length >= 4); keys.forEach(k => k.click());
    assert.deepStrictEqual(b.did("send").map(a => a[0]), keys.map(k => k.dataset.say)); assert.strictEqual(new Set(keys.map(k => k.dataset.say)).size, keys.length); assert.match(p.text("ctl"), /跟阿寶說了/);
  }],
  ["快速鍵送不出去 → 說沒送出去", () => { const p = open({ abao: bridge({ send: () => false }) }); p.doc.querySelectorAll("[data-say]")[0].click(); assert.match(p.text("ctl"), /沒送出去/); }],

  // ── 問題單 ──
  ["分頁上的數字＝還沒對的題數，全部對完就不見", () => {
    const quiz = [{ t: "1", when: "早上", say: "例一", label: "散步" }, { t: "2", when: "中午", say: "例二", label: "吃飯" }];
    assert.strictEqual(open({ abao: bridge({ home: json({ quiz, answers: { 1: { ans: { ok: true } } } }) }) }).text("qn"), "1");
    assert.strictEqual(open({ abao: bridge({ home: json({ quiz, answers: { 1: {}, 2: {} } }) }) }).text("qn"), "");
  }],
  ["按「對」→ 存下來，不要求多打字", () => {
    const b = bridge({ home: json({ quiz: [{ t: "9", when: "早上", say: "例句", label: "散步" }] }) }), p = open({ abao: b }); p.tab("quiz"); const c = card(p, 0); p.button(c, "對").click();
    assert.deepStrictEqual(b.did("answer"), [["9", "散步", true, ""]]); assert.match(c.textContent, /記住了/);
  }],
  ["按「不對」→ 才出現更正的框；填了送出，存的是更正後的", () => {
    const b = bridge({ home: json({ quiz: [{ t: "9", when: "早上", say: "例句", label: "散步" }] }) }), p = open({ abao: b }); p.tab("quiz"); const c = card(p, 0), form = c.children.find(e => e.tag === "form");
    assert.strictEqual(form.hidden, true); p.button(c, "不對").click(); assert.strictEqual(form.hidden, false);
    form.children[0].value = "其實是買菜"; form.onsubmit({ preventDefault() {} }); assert.deepStrictEqual(b.did("answer").pop(), ["9", "散步", false, "其實是買菜"]); assert.match(c.textContent, /改成妳說的了/);
  }],
  ["★ 存不進去 → 說沒存進去，不會假裝記住了", () => {
    const p = open({ abao: bridge({ answer: () => false, home: json({ quiz: [{ t: "9", when: "早上", say: "例句", label: "散步" }] }) }) }); p.tab("quiz"); p.button(card(p, 0), "對").click(); assert.match(card(p, 0).textContent, /沒存進去/); assert.doesNotMatch(card(p, 0).textContent, /記住了/);
  }],
  ["問句型的題目：按鈕換成自己的字，答案帶著問題一起存", () => {
    const b = bridge({ home: json({ quiz: [{ t: "5", ask: "這個提醒有用嗎", yes: "有", no: "沒有", what: "關於提醒" }] }) }), p = open({ abao: b }); p.tab("quiz"); p.button(card(p, 0), "有").click(); assert.deepStrictEqual(b.did("answer"), [["5", "這個提醒有用嗎", true, ""]]);
  }],
  ["沒有題目 → 直接說沒有要問的", () => { const p = open({ abao: bridge() }); p.tab("quiz"); assert.strictEqual(p.text("qsay"), "今天沒有要問的"); }],

  // ── 圖 ──
  ["★ 頁面用到的每一張圖，倉庫裡都真的有（少一張，手機上就是一塊破圖）", () => {
    const fs = require("fs"), path = require("path"), home = path.join(__dirname, "..", "..", "main", "assets", "home"), html = fs.readFileSync(path.join(home, "index.html"), "utf8");
    const want = new Set([...html.matchAll(/(?:src="|url\()([\w\/]+\.(?:webp|jpg|png))/g)].map(m => m[1]));      // 寫死在頁面裡的：頁首的阿寶、四張紙
    for (const a of ["a1", "a2", "a3", "a4", "a5", "a6"]) for (const x of ["", "i", "t"]) want.add(a + x + ".webp");                 // 阿寶的表情：平常、靜止、說話
    const list = /var SC="([\d ]+)"/.exec(html)[1].split(" ");
    for (const n of list) for (const x of ["", "a", "b", "c", "d", "e", "f"]) want.add("pic/" + n + x + ".webp");                    // 情境圖和它的六個表情
    const missing = [...want].filter(f => !fs.existsSync(path.join(home, f))); assert.deepStrictEqual(missing, []);
    const extra = fs.readdirSync(path.join(home, "pic")).filter(f => !want.has("pic/" + f)); assert.deepStrictEqual(extra, [], "pic/ 裡有圖，清單 SC 卻沒有它的號碼");
  }],
  ["★ 電腦送來一張這個版本沒有的情境圖 → 不換、也不去載，畫面留著原本那張", () => {
    let home = { scene: { t: "1", s: "3", f: "a" } }; const p = open({ abao: bridge({ home: () => JSON.stringify(home) }) }), srcs = () => ["i0", "i1", "mood"].map(i => p.$(i).src);
    p.tick(3000); assert.ok(srcs().includes("pic/3.webp"), srcs().join(" ")); assert.strictEqual(p.$("mood").src, "pic/3a.webp");
    home = { scene: { t: "2", s: "11", f: "b" } }; p.tick(3000);
    assert.ok(!srcs().some(s => /pic\/11/.test(s)), srcs().join(" ")); assert.ok(srcs().includes("pic/3.webp")); assert.strictEqual(p.$("mood").src, "pic/3b.webp", "表情照換，圖還是 3 號");
  }],

  // ── 分頁 ──
  ["切到哪一頁就只看得到那一頁", () => {
    const p = open({ abao: bridge() }), ids = ["chat", "day", "ctl", "quiz"];
    for (const t of ids) { p.tab(t); assert.deepStrictEqual(ids.filter(i => !p.$("p-" + i).hidden), [t]); assert.deepStrictEqual(p.doc.querySelectorAll("nav button").filter(x => x.getAttribute("aria-current") === "page").map(x => x.dataset.p), [t]); }
  }],
]);
