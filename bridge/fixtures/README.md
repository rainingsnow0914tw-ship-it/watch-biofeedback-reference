# 測試資料（全部是編的）

日期、時刻、數字都是重新編的，不是拿真的紀錄改幾個字，也不代表任何人。

| 檔 | 誰在用 | 裡面是什麼 |
|---|---|---|
| `environment-synthetic.json` | `test_environment.py` | 亮度和氣壓的小片段：關燈、上下樓，還有剛好踩在門檻上、差一點點的情況 |
| `phone-context-synthetic.json` | `test_phone_context.py` | 一小時裡手機的狀態：螢幕亮暗、在不在家、電量 |

要加新的，檔名結尾寫 `-synthetic.json`。真的紀錄就是 `.jsonl` 檔，所以 `.gitignore` 把 `.jsonl` 全部擋掉，沒有例外；測試需要那種檔，就在測試裡當場編、寫進暫存資料夾。幾筆而已的，直接寫在測試檔裡，不用另外放一個檔。
