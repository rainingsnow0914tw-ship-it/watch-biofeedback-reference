/**
 * 假的瀏覽器：把首頁 index.html 裡那段程式放進 node 跑，不用手機、不用裝任何套件。
 * 三支 *.test.js 共用。只做首頁真的用到的那幾樣（找元素、按鈕、計時器、localStorage），不是完整的瀏覽器。
 *
 * 為什麼不直接把函式抄出來測：抄一份就會跟真的那份走散。這裡讀的就是要裝進手機的那個檔。
 * 時間是假的（page.tick 往前推），所以「等 45 秒沒回」這種事不用真的等。
 */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const HOME = path.join(__dirname, "..", "..", "main", "assets", "home", "index.html");
const VOID = new Set(["img", "input", "meta", "link", "br", "path", "rect", "circle", "line", "polyline"]);

class El {
  constructor(tag, doc) {
    this.tagName = tag.toUpperCase(); this.tag = tag; this.doc = doc; this.parent = null; this.nodes = []; this.attrs = {}; this.on = {};
    this.dataset = {}; this.value = ""; this.hidden = false; this.disabled = false; this.className = ""; this.src = ""; this.scrollTop = 0; this.scrollHeight = 0;
    const st = { setProperty(k, v) { this[k] = v; } }; this.style = st;
    const me = this;
    this.classList = {
      list: () => me.className.split(/\s+/).filter(Boolean),
      contains(c) { return this.list().includes(c); },
      add(c) { if (!this.contains(c)) me.className = this.list().concat(c).join(" "); },
      remove(c) { me.className = this.list().filter(x => x !== c).join(" "); },
      toggle(c, on) { (on === undefined ? !this.contains(c) : on) ? this.add(c) : this.remove(c); },
    };
  }
  get children() { return this.nodes.filter(n => n instanceof El); }
  get firstChild() { return this.nodes[0] || null; }
  get textContent() { return this.nodes.map(n => (n instanceof El ? n.textContent : n)).join(""); }
  set textContent(s) { this.nodes.forEach(n => { if (n instanceof El) n.parent = null; }); this.nodes = s === "" ? [] : [String(s)]; }
  appendChild(n) { if (n.parent) n.remove(); n.parent = this; this.nodes.push(n); return n; }
  remove() { if (this.parent) { this.parent.nodes = this.parent.nodes.filter(x => x !== this); this.parent = null; } }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); if (k === "class") this.className = String(v); if (k === "hidden") this.hidden = true; if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); if (k === "src") this.src = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); }
  fire(k, e) { (this.on[k] || []).forEach(f => f(e)); }
  /** 按下去：按鈕關著就跟真的一樣沒反應；在 form 裡的 submit 鈕會送出表單。 */
  click() { if (this.disabled) return; if (this.onclick) this.onclick({ target: this }); }
  walk(f) { for (const c of this.children) { f(c); c.walk(f); } }
  is(sel) { return sel.startsWith(".") ? this.classList.contains(sel.slice(1)) : sel.startsWith("[") ? sel.slice(1, -1) in this.attrs : this.tag === sel; }
  closest(sel) { const L = sel.split(",").map(s => s.trim()); for (let e = this; e; e = e.parent) if (L.some(s => e.is(s))) return e; return null; }
  select() {} blur() {} focus() {}
}

