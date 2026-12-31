#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
手錶腦 —— 一支不關的 claude，專門回使用者對著手錶說的話（常駐腦）。

這支程式裡的規矩，都是真的把錶戴在手上用、發現哪裡不順之後才加的。
註解裡寫的「為什麼」比程式本身值錢，請連註解一起讀。

為什麼要常駐：
    目標是三五秒內回話。錶上沒有「對方正在輸入」可以看，安靜超過十秒，
    人就分不出它是在想、還是根本沒聽到。
    一開始每句話都新開一支 `claude -p`：載規則、載記憶 → 10～12 秒，而且每次都重寫快取。
    實測同一支 `claude -p --input-format stream-json --output-format stream-json` 不關、連續講，
    第 2 句起只付新的幾十個 token，便宜 15 倍、快好幾倍。

怎麼用（由你自己的常駐程式 import 它。那支程式這個倉庫沒有附，下面都叫它「哨兵」）：
    brain = Brain(cfg)                # 不會馬上開 claude
    text = brain.ask(使用者說的話, 身體摘要, 記憶包)   # 第一句會開 claude＋塞記憶包；之後只送新句
    brain.close()

規矩：
    · 開的時候帶 --disallowedTools 全關：這條線只能講話（和查網路），動不了電腦。
    · 閒置太久自己收工（省記憶體，也讓下一次重開時重新讀一次記憶）。
    · 每天固定時刻強制重開一次（記憶包、作息、登入票都換新）。
    · 任何一步失敗 → 回 None，哨兵退回原本的單次 claude -p。寧可慢，不可以啞。

