/** 首頁的即時語音（按「聊」）：通行證、接通、斷線、字幕紀錄、交代動手的事。不連網路、不開真的麥克風。跑法：node voice.test.js */
"use strict";
const assert = require("assert");
const { open, bridge, run } = require("./fake_page.js");
const NOW = Date.UTC(2026, 0, 5, 1, 0, 0), MIN = 60000;
const PASS = { value: "ek_test_pass", expires_at: NOW / 1000 + 600, max_min: 20 };

/** 打開首頁，附上假的麥克風和假的 WebRTC。回 {p, b, rtc}；rtc 記著開了幾次麥克風、停了沒、送了什麼。 */
function phone({ pass = PASS, sdp = () => "answer-sdp", micFails = false, ...over } = {}) {
  const rtc = { mics: 0, stopped: 0, sent: [], pc: null, dc: null };
  class RTCPeerConnection {
    constructor() { rtc.pc = this; this.connectionState = "new"; }
    addTrack() {}
    createDataChannel() { return (rtc.dc = { send: s => rtc.sent.push(JSON.parse(s)), close() {} }); }
    async createOffer() { return { type: "offer", sdp: "offer-sdp" }; }
    async setLocalDescription() {}
    async setRemoteDescription(d) { rtc.remote = d; this.connectionState = "connected"; }
    close() { this.connectionState = "closed"; }
  }
  const track = { stop() { rtc.stopped++; } };
  const navigator = { mediaDevices: { async getUserMedia() { rtc.mics++; if (micFails) throw new Error("麥克風被擋"); return { getTracks: () => [track] }; } } };
  const b = bridge({ rt: () => (pass ? JSON.stringify(pass) : ""), rtSdp: sdp, rtLog: () => {}, rtTool: () => true, awake: () => {}, ...over });
  return { p: open({ now: NOW, abao: b, extra: { RTCPeerConnection, navigator } }), b, rtc };
}
async function call(o) { const x = phone(o); x.p.$("vcall").click(); await x.p.settle(); return x; }
const from = (x, e) => x.rtc.dc.onmessage({ data: JSON.stringify(e) });
const heard = (x, s) => from(x, { type: "conversation.item.input_audio_transcription.completed", transcript: s });
const reply = (x, id, s, status = "completed", output = []) => { if (s) from(x, { type: "response.output_audio_transcript.done", response_id: id, transcript: s }); from(x, { type: "response.done", response: { id, status, output } }); };
const logs = x => x.b.did("rtLog").map(a => JSON.parse(a[0])).map(r => [r.her, r.abao]);

