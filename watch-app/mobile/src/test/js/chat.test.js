/** 首頁「阿寶」那一頁：送出、等回覆、送不出去、語音輸入、觸感互動附的註記。例句都是編的。跑法：node chat.test.js */
"use strict";
const assert = require("assert");
const { open, bridge, run } = require("./fake_page.js");
const NOW = Date.UTC(2026, 0, 5, 1, 0, 0), MIN = 60000;
const rows = p => p.$("thread").children.filter(e => e.className.startsWith("row"));
/** 在畫面空白處做一個手勢：xs＝手指經過的位置，ms＝每一步隔多久。 */
function gesture(p, xs, ms) {
  const page = p.$("p-chat"), at = x => ({ clientX: x, clientY: 200, target: page });
  page.fire("pointerdown", at(xs[0])); p.tick(ms);
  xs.slice(1).forEach(x => { page.fire("pointermove", at(x)); p.tick(ms); });
  page.fire("pointerup", at(xs[xs.length - 1]));
}
const pet = p => gesture(p, [100, 120, 140, 160], 50);          // 往同一邊慢慢滑＝摸

run("chat.test.js", [
  ["還沒說過話 → 有一句邀請，不是一片空白", () => {
    const p = open({ abao: bridge() }); assert.match(p.text("thread"), /第一句話/);
  }],
  ["紀錄照順序排，兩邊分得出誰說的，隔很久會標時間", () => {
    const h = [{ who: "her", text: "早上好", t: NOW - 90 * MIN }, { who: "abao", text: "早，喝水了嗎", t: NOW - 89 * MIN }, { who: "her", text: "剛喝完", t: NOW - 10 * MIN }];
    const p = open({ now: NOW, abao: bridge({ history: () => JSON.stringify(h) }) });
    assert.deepStrictEqual(rows(p).map(r => r.className), ["row her", "row abao", "row her"]);
    assert.deepStrictEqual(rows(p).map(r => r.textContent), ["早上好", "早，喝水了嗎", "剛喝完"]);
    assert.strictEqual(p.$("thread").children.filter(e => e.className === "when").length, 2, "開頭一個、隔了 79 分鐘再一個");
  }],
  ["★ 使用者這一邊的頭像是程式畫的，不讀圖檔；阿寶那一邊照常讀自己的表情圖", () => {
    const h = [{ who: "her", text: "今天好累", t: NOW - 3 * MIN }, { who: "abao", text: "辛苦了", t: NOW - 2 * MIN }];
    const p = open({ now: NOW, abao: bridge({ history: () => JSON.stringify(h) }) }), img = r => r.children.find(e => e.tag === "img").src;
    assert.match(img(rows(p)[0]), /^data:image\/svg\+xml,/); assert.strictEqual(img(rows(p)[1]), "a6i.webp");
  }],
  ["送出：去掉頭尾空白、原字送、輸入框清空、寫「在想怎麼回」", () => {
    const b = bridge(), p = open({ abao: b }); p.say("  幫我查一下天氣  ");
    assert.deepStrictEqual(b.did("send"), [["幫我查一下天氣"]]); assert.strictEqual(p.$("txt").value, ""); assert.match(p.text("state"), /在想怎麼回/);
  }],
  ["空白不送", () => { const b = bridge(), p = open({ abao: b }); p.say("   "); assert.deepStrictEqual(b.did("send"), []); }],
  ["★ 送不出去 → 講出來，而且打好的字還在", () => {
    const b = bridge({ send: () => false }), p = open({ abao: b }); p.say("這句很長，不想重打");
    assert.match(p.text("state"), /沒送出去/); assert.strictEqual(p.$("txt").value, "這句很長，不想重打");
  }],
  ["等超過 45 秒 → 老實說電腦可能關著；回覆一到就恢復", () => {
    let h = []; const p = open({ now: NOW, abao: bridge({ history: () => JSON.stringify(h) }) });
    p.say("在嗎"); p.tick(30000); assert.match(p.text("state"), /在想怎麼回/);
    p.tick(20000); assert.match(p.text("state"), /還沒回，電腦可能關著/);
    h = [{ who: "abao", text: "在，剛剛去開會了", t: p.clock.now }]; p.tick(2000);
    assert.strictEqual(p.text("state"), "在這裡"); assert.match(p.text("thread"), /剛剛去開會了/);
  }],
  ["麥克風鈕：框裡有字就送出，沒字才開語音輸入", () => {
    const b = bridge(), p = open({ abao: b }); p.$("txt").value = "打好的字"; p.$("mic").click();
    assert.deepStrictEqual(b.did("send"), [["打好的字"]]); assert.strictEqual(b.did("mic").length, 0);
    p.$("mic").click(); assert.strictEqual(b.did("mic").length, 1);
  }],
  ["叫不出語音輸入 → 告訴人改用鍵盤的麥克風", () => {
    const p = open({ abao: bridge({ mic: () => false }) }); p.$("mic").click(); assert.match(p.text("state"), /用鍵盤的麥克風/);
  }],
  ["手機聽寫完（heard）→ 直接送出", () => { const b = bridge(), p = open({ abao: b }); p.box.heard("用說的一句話"); assert.deepStrictEqual(b.did("send"), [["用說的一句話"]]); }],
  ["快速短句：按哪一句就送哪一句", () => {
    const b = bridge(), p = open({ abao: b }), chips = p.$("chips").children; assert.ok(chips.length >= 3);
    chips[1].click(); assert.deepStrictEqual(b.did("send"), [[chips[1].textContent]]);
  }],
  ["★ 摸了兩下 → 下一句話後面附註記，而且只附一次", () => {
    const b = bridge(), p = open({ abao: b }); pet(p); p.tick(500); pet(p); p.say("第一句測試"); p.say("第二句測試");
    const [first, second] = b.did("send").map(x => x[0]);      // 只看重點：誰、做了什麼、幾下；整句怎麼寫不綁死
    assert.match(first, /^第一句測試（手機註：對方.*摸.* 2 下）$/); assert.strictEqual(second, "第二句測試");
  }],
  ["快速來回＝搔癢，按住不放＝牽手，也都記得", () => {
    const b = bridge(), p = open({ abao: b }); gesture(p, [100, 130, 100, 130, 100, 130], 40); p.tick(500);
    gesture(p, [100], 900); p.say("好了啦");
    assert.match(b.did("send")[0][0], /^好了啦（手機註：對方剛剛搔你癢 \d+ 下、牽了你的手）$/);
  }],
  ["摸完過了三分鐘才說話 → 不附（那已經不是剛剛了）", () => {
    const b = bridge(), p = open({ abao: b }); pet(p); p.tick(4 * MIN); p.say("我回來了"); assert.deepStrictEqual(b.did("send"), [["我回來了"]]);
  }],
  ["手指按在對話框上是要捲動，不算摸", () => {
    const b = bridge(), p = open({ abao: b }), page = p.$("p-chat"), at = x => ({ clientX: x, clientY: 300, target: p.$("thread") });
    page.fire("pointerdown", at(100)); [120, 140, 160].forEach(x => { page.fire("pointermove", at(x)); p.tick(50); }); page.fire("pointerup", at(160));
    p.say("往上看看"); assert.deepStrictEqual(b.did("send"), [["往上看看"]]);
  }],
  ["自己換的紙會記住，下次打開還是那一張", () => {
    const store = {}, p = open({ abao: bridge(), storage: store }); p.$("paper").click(); p.$("paper").click();
    const skin = p.doc.documentElement.dataset.skin; assert.strictEqual(open({ abao: bridge(), storage: store }).doc.documentElement.dataset.skin, skin);
  }],
  ["在一般瀏覽器打開（沒有手機那座橋）→ 不會整頁壞掉", () => { const p = open(); p.say("測試"); p.tick(5000); assert.strictEqual(p.text("state"), "在這裡"); }],
]);
