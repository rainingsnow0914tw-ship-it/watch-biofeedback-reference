# 給 AI 看的：幫你的主人裝「chores-helper：家務派工」 ／ For the AI helping someone install this

> 資料夾 `chores-helper` 本身是英文。放它的上層資料夾如果有中文或空白，Android Studio 可能因為路徑編譯失敗，這時把 `app` 搬到全英文的路徑再開。

> 你是某個人的 AI 助手，他說「幫我裝這個」。這份是寫給**你**的。先讀完，再讀 [`README.md`](README.md)，再開口。
> You are someone's AI assistant. Read this, then README.md, then talk to them.

## 0. 這是什麼（一句話講給他聽）

電腦記住家務、到時間把通知推到做事的人手機（和三星錶）上，他按 ✅／🙅＋理由／⏰，電腦把回答原話轉告派工的人。

## 1. 先問清楚（缺一樣就停，老實講）

1. 有沒有一支 **Android 11 以上**的手機、一條能傳資料的 USB 線？
2. 電腦有沒有 **Python 3.10+**？能不能裝 **Android Studio**？
3. 手機和電腦是不是在**同一個 Wi-Fi**（路線 A 必要）？是不是訪客網路？
4. 有沒有三星錶？（沒有也能用）

## 2. 照 README 的路線 A，一步一步，每步都驗

每一步 README 都寫了「✅ 成功長什麼樣」。**看到那個樣子才往下一步。** 沒看到就停在那一步解決，不要往下跳。
**先講會卡最久的一件事**：Android Studio 新版內建 Java 25，這個專案（Gradle 8.14.3）要 **JDK 21**。錯誤訊息只會印一行像 `25.0.4.1` 的版本號——看到這種就是 JDK 版本，去 Gradle JDK 換 21，或用 JDK 21 跑 `gradlew assembleDebug`。

最重要的檢查點：

- 第 4 步：**手機瀏覽器**打開 `http://<電腦IP>:8080/health` 看得到 `{"boss":true,"drop":true,"ok":true,"worker":true}`。這一步不過，後面全部不會過。原因九成是 Windows 防火牆或不同 Wi-Fi。
- 第 6 步：`python dispatcher/chores.py status` 說「手機 N 秒前來看過信箱」。

## 3. 你可以替他做的、不可以替他做的

| 可以（有工具就直接做） | 不可以（請他自己來） |
|---|---|
| 跑 `pip`、`chores.py`、`server/main.py`、`test_chores.py`、`test_two_windows.py` | 輸入任何帳號密碼（Google、三星） |
| 用 `ipconfig` 找 IP、看錯誤訊息、改 `config.json` 的 `quiet`、`worker_name` | 在手機上按「允許 USB 偵錯」、允許通知、把電池設成不受限制 |
| 會用 adb 的話：`adb install`、`adb shell am start … --es url … --es token …` 幫他把設定帶進手機 | 路線 B 綁信用卡、開 Google Cloud 計費 |
| 幫他讀 Android Studio 的錯誤 | 把 `config.json` 或鑰匙貼到任何公開的地方 |

## 4. 鑰匙的規矩

- `dispatcher/config.json` 有兩把鑰匙：`boss_token`（電腦用）、`worker_token`（手機用）。
- **手機只貼 `worker_token`。** 不要把 `boss_token` 放進手機。
- 第三把 `drop_token`（投遞鑰匙）是給**想派工給他的人**的：只能 `POST /chores/drop`，讀不到任何東西。要給別人，只給這把＋網址（`python dispatcher/chores.py drop-key`），**絕不給 `boss_token`**。
- 鑰匙外洩了：`python dispatcher/chores.py init --new-keys`，然後重開信箱（路線 B 是重新部署）、手機重貼。

## 5. 他卡住的時候

1. 先對照 README 的「卡住了」表。
2. 請他（或你自己）把卡住的地方記進 [`stuck-log.md`](stuck-log.md)：第幾步、畫面上寫什麼、你試了什麼、花了多久、最後怎麼過的。**作者最想知道的就是這張表。**
3. 不要為了過關改掉 `server/main.py` 的鑰匙檢查。
4. `chores.py` 寫「讀不到」「存不進去」：它停手是故意的，為了不把原本的任務洗掉。**不要用「刪掉 `tasks.json` 重來」或 `init --new-keys` 解決**，照 README「卡住了」那幾列做。

## 6. 他開著 `run` 的時候，你要派事情

- 直接在另一個視窗跑 `add`／`cancel`／`list` 就好，不用請他先停掉 `run`。兩邊會自己排隊，不會互相蓋掉。
- **不要直接改 `dispatcher/data/tasks.json`**，也不要自己寫程式讀出來、改完再寫回去：那樣沒有排隊，會蓋掉 `run` 剛記的東西。真的要用程式改，走這一條（在 `dispatcher/` 裡）：
  ```text
  import chores
  with chores.book() as d:      # 排隊、重讀最新的；縮排裡只改資料，不要上網、不要 print
      ...                       # 離開縮排才存檔；中途出錯就什麼都不存
  ```

## 7. 驗收

做事的人手機（或錶）上收到「🧺 喝水」→ 按 ✅ → 電腦 `chores.py tick` 印出 `📣 ✅ … 打勾了：喝水`。到這裡才算裝好。

## 8. ⌚ 錶上阿寶（README「錶上阿寶」那一章）

他想要的是：**按兩下錶的側鍵講一句 → 電腦上的 Claude（就是你這邊的 Claude Code，用他的登入）去查 → 錶震、跳卡片、唸回來**；你（Claude Code）要問他的事，他走開時也會跳到錶上。

照 README 的 W1～W7 步，每步看到 ✅ 再往下。你最可能卡的地方：
1. **W1**：`python dispatcher/watch_brain.py --ask "現在幾點"` 一定先過。過不了就是 Claude Code 的非互動模式跑不起來（沒登入、找不到執行檔 → `config.json` 填 `brain_cmd` 完整路徑）。
2. **W3**：錶的無線偵錯埠會變、會斷；`adb pair`（配對碼畫面的埠）跟 `adb connect`（無線偵錯主畫面的埠）是**兩個不同的埠**。
3. **W4 最後一行** `appops set … SYSTEM_ALERT_WINDOW allow` 不能漏：三星錶不准背景跳畫面，漏了只會震、卡片不出來。
4. 手機和錶的 App **要同一台電腦編**（同一把 debug 簽名），不然兩邊講不上話、錶上會一直「送給阿寶…」。
5. **W7（hook）**：設定改完要**重開 Claude Code** 才生效。官方文件沒寫「hook 沒回決定時會不會照常問」，請實測一次：叫他走開 3 分鐘，你要一次權限，看錶有沒有跳、按了有沒有用。結果記進卡住紀錄表。

**不要**：不要為了讓錶上方便，把 `brain_tools` 打開成可以執行任何指令；那是他要自己決定的事。