run("voice.test.js", [
  ["★ 沒有通行證 → 講清楚要誰送、做法在哪，麥克風不開（送通行證那一支沒有附，說「等一下就會來」的話，人會一直等）", async () => {
    const x = await call({ pass: null }); assert.match(x.p.text("state"), /還沒拿到通行證.*電腦送.*realtime-voice\.md/); assert.doesNotMatch(x.p.text("state"), /分鐘/); assert.strictEqual(x.rtc.mics, 0); assert.strictEqual(x.p.$("vc").hidden, true);
  }],
  ["通行證剩不到一分鐘 → 也當沒有", async () => {
    const x = await call({ pass: { ...PASS, expires_at: NOW / 1000 + 30 } }); assert.match(x.p.text("state"), /還沒拿到通行證/); assert.strictEqual(x.rtc.mics, 0);
  }],
  ["接通：拿通行證去換連線、打開通話列、螢幕保持亮著", async () => {
    const x = await call(); assert.deepStrictEqual(x.b.did("rtSdp"), [["offer-sdp", "ek_test_pass", ""]]);
    assert.deepStrictEqual({ ...x.rtc.remote }, { type: "answer", sdp: "answer-sdp" }); assert.strictEqual(x.p.$("vc").hidden, false);
    assert.match(x.p.text("vcs"), /在聽妳說/); assert.deepStrictEqual(x.b.did("awake"), [[true]]);
  }],
  ["計時會走，聊到上限自己收", async () => {
    const x = await call({ pass: { ...PASS, max_min: 2 } }); x.p.tick(65000); assert.strictEqual(x.p.text("vct"), "1:05");
    x.p.tick(2 * MIN); assert.strictEqual(x.p.$("vc").hidden, true); assert.match(x.p.text("state"), /聊了 2 分鐘/); assert.strictEqual(x.rtc.stopped, 1);
  }],
  ["★ 接不通 → 說原因，麥克風一定關掉", async () => {
    const x = await call({ sdp: () => "ERR 401" }); assert.match(x.p.text("state"), /接不通：ERR 401/); assert.strictEqual(x.p.$("vc").hidden, true); assert.strictEqual(x.rtc.stopped, 1);
  }],
  ["不給麥克風 → 也不會卡在「接通中」", async () => { const x = await call({ micFails: true }); assert.match(x.p.text("state"), /接不通：麥克風被擋/); assert.strictEqual(x.p.$("vc").hidden, true); }],
  ["★ 講到一半線斷了 → 畫面說斷了，不會還寫著在聽", async () => {
    const x = await call(); x.rtc.pc.connectionState = "failed"; x.rtc.pc.onconnectionstatechange();
    assert.match(x.p.text("state"), /通話斷線了/); assert.strictEqual(x.p.$("vc").hidden, true); assert.strictEqual(x.rtc.stopped, 1);
  }],
  ["按掛斷、或再按一次「聊」→ 都會收線關麥克風", async () => {
    for (const id of ["vcx", "vcall"]) { const x = await call(); x.p.$(id).click(); await x.p.settle(); assert.match(x.p.text("state"), /聊完了/); assert.strictEqual(x.rtc.stopped, 1); assert.strictEqual(x.rtc.mics, 1); }
  }],
  ["一來一回記成一筆：人說了什麼、阿寶回了什麼", async () => {
    const x = await call(); heard(x, "明天會下雨嗎"); reply(x, "r1", "下午可能會，帶把傘"); assert.deepStrictEqual(logs(x), [["明天會下雨嗎", "下午可能會，帶把傘"]]); assert.match(x.p.text("vcl"), /帶把傘/);
  }],
  ["★ 阿寶講到一半被打斷 → 那半句不記", async () => {
    const x = await call(); heard(x, "講個故事"); reply(x, "r1", "從前從前有一隻", "cancelled"); heard(x, "算了先不要"); reply(x, "r2", "好，等妳想聽再說");
    assert.deepStrictEqual(logs(x), [["講個故事 算了先不要", "好，等妳想聽再說"]]);
  }],
  ["背景雜音被聽成很短的外文 → 不記；長一點的外文照記", async () => {
    const x = await call(); heard(x, "네"); reply(x, "r1", "嗯？"); heard(x, "How do I say this in English"); reply(x, "r2", "慢慢說");
    assert.deepStrictEqual(logs(x), [["", "嗯？"], ["How do I say this in English", "慢慢說"]]);
  }],
  ["掛斷時還有一句沒等到回答 → 那一句也留下", async () => { const x = await call(); heard(x, "最後一句先記著"); x.p.$("vcx").click(); assert.deepStrictEqual(logs(x), [["最後一句先記著", ""]]); }],
  ["★ 要動手的事 → 走打字那條路送回家，而且同一件只送一次", async () => {
    const x = await call(), args = JSON.stringify({ text: "把燈關掉" });
    from(x, { type: "response.function_call_arguments.done", name: "hand_to_home", call_id: "c1", arguments: args });
    reply(x, "r1", "", "completed", [{ type: "function_call", name: "hand_to_home", call_id: "c1", arguments: args }]);
    assert.deepStrictEqual(x.b.did("send"), [["把燈關掉"]]);
    assert.strictEqual(x.rtc.sent.length, 2); assert.strictEqual(x.rtc.sent[0].item.call_id, "c1"); assert.deepStrictEqual(JSON.parse(x.rtc.sent[0].item.output), { ok: true }); assert.strictEqual(x.rtc.sent[1].type, "response.create");
  }],
  ["送不回家 → 老實回 ok:false，不會假裝做好了", async () => {
    const x = await call({ send: () => false }); from(x, { type: "response.function_call_arguments.done", name: "hand_to_home", call_id: "c1", arguments: JSON.stringify({ text: "關燈" }) });
    assert.deepStrictEqual(JSON.parse(x.rtc.sent[0].item.output), { ok: false });
  }],
  ["查東西：交給手機去查，查回來才接著講", async () => {
    const x = await call(), args = JSON.stringify({ q: "天氣" }); from(x, { type: "response.function_call_arguments.done", name: "search_web", call_id: "c2", arguments: args });
    assert.deepStrictEqual(x.b.did("rtTool"), [["c2", "search_web", args]]); assert.match(x.p.text("vcs"), /查一下/); assert.strictEqual(x.rtc.sent.length, 0);
    x.p.box.rtToolDone("c2", "晴，二十度"); assert.strictEqual(x.rtc.sent[0].item.output, "晴，二十度");
  }],
  ["查不了、或沒有的工具 → 直接說沒有，不讓對話卡住", async () => {
    const x = await call({ rtTool: () => false }); from(x, { type: "response.function_call_arguments.done", name: "recall", call_id: "c3", arguments: "{}" });
    from(x, { type: "response.function_call_arguments.done", name: "buy_something", call_id: "c4", arguments: "{}" });
    assert.deepStrictEqual(x.rtc.sent.filter(m => m.item).map(m => m.item.output), ["這支手機查不了。", "沒有這個工具。"]);
  }],
  ["雲端回報錯誤 → 顯示出來", async () => { const x = await call(); from(x, { type: "error", error: { message: "rate limited" } }); assert.match(x.p.text("vcs"), /出了點狀況：rate limited/); }],
]);