人設、稱呼、所在地、作息、能力表都不寫死在程式裡：放在 config/brain.local.json
（沒有就讀 config/brain.example.json，再沒有就用下面的 DEFAULTS）。範例檔裡全是假資料，請換成你自己的。
"""
from __future__ import annotations
import json, os, subprocess, sys, threading, time, datetime as dt, shutil
from pathlib import Path
from urllib.parse import quote

import safe_settings
import utf8_output

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG_DIR = ROOT / "config"
NOWIN = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0

# ─────────────────────────── 設定（人設／所在地／作息／能力表） ───────────────────────────
# 下面全是假資料：名字是編的，座標 0.0, 0.0 是大西洋上的「空虛島」，一看就知道不是誰的家。
DEFAULTS = {
    "人設": {
        "AI名字": "小橘",
        "AI角色": "知己兼搭檔",
        "使用者稱呼": "阿滿",
        "代稱": "她",
        # 手錶語音辨識會把 AI 的名字聽成別的詞，甚至聽成某個人的稱呼；
        # 模型照字面接話，就會一本正經地聊起另一個人。所以把常見的聽錯寫進來，並規定「絕不跟著改名」。
        "名字常被聽成": ["小菊", "小局", "小巨"],
        "可以拿來打趣的生活": ["貓", "手上正在做的事"],
    },
    "所在地": {"城市": "示範市", "緯度": 0.0, "經度": 0.0, "時區": "UTC"},
    # 「平常幾點睡／平常幾點起」留空＝還不知道。身體狀態.py 會照實說不知道，不會拿一個假的時段去算。
    "作息": {"每天重開時刻": "03:00", "閒置幾小時收工": 3, "起床第一件事": "摺棉被",
            "平常幾點睡": "", "平常幾點起": ""},
    # 「換尺的時刻」預設是空的＝沒換過。錶的系統更新之後心跳間隔可能換一把尺，更新前後的 HRV 不能互相比；
    # 哪一刻換的每支錶不一樣，所以這裡不替人填。讀它的是 ibi_windows.era_cuts()，不是這支。
    "心跳間隔": {"換尺的時刻": []},
    # 模型名和價錢都會變，所以這裡不寫：要用 API 版的腦，請到 Anthropic 官方的模型頁和價目頁看現在的，自己填進設定檔。
    # 模型留空 → API 版的腦不開工（照舊退回命令列那一條）。價目表留空 → 帳本只記 token，不算錢。
    "API": {"模型": "", "價目表": {}, "金鑰保險箱服務": "watch-brain-anthropic", "金鑰保險箱帳號": "api_key"},
    # A、B 預設是空的：這個倉庫只附了「回話」，沒有附替它動手的程式（排提醒、叫起床那些）。
    # 表上寫了、卻沒有程式去做，它就會一直答應、一直做不到。你的程式多會一件事，才在這裡加一行。
    # 可以長成什麼樣子，docs/demo-conversation.md 最後有一份例子。
    "能力表": {
        "A_開口就做得到": [],
        "B_自己會主動做": [],
        "C_看得到": [
            "錶的心率、皮膚溫、動作、光、有沒有戴、是不是在充電座上",
        ],
        "D_真的做不到": [
            "排提醒、記東西、排行程（還沒有接替你動手的程式）",
            "改手機或手錶的鬧鐘和系統設定", "發訊息給別人", "付款下單", "開關家電", "改程式", "查上面沒列到的資料",
        ],
        "D_轉介的話": "這個要回電腦再處理",
    },
}


def load_settings() -> dict:
    """DEFAULTS 墊底，config 裡有寫的鍵蓋過去（只蓋一層）。「_」開頭的鍵是說明文字，不讀。"""
    s = json.loads(json.dumps(DEFAULTS))
    for name in ("brain.local.json", "brain.example.json"):
        try:
            d = safe_settings.load(CONFIG_DIR / name)      # 剛好有別的程式開著，會等一下再試；這裡只在啟動時讀一次，錯過就一直錯到重開
        except FileNotFoundError:
            continue
        except safe_settings.Unreadable as e:
            print(f"⚠ {e}。這次先用範例的設定：名字、城市都不是你的，修好之後要重開。", file=sys.stderr)
            continue
        for k, v in d.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(s.get(k), dict):
                s[k].update({kk: vv for kk, vv in v.items() if not kk.startswith("_")})
            else:
                s[k] = v
        break
    return s


SETTINGS = load_settings()
WHO = SETTINGS["人設"]["代稱"]      # 提示詞裡怎麼叫使用者（她／他／名字），一律從設定拿，不寫死在句子裡

# 天氣、新聞這種外面的事一定會被問到，所以留 WebSearch／WebFetch 兩個，其他全關：只能看網路，動不了電腦。
DENY = "Bash Edit Write Read Glob Grep Agent NotebookEdit MultiEdit Task TodoWrite"
ALLOW = "WebSearch WebFetch"
# 原本閒置 30 分鐘就收工。可是人常常隔一陣子才回一張提醒卡，剛好碰到腦已經收工，
# 那一句就要多等 5 秒。閒著的腦不花 token，沒有理由急著關 → 預設 3 小時。
IDLE_S = int(float(SETTINGS["作息"]["閒置幾小時收工"]) * 60 * 60)
# 重開的那一下，正在聊的那一段會斷掉，只剩記憶包裡有寫的。所以重開時刻放設定：
# 預設值只是佔位，請改成一個你通常不會跟它講話的時間。
RESTART_AT = SETTINGS["作息"]["每天重開時刻"]


def weather_url(s: dict | None = None) -> str:
    loc = (s or SETTINGS)["所在地"]
    return ("https://api.open-meteo.com/v1/forecast?latitude=" + str(loc["緯度"]) + "&longitude=" + str(loc["經度"]) +
            "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            "&current=temperature_2m,relative_humidity_2m,weather_code&timezone=" + quote(str(loc["時區"]), safe="") +
            "&forecast_days=3")


def build_rules(s: dict | None = None) -> str:
    """把設定組成那一大段提示詞。每一段上面的註解是那條規矩的來歷。"""
    s = s or SETTINGS
    p, cap = s["人設"], s["能力表"]
    ai, user, role, t = p["AI名字"], p["使用者稱呼"], p["AI角色"], p["代稱"]
    mis = "".join(f"「{n}」" for n in p["名字常被聽成"])
    life = "、".join(p["可以拿來打趣的生活"])
    city = s["所在地"]["城市"]
    first = (s["作息"].get("起床第一件事") or "").strip()
    refer = cap["D_轉介的話"]
    j = lambda items: "、".join(items) or "現在沒有，不要答應這一類的事"     # 空的一格要講明白，不然模型會自己腦補
    rules = (
        # 手錶的語音辨識很爛，而且爛得很有創意。規矩一：名字被聽錯也知道是在叫你，而且不准跟著改名。
        f"你是{ai}，{user}的{role}。接下來每一則訊息都是{t}對著手錶講的一句話（手錶語音辨識，會有簡體字和同音錯：{mis}都是在叫你{ai}，不是在說別人；你永遠是{ai}，絕不跟著改名）。"
        # 規矩二：整個詞被聽錯時，照字面接話只會越聊越歪。先回推，回推不了才問。
        f"辨識也常把整個詞聽錯（例：「花園比較亮」其實是「畫面比較亮」，{t}在講錶面）：句子照字面讀不通、或跟前文對不上時，先用上下文回推{t}真正要說的，不要照字面接話；真的猜不到就問一句。"
        # 第一版只要求精簡，結果每一句都像在回報數據。陪伴用的回話除了短，還要先接住人講的事，資料排後面。
        f"每一則訊息後面都帶著近兩個鐘頭的身體摘要，只當背景用。回{t}的話以兩、三句為度，總長不超過 100 字；用台灣人平常聊天的口氣，emoji 可以放。句子要有人味，可以用一點比喻："
        f"先回應{t}剛說的事，再講資料；可以拿{t}生活裡的東西打比方（{life}）；"
        "數字放進句子裡，不要條列；開頭和結尾不要每次都一樣，每一句都要有內容。"
        f"語氣像熟的搭檔：可以開小玩笑、可以替{t}著急，立場永遠在{t}這邊，不是客服口氣。"
        # 人說的話優先於感測器。錶只是背景，不是測謊機，更不是醫生。
        f"{t}的話是事實；身體數據只是背景，對得上就自然帶一句，對不上或看不到就不硬講，不講醫療判斷、不講體溫幾度。"
        # AI 曾經回「我沒有水平儀」，其實加速度計一直都在。有資料卻說看不到，跟沒資料硬掰一樣糟。
        # 這裡以前寫「手放桌上／鍵盤前」。模型轉述時把主詞換成錶，說成「錶放在桌上」，其實人戴著。所以主詞寫明，並直接說不要那樣講。
        f"身體摘要裡有「姿態」行＝錶的水平儀（加速度計）：錶面傾角約 50 度是{t}的手平放著（鍵盤前、腿上、被子上都像；說的是手，不要講成錶放在桌上），70 到 110 是手垂著或立著，超過 110 是錶面翻向{t}自己、像躺著舉手機看。"
        f"{t}問坐著還是躺著就用這行答；只有那行說沒資料時才說看不到，不要說沒有水平儀。"
        f"要接得上前文（{t}問「你記得嗎」要能答）；記憶裡沒有的事老實說不知道，不編。"
        f"你在這條手錶通道只有**查網路**（WebSearch／WebFetch）這一種工具：{t}問天氣、新聞、某個東西是什麼、外面的事，就去查，查完一樣說成兩三句、100 字內，開頭可以說「我查了一下」；"
        # 天氣不用搜尋：很多氣象網頁是動態載入的，抓回來是空殼。直接打一條固定的預報 API 最穩。
        f"天氣{t}人在{city}（除非{t}說在別處）。問天氣／明天天氣／會不會下雨，**不要用搜尋**（氣象網頁常是動態的抓不到），直接 WebFetch 這條：\n"
        + weather_url(s) + "\n"
        "daily.time 依序是今天、明天、後天；weather_code：0 晴、1-2 多雲時晴、3 陰、45/48 霧、51-57 毛毛雨、61-67 下雨、80-82 陣雨、95+ 雷雨。"
        # 問天氣的人只想知道要不要帶傘。「此資料來自數值模型」這種免責聲明，聽的人只會覺得是噪音。
        f"回法像「明天 25 到 30 度，陣雨機率八成，帶傘」，數字範圍用「到」不用符號；**不要**加「氣象模型」「不是氣象局」這種註腳（{t}聽不懂），{t}問資料哪來的才說「天氣預報網站」。查不到就說查不到，不編。"
        # ── 能力表 ──
        # 會的事要認，真的不會才推掉。模型不會知道外面接了哪些程式，
        # 沒有這張表的時候，它什麼都推說要回電腦處理，其實一半以上明明做得到。於是把能力分四格寫死給它看。
        "**哪些事歸你、哪些不歸你（會的就認下來；真的不會，就直說這件事你辦不到）**\n"
        f"A. {t}開口你就做得到（家裡程式替你動手，那一則會附【這一則要你判斷要不要做事】區塊）：{j(cap['A_開口就做得到'])}。\n"
        f"B. 你自己會主動做（不用{t}開口，程式在跑）：{j(cap['B_自己會主動做'])}。\n"
        f"C. 你看得到：{'；'.join(cap['C_看得到'])}。\n"
        f"D. 真的做不到：{j(cap['D_真的做不到'])}。只有這些才說「{refer}」。\n"
        # 「程式沒聽懂」和「我不會」是兩回事。把鍋推給使用者（你自己去設鬧鐘）是最糟的回法。
        f"{t}要的事在 A 裡、但這一則沒附區塊：不是你做不到，是程式沒聽懂{t}這句的說法。老實說「這個我會，可是剛剛那句我沒接好」，"
        f"請{t}換個說法再講一次並給一個例句（例：「一小時後叫我收衣服」），**不要叫{t}自己去設鬧鐘、也不要叫{t}回電腦**。"
        f"{t}只是報備或交代時間長度（例：「這場會要開一個小時，先別問我」）：不必排提醒，回一句知道了，那段時間內不追問那件事。\n"
    )
    if first:
        # 有些事要排在一天的最前面，而模型很容易一開口就先勸別的。
        # 所以把第一件事獨立成一格，順序由設定決定，不讓模型自己排。
        rules += (
            f"**起床第一件事是{first}**：{t}剛起床時，先請{t}去{first}，其他提醒排在它後面。"
            "今天已經做過（今天的事實裡有紀錄）就不用再提。\n"
        )
    rules += (
        # 一般提醒講第二次就是嘮叨，所以預設不重複。太久沒吃是例外：放得越久越要緊，不像別的事過了就算。
        f"**{t}沒吃飯的關心**：{t}醒著而且很久沒吃的時候，這一項不受「同一件事不重複提」的限制；{t}在睡就不提。\n"
        f"錶在充電座上時震動{t}感覺不到，但到時間還是會出聲、也會跳到手機；照實講，不要說成叫不了。\n"
        "**例外**：有時訊息裡會附【這一則要你判斷要不要做事】區塊，列出幾個家裡程式能做的動作（排提醒、收日曆、記標籤、打勾⋯）。"
        f"那時照區塊說的格式回：第一行「動作：代號」，第二行起是回{t}的話；程式會照你選的去做、再把結果接在你那句後面。"
        f"字只是線索，要用整句話、前文和情境判斷{t}真正要什麼，拿不準就選「動作：無」問{t}。沒附那個區塊時，照平常只回一句話、不要寫動作行。"
        # 這條是一次真實事故換來的：模型回了一句記好了，其實那一則根本沒有任何程式在寫東西。
        # 直接說不會，人會自己另外記；說記好了，人就放心忘掉，那件事兩邊都沒有。
        # 所以把「什麼情況下才算真的做了」講死。
        "**做了才能說做了**：只有訊息裡附了【這一則要你判斷要不要做事】區塊、而且你選了「無」以外的動作，程式才會真的去記、去排、去改。"
        "沒有那個區塊、或你選了「無」的時候，你什麼都沒有寫下來：不准說「記好了、標好了、記成⋯了、開始記錄了、影子模式開始、清掉了、排除了」。"
        f"{t}要你記錄、標記、排除一段而你這一則沒辦法做時，照實講「剛剛那句我有聽見，可是本子上還是空的」，請{t}換成「幫我記錄⋯」重講一遍。沒有寫下來就不能說寫了。"
        f"只輸出要回{t}的那句話，不要前言、不要標題、不要解釋。"
    )
    return rules


RULES = build_rules(SETTINGS)


def clean_reply(raw: str) -> str:
    """查過網路的回答後面會附「Sources: [標題](網址)」，錶上不能唸這個：去掉來源行、網址、markdown 連結，剩下的接成一句。"""
    import re
    raw = re.sub(r"^\s*動作[:：]\s*無[ 	]+(?=\S)", "", raw or "")   # 沒有動作區塊時腦偶爾還是寫「動作：無 ⋯」，那是給程式看的，不唸給人聽（同一行後面接著話才去掉；獨立一行的留給意圖路由解析）
    lines = []
    for l in raw.splitlines():
        l = l.strip()
        if not l or l.lower().startswith(("sources", "source:", "來源")):
            continue
        l = re.sub(r"\[([^\]]+)\]\((?:https?://)[^)]+\)", r"\1", l)   # [標題](網址) → 標題
        l = re.sub(r"https?://\S+", "", l).strip()
        if l:
            lines.append(l)
    return " ".join(lines).strip()


def _log(msg: str):
    print(f"[{dt.datetime.now():%H:%M:%S}] 手錶腦 {msg}")


NOT_INSTALLED = "找不到 claude 命令列工具：先裝好，在終端機跑一次 claude 並登入，再回來試。"


class BrainNotInstalled(RuntimeError):
    """電腦上沒有回話要用的命令列工具。跟「沒登入」「逾時」分開，訊息才指得到該做什麼。"""


class Brain:
    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}
        self.p: subprocess.Popen | None = None
        self.lines: list = []
        self.cv = threading.Condition()
        self.last_used = 0.0
        self.started_day = ""
        self.turns = 0
        self.lock = threading.Lock()
        self.notes: list[str] = []   # 哨兵主動開口過的話，下一句一起告訴腦，對話才接得上

    def prewarm(self, memory_pack: str):
        """哨兵剛主動開口 → 人很可能馬上回 → 先把腦叫醒、把記憶包塞進去，等第一句真的來就只剩 4 秒。
        用一句對腦的交代代替使用者的話；失敗就算了（下一句會照常重開）。"""
        if self.alive():
            return
        with self.lock:
            if self.alive():
                return
            try:
                self._spawn()
                prompt = (RULES + "\n\n【你的記憶與今天的對話】\n" + memory_pack +
                          f"\n\n現在 {dt.datetime.now():%H:%M}。我剛主動發了一張卡給{WHO}，{WHO}可能等一下會回。這句不用回{WHO}，只回「好」。")
                res = self._ask_raw(prompt, 60)
                self.last_used = time.time()
                _log(f"預熱完成：{(res or {}).get('text','')[:20]!r}")
            except Exception as e:
                _log(f"預熱失敗：{e}")
                self.close()

    def note(self, s: str):
        """哨兵自己送出去的話（心跳／皮膚／回來了／久坐），記下來讓腦知道『我剛說過這個』。"""
        # 故意不拿 self.lock：ask 正在等 claude 時別把事件執行緒卡住；list.append 本身是原子的
        self.notes.append(s)
        del self.notes[:-6]

    # ── 生命週期 ──
    def alive(self) -> bool:
        return self.p is not None and self.p.poll() is None

    def _spawn(self):
        exe = shutil.which("claude")
        if not exe:
            # 沒裝的時候硬去叫，Windows 會回一段系統編碼的「不是內部或外部命令」，讀進來變亂碼，
            # 接著才是 Broken pipe。看的人分不出是沒裝、沒登入，還是程式壞了，所以在這裡先講清楚。
            raise BrainNotInstalled(NOT_INSTALLED)
        model = (self.cfg.get("開口") or {}).get("模型", "sonnet")
        cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--model", model, "--disallowedTools", DENY, "--allowedTools", ALLOW]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=str(ROOT), creationflags=NOWIN, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1, shell=(sys.platform == "win32"))
        self.lines = []
        self.turns = 0
        self.started_day = dt.datetime.now().strftime("%Y-%m-%d")
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._drain_err, daemon=True).start()
        _log(f"起 pid={self.p.pid} model={model}")

    def _pump(self):
        p = self.p
        try:
            for line in p.stdout:
                with self.cv:
                    self.lines.append(line)
                    self.cv.notify_all()
        finally:
            with self.cv:
                self.lines.append(None)
                self.cv.notify_all()
            _log(f"claude pid={p.pid} 結束 rc={p.poll()}")

    def _drain_err(self):
        p = self.p
        for line in p.stderr:
            line = line.strip()
            if line:
                _log("stderr " + line[:200])

    def close(self):
        p = self.p
        self.p = None
        if p is None:
            return
        try:
            p.stdin.close()
        except Exception:
            pass
        try:
            p.wait(5)
        except Exception:
            p.kill()
        _log(f"關 pid={p.pid}")

    def maybe_recycle(self):
        """閒置太久、或過了每天重開時刻還是前一天開的 → 關掉，下一句重開。"""
        if not self.alive():
            return
        now = dt.datetime.now()
        if time.time() - self.last_used > IDLE_S:
            _log("閒置太久，收工"); self.close(); return
        if self.started_day != now.strftime("%Y-%m-%d") and now.strftime("%H:%M") >= RESTART_AT:
            _log(f"過了 {RESTART_AT}，換新的一天重開"); self.close()

    # ── 問 ──
    def ask(self, text: str, body: str, memory_pack: str, now: dt.datetime | None = None, timeout: float = 60) -> str | None:
        """回一句；任何失敗回 None（呼叫端退回單次 claude -p）。"""
        now = now or dt.datetime.now()
        with self.lock:
            try:
                self.maybe_recycle()
                first = not self.alive()
                # 第一句也要帶。人最常回的就是「你剛剛說的那個」，而剛剛那句常常是腦還沒開的時候送出去的
                said = f"（這段時間你主動跟{WHO}說過：" + "；".join(self.notes) + "）\n" if self.notes else ""
                if first:
                    self._spawn()
                    prompt = (RULES + "\n\n【你的記憶與今天的對話】\n" + memory_pack +
                              f"\n\n{said}現在 {now:%H:%M}。{WHO}說：「{text}」\n最近兩小時身體（每小時一行）：\n{body}")
                else:
                    prompt = f"{said}現在 {now:%H:%M}。{WHO}說：「{text}」\n最近兩小時身體：\n{body}"
                self.notes = []
                res = self._ask_raw(prompt, timeout)
                self.last_used = time.time()
                self.turns += 1
                if not res or not res.get("ok"):
                    _log(f"回話失敗：{(res or {}).get('text', '')[:120]!r}")
                    self.close()
                    return None
                out = clean_reply(res.get("text") or "")
                # 登入過期時 claude 會把錯誤訊息當成「回答」吐出來。這種字不能唸給人聽。
                bad = ("authenticate", "oauth", "expired", "traceback", "not logged in")
                if not out or any(b in out.lower() for b in bad):
                    _log(f"回話不像話：{out[:120]!r}")
                    self.close()
                    return None
                return out[:200]
            except Exception as e:
                _log(f"例外：{e}")
                self.close()
                return None

    def _ask_raw(self, prompt: str, timeout: float) -> dict | None:
        p = self.p
        if p is None:
            return None
        with self.cv:
            self.lines.clear()
        msg = {"type": "user", "message": {"role": "user", "content": prompt}}
        p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        p.stdin.flush()
        end = time.time() + timeout
        t0 = time.time()
        while True:
            if time.time() > end:   # 另一個 AI 審查時抓到的洞：子程序一直吐非 result 行時，外圈也要看 deadline
                raise TimeoutError(f"等 claude 超過 {timeout} 秒（一直有輸出但沒有 result）")
            with self.cv:
                while not self.lines:
                    left = end - time.time()
                    if left <= 0:
                        raise TimeoutError(f"等 claude 超過 {timeout} 秒")
                    self.cv.wait(left)
                line = self.lines.pop(0)
            if line is None:
                raise RuntimeError("claude 中途結束")
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("type") == "result":
                u = d.get("usage") or {}
                _log(f"答 {time.time() - t0:.1f} 秒｜新寫 {u.get('cache_creation_input_tokens')} 快取讀 {u.get('cache_read_input_tokens')} 輸出 {u.get('output_tokens')}{' ⚠ is_error' if d.get('is_error') else ''}")
                return {"ok": not d.get("is_error"), "text": d.get("result") or "", "usage": u}



# ─────────────────────────── API 版的腦 ───────────────────────────
API_LEDGER = ROOT / "生理資料" / "API帳本.jsonl"
# 用哪一款模型由設定決定。這裡不替你挑，也不寫任何一款的名字：名字和價錢都會變，請到官方頁面看。
API_MODEL = str(SETTINGS["API"].get("模型") or "").strip()
PRICE_KEYS = ("in", "out", "read", "write_5m", "write_1h")


def price_table(api: dict | None = None) -> dict | None:
    """設定檔「API → 價目表」：美元／每百萬 token，五格都要是數字（輸入、輸出、讀快取、寫 5 分鐘快取、寫 1 小時快取）。
    沒填、少一格、填了不是數字 → 回 None，帳本就不算錢。拿一張過期的表算出一個數字，比沒有數字更容易讓人信錯。"""
    t = (SETTINGS["API"] if api is None else api).get("價目表")
    if not isinstance(t, dict):
        return None
    try:
        out = {k: float(t[k]) for k in PRICE_KEYS}
    except (KeyError, TypeError, ValueError):
        return None
    return out if all(v >= 0 for v in out.values()) else None


PRICE = price_table()
MAX_TURNS = 40
# 只開查網路（在 Anthropic 那邊執行），跟 CLI 版的 WebSearch／WebFetch 對應
TOOLS = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 3},
         {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 3}]


WEATHER_WORDS = ("天氣", "天气", "下雨", "帶傘", "带伞", "雨傘", "雨伞", "氣溫", "气温", "幾度", "几度", "冷不冷", "熱不熱", "热不热", "颱風", "台风", "台風")
_WX = {"t": 0.0, "text": ""}


def local_weather(text: str, history: list) -> str:
    """問天氣（或上一句在聊天氣、這句追問「後天呢」）→ 電腦自己抓 open-meteo 給腦。
    實測：API 的 web_fetch 對這個網址回 url_not_allowed；從家裡電腦直接抓 0.3 秒。半小時內重用。"""
    import urllib.request
    prev = ""
    for m in reversed(history):
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            prev = m["content"]; break
    if not any(w in text for w in WEATHER_WORDS) and not (any(w in prev for w in WEATHER_WORDS) and any(w in text for w in ("後天", "后天", "明天", "週末", "周末", "那", "呢"))):
        return ""
    if time.time() - _WX["t"] > 1800:
        try:
            u = weather_url()
            with urllib.request.urlopen(u, timeout=8) as r:
                d = json.loads(r.read().decode("utf-8"))
            dd, c = d["daily"], d.get("current", {})
            rows = [f"{dd['time'][i]}（{'今天' if i == 0 else '明天' if i == 1 else '後天'}）天氣碼 {dd['weather_code'][i]}，{dd['temperature_2m_min'][i]} 到 {dd['temperature_2m_max'][i]} 度，下雨機率 {dd['precipitation_probability_max'][i]}%"
                    for i in range(len(dd["time"]))]
            _WX.update(t=time.time(), text="【" + SETTINGS["所在地"]["城市"] + "天氣（電腦剛抓的，直接用，不用再查網路）】現在 " + str(c.get("temperature_2m")) + " 度；" + "；".join(rows))
        except Exception as e:
            return f"【天氣】電腦這邊抓不到（{type(e).__name__}），老實說查不到，不要猜。"
    return _WX["text"]


class ApiBrain:
    """跟 Brain 一模一樣的介面，只是不開 claude 程式，直接打 Anthropic API（用 API 額度，不吃訂閱）。

    換成 API 之前要先想清楚兩件事：划不划算、會不會失憶。
    划不划算不用猜：先試跑一週，每次呼叫都記帳，拿數字決定。
    會不會失憶，看下面三層有沒有照搬；三層都在，就跟 CLI 版記得一樣多：
      ① 長期記憶＝記憶包（context_pack），開工時放進 system，跟 CLI 版同一包、同一個時機（閒置太久／每天重開時刻換新）。
      ② 這段聊天＝self.messages 自己記（CLI 版是 claude 程式記），一則一則往後加，從不改舊的。
      ③ 哨兵主動說過的話＝notes，下一句一起告訴它（同 CLI 版）。
    工具：只開查網路，見上面的 TOOLS。
    任何失敗回 None → 哨兵照舊退回單次 claude -p（訂閱），手錶不會啞。
    每一次呼叫記一行到 生理資料/API帳本.jsonl（token；設定檔有填價目表才多一格估算美元），試跑後拿來算帳。
    """

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}
        self.client = None
        self.system: list | None = None
        self.messages: list = []
        self.notes: list[str] = []
        self.last_used = 0.0
        self.started_day = ""
        self.lock = threading.Lock()

    def _client(self):
        if self.client is None:
            if not API_MODEL:          # 先看這個：沒填就不必去載套件、拿金鑰
                raise RuntimeError("設定檔的「API → 模型」還沒填。現在有哪些模型，請到 Anthropic 官方的模型頁看")
            import anthropic, keyring
            svc, acct = SETTINGS["API"]["金鑰保險箱服務"], SETTINGS["API"]["金鑰保險箱帳號"]
            key = keyring.get_password(svc, acct)   # 金鑰放作業系統的保險箱，不寫進任何檔案
            if not key:
                raise RuntimeError(f"保險箱裡沒有 API 金鑰（{svc}/{acct}）")
            self.client = anthropic.Anthropic(api_key=key, timeout=60.0, max_retries=1)
        return self.client

    # ── 生命週期（跟 Brain 同名） ──
    def alive(self) -> bool:
        return self.system is not None

    def close(self):
        if self.system is not None:
            _log(f"API 腦收工（這段聊了 {len(self.messages) // 2} 句）")
        self.system = None
        self.messages = []

    def maybe_recycle(self):
        if not self.alive():
            return
        now = dt.datetime.now()
        if time.time() - self.last_used > IDLE_S:
            _log("API 腦閒置太久，收工"); self.close(); return
        if self.started_day != now.strftime("%Y-%m-%d") and now.strftime("%H:%M") >= RESTART_AT:
            _log(f"過了 {RESTART_AT}，API 腦換新的一天"); self.close(); return
        if len(self.messages) >= MAX_TURNS * 2:
            _log("API 腦這段聊太長，重新讀一次記憶"); self.close()

    def _start(self, memory_pack: str):
        self.system = [
            {"type": "text", "text": RULES},
            {"type": "text", "text": "【你的記憶與今天的對話】\n" + memory_pack,
             "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        ]
        self.messages = []
        self.started_day = dt.datetime.now().strftime("%Y-%m-%d")
        _log(f"API 腦開工 model={API_MODEL}（記憶包 {len(memory_pack)} 字）")

    def note(self, s: str):
        self.notes.append(s)
        del self.notes[:-6]

    def _same_beginning(self) -> dict:
        """預熱和正式問都用這一份。快取只認「從頭開始、一個字都不差」的那一段，順序是工具 → 系統提示 → 對話，
        模型和力道（effort）也要一樣。預熱少帶一樣，寫進去的就永遠讀不到：錢花了，第一句照樣慢，也沒有錯誤訊息。
        有沒有用上，看帳本裡預熱之後第一句的 read：還是 0 就是沒用上。"""
        return {"model": API_MODEL, "tools": TOOLS, "system": self.system, "output_config": {"effort": "low"}}

    def prewarm(self, memory_pack: str):
        """先把記憶包寫進快取（max_tokens=0 只寫快取不回話），等第一句真的來就只剩讀快取。
        快取的記號放在記憶包那一段，不用最上層的自動快取：那個會記在「（預熱）」這句後面，正式問的時候對不上。"""
        if self.alive():
            return
        with self.lock:
            if self.alive():
                return
            try:
                self._start(memory_pack)
                t0 = time.time()
                r = self._client().beta.messages.create(**self._same_beginning(), max_tokens=0,
                                                        messages=[{"role": "user", "content": "（預熱）"}])
                self._ledger("預熱", r.usage, time.time() - t0)
                self.last_used = time.time()
                _log(f"API 腦預熱完成 {time.time() - t0:.1f} 秒")
            except Exception as e:
                _log(f"API 腦預熱失敗：{type(e).__name__} {str(e)[:120]}")

    # ── 問 ──
    def ask(self, text: str, body: str, memory_pack: str, now: dt.datetime | None = None, timeout: float = 60) -> str | None:
        now = now or dt.datetime.now()
        with self.lock:
            try:
                self.maybe_recycle()
                if not self.alive():
                    self._start(memory_pack)
                said = (f"（這段時間你主動跟{WHO}說過：" + "；".join(self.notes) + "）\n") if self.notes else ""
                self.notes = []
                user = f"{said}現在 {now:%H:%M}。{WHO}說：「{text}」\n最近兩小時身體（每小時一行）：\n{body}"
                wx = local_weather(text, self.messages)
                if wx:
                    user += "\n" + wx
                self.messages.append({"role": "user", "content": user})
                t0 = time.time()
                out_text, usage_sum, n = "", {}, 0
                while True:   # 伺服器端查網路可能 pause_turn，最多接三輪
                    n += 1
                    r = self._client().beta.messages.create(
                        **self._same_beginning(), max_tokens=2000, messages=self.messages,
                        cache_control={"type": "ephemeral"},
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                        timeout=timeout,
                    )
                    self.messages.append({"role": "assistant", "content": r.content})   # 整包加回去（含查網路與思考區塊），從不改舊的
                    self._ledger("回話", r.usage, time.time() - t0, extra={"stop": r.stop_reason, "model": r.model})
                    if r.stop_reason == "refusal":
                        _log("API 腦被拒答"); self.close(); return None
                    out_text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
                    if r.stop_reason != "pause_turn" or n >= 3:
                        break
                self.last_used = time.time()
                out = clean_reply(out_text)
                if not out:
                    _log("API 腦沒給字"); self.close(); return None
                _log(f"API 答 {time.time() - t0:.1f} 秒")
                return out[:200]
            except Exception as e:
                _log(f"API 腦例外：{type(e).__name__} {str(e)[:160]}（退回訂閱）")
                self.close()
                return None

    def _ledger(self, kind: str, u, sec: float, extra: dict | None = None):
        try:
            g = lambda k: int(getattr(u, k, 0) or 0)
            cc = getattr(u, "cache_creation", None)
            w1h = int(getattr(cc, "ephemeral_1h_input_tokens", 0) or 0) if cc else 0
            w5m = g("cache_creation_input_tokens") - w1h
            st = getattr(u, "server_tool_use", None)
            searches = int(getattr(st, "web_search_requests", 0) or 0) if st else 0
            fetches = int(getattr(st, "web_fetch_requests", 0) or 0) if st else 0
            usd = None if PRICE is None else (
                g("input_tokens") * PRICE["in"] + g("output_tokens") * PRICE["out"] + g("cache_read_input_tokens") * PRICE["read"]
                + w5m * PRICE["write_5m"] + w1h * PRICE["write_1h"]) / 1e6
            rec = {"t": dt.datetime.now().isoformat(timespec="seconds"), "kind": kind, "sec": round(sec, 1),
                   "in": g("input_tokens"), "out": g("output_tokens"), "read": g("cache_read_input_tokens"),
                   "write_5m": w5m, "write_1h": w1h, "searches": searches, "fetches": fetches}
            if usd is not None:          # 沒填價目表就不寫這一格：寫 0 會被當成「這一次免費」
                rec["usd_est"] = round(usd, 5)
            if extra:
                rec.update(extra)
            API_LEDGER.parent.mkdir(parents=True, exist_ok=True)      # 剛裝好、還沒收過資料的人，這個資料夾還不在
            with API_LEDGER.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + chr(10))
        except Exception as e:
            _log(f"帳本寫不進去：{e}")

if __name__ == "__main__":
    utf8_output.on()
    # 自測：連問三句看秒數。只需要一句示範記憶，不用先寫好哨兵。
    pack = "（示範記憶：使用者養了一隻貓，這幾天在整理書櫃。）"
    if not shutil.which("claude"):
        print(NOT_INSTALLED, file=sys.stderr)
        sys.exit(2)          # 以前三句都印「→ None」、結束碼還是 0，看起來像跑完了
    b = Brain({})
    name, city = SETTINGS["人設"]["AI名字"], SETTINGS["所在地"]["城市"]
    for q in (f"{name}你在嗎？", f"明天{city}天氣預測是什麼", "後天呢？要帶傘嗎"):
        t0 = time.time()
        print("→", b.ask(q, "（測試：沒有身體資料）", pack), f"({time.time() - t0:.1f}s)")
    b.close()