/** 只認得首頁這種寫法的 HTML（引號或沒引號的屬性、svg 的自我結束標籤）。 */
function parse(html, doc) {
  const root = new El("html", doc), stack = [root];
  const re = /<!--[\s\S]*?-->|<!doctype[^>]*>|<(\/?)([a-z][a-z0-9]*)((?:\s+[^\s=>\/]+(?:=(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*(\/?)>|([^<]+)/gi;
  let m;
  while ((m = re.exec(html))) {
    const top = stack[stack.length - 1];
    if (m[5] !== undefined) { if (m[5].trim()) top.nodes.push(m[5]); continue; }
    if (!m[2]) continue;
    const tag = m[2].toLowerCase();
    if (m[1]) { for (let i = stack.length - 1; i > 0; i--) if (stack[i].tag === tag) { stack.length = i; break; } continue; }
    if (tag === "html") continue;
    const e = new El(tag, doc);
    for (const a of m[3].matchAll(/([^\s=]+)(?:=(?:"([^"]*)"|'([^']*)'|(\S+)))?/g)) e.setAttribute(a[1].toLowerCase(), a[2] ?? a[3] ?? a[4] ?? "");
    top.appendChild(e);
    if (tag === "script" || tag === "style") { const end = html.indexOf("</" + tag, re.lastIndex); e.nodes.push(html.slice(re.lastIndex, end)); re.lastIndex = html.indexOf(">", end) + 1; continue; }
    if (!VOID.has(tag) && !m[4]) stack.push(e);
  }
  return root;
}

/**
 * 打開首頁。abao＝手機 App 給網頁的那座橋（window.Abao）；不給就是「在一般瀏覽器裡打開」。
 * extra＝要多放進網頁環境的東西（例如假的 RTCPeerConnection）。now＝假時鐘從幾點開始。
 */
function open({ abao, extra = {}, now = Date.UTC(2026, 0, 5, 1, 0, 0), storage = {} } = {}) {
  const doc = { hidden: false, on: {} };
  const root = parse(fs.readFileSync(HOME, "utf8").replace(/\r\n/g, "\n"), doc);
  const all = f => { const r = []; root.walk(e => { if (f(e)) r.push(e); }); return r; };
  const clock = { now, seq: 0, jobs: new Map() };
  const add = (f, ms, every) => { const id = ++clock.seq; clock.jobs.set(id, { f, at: clock.now + Math.max(0, ms || 0), every }); return id; };
  class FakeDate extends Date { constructor(...a) { if (a.length) super(...a); else super(clock.now); } static now() { return clock.now; } }
  const lines = [];
  Object.assign(doc, {
    documentElement: root, body: all(e => e.tag === "body")[0],
    getElementById: id => all(e => e.id === id)[0] || null,
    createElement: tag => new El(tag, doc),
    querySelectorAll: sel => (sel.startsWith("[") ? all(e => e.is(sel)) : (([a, b]) => all(e => e.is(b) && e.closest(a) && e !== e.closest(a)))(sel.split(/\s+/))),
    addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); },
    execCommand: () => true,
  });
  const box = {
    document: doc, Date: FakeDate, console: { log: (...a) => lines.push(a.join(" ")), warn() {}, error() {} },
    setTimeout: (f, ms) => add(f, ms), setInterval: (f, ms) => add(f, ms, ms), clearTimeout: id => clock.jobs.delete(id), clearInterval: id => clock.jobs.delete(id),
    localStorage: { getItem: k => (k in storage ? storage[k] : null), setItem: (k, v) => { storage[k] = String(v); } },
    Event: class { constructor(type) { this.type = type; } preventDefault() {} }, navigator: {}, ...extra,
  };
  box.window = box; if (abao) box.Abao = abao;
  vm.createContext(box);
  vm.runInContext("Math.random = () => 0.5", box);      // 每次跑都一樣
  vm.runInContext(all(e => e.tag === "script").map(e => e.nodes[0]).join("\n"), box, { filename: "home/index.html" });
  const page = {
    box, doc, clock, storage, $: doc.getElementById, all,
    text: id => doc.getElementById(id).textContent,
    /** 時間往前走 ms 毫秒：到點的計時器照順序響。 */
    tick(ms) {
      const end = clock.now + ms;
      for (;;) {
        let best = null; for (const [id, j] of clock.jobs) if (j.at <= end && (!best || j.at < best[1].at)) best = [id, j];
        if (!best) break;
        const [id, j] = best; clock.now = Math.max(clock.now, j.at);
        if (j.every) j.at = clock.now + Math.max(1, j.every); else clock.jobs.delete(id);
        j.f();
      }
      clock.now = end;
    },
    /** 讓 async 的部分跑完（不動時鐘）。 */
    async settle() { for (let i = 0; i < 20; i++) await new Promise(r => setImmediate(r)); },
    tab(name) { all(e => e.tag === "button" && e.dataset.p === name)[0].click(); },
    say(t) { page.$("txt").value = t; page.$("form").onsubmit({ preventDefault() {} }); },
    button: (within, label) => { let r = null; within.walk(e => { if (!r && e.tag === "button" && e.textContent.startsWith(label)) r = e; }); return r; },
  };
  return page;
}

/** 手機那座橋的替身：把網頁叫了什麼全部記下來。給 over 換掉其中幾個。 */
function bridge(over = {}) {
  const calls = [];
  const rec = (name, ret) => (...a) => { calls.push([name, ...a]); return typeof ret === "function" ? ret(...a) : ret; };
  const b = { home: () => "{}", history: () => "[]", body: () => "{}", pic: () => "", send: rec("send", true), mic: rec("mic", true), buzz: rec("buzz"), ready: rec("ready"), lamp: rec("lamp", "{}"), answer: rec("answer", true) };
  for (const [k, v] of Object.entries(over)) b[k] = typeof v === "function" ? (...a) => { calls.push([k, ...a]); return v(...a); } : v;
  b.calls = calls; b.did = name => calls.filter(c => c[0] === name).map(c => c.slice(1));
  return b;
}

/** 一條一條跑，印 PASS／FAIL；有一條沒過，結束碼就不是 0。 */
async function run(title, cases) {
  let ok = 0;
  for (const [name, f] of cases) {
    try { await f(); ok++; console.log("PASS " + name); } catch (e) { console.log("FAIL " + name + "\n     " + String((e && e.message) || e).split("\n").slice(0, 6).join("\n     ")); }
  }
  console.log(`${title}: ${ok}/${cases.length} passed`);
  if (ok !== cases.length) process.exitCode = 1;
}

module.exports = { open, bridge, run };
