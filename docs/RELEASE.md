# 發布：現在是什麼狀態，推之前檢查什麼

**English.** Source only, MIT. There is no APK to download: the watch app is built against a Samsung SDK that may not be redistributed, and Samsung only lets approved partners ship apps that use it. Update the phone and watch apps as a pair.

## 現在的狀態

- 原始碼公開，MIT 授權，隨便改、隨便用。
- **沒有做好的 APK 可以下載。** 手錶 App 用到三星的感測器套件：套件本身不能轉發，用了它的 App 要給別人安裝，也得先通過三星的合作夥伴審核（[官方說明](https://developer.samsung.com/health/sensor/guide/app-verification.html)）。這是個人實驗，沒有申請。
- 沒有版本標籤。改了什麼，看 [`CHANGELOG.md`](../CHANGELOG.md)；哪些在真的手錶上驗過、哪些還沒有，也寫在那裡。
- 只在兩支手錶、一支手機、一台 Windows 電腦上跑過。

## 手機和手錶要一起更新

兩個 App 靠同一組路徑和同一種訊息格式講話，只更新一邊，新功能就會安安靜靜地沒有反應。

- 現在這一版是：**手錶 1.41.x 配手機 0.66.x。**
- 改到兩邊都認得的東西（新路徑、新欄位）時，兩個 `versionCode` 都要往上加，更新紀錄寫清楚「要一起裝」。
- 先更新手機，再更新手錶。平常手錶的更新檔是由手機走藍牙送過去的（[`bluetooth-update.md`](bluetooth-update.md)）。
- 新的一邊要能忍受舊的另一邊：看不懂的欄位就略過，不要當掉。

## 推出去之前

1. **測試。** `python tools/run_tests.py`、`python tools/run_app_tests.py --build`，兩支的結束碼都是 0。
2. **編譯。** 手機和手錶兩個 App 都編得過（[`BUILD.md`](BUILD.md)）。測試過，不代表編得過。
3. **金鑰和個人資料。** 先跑 `python tools/privacy_check.py`，結束碼要是 0；它看不出什麼，見 [`SECURITY.md`](SECURITY.md)。再用眼睛讀過自己改的每一行：有沒有金鑰、家裡的網址和位址、裝置序號、電腦上的使用者名稱、真的身體數字、真的對話。
4. **圖片和影片一張一張打開看。** 截圖角落的通知、時間、位置、別的 App，程式都看不出來。
5. **測試用的假資料是編的**，不是拿真的紀錄改幾個數字。
6. **文件跟著改。** 動到埠、鑰匙、設定檔的鍵名、8788 的門，就回來改 `docs/`。文件寫錯，比沒有文件更浪費別人的時間。站內連結斷了，`run_tests.py` 會講是哪一行；寫的內容對不對，只能自己讀。
7. **寫進更新紀錄（[`CHANGELOG.md`](../CHANGELOG.md)）**，並且老實寫「還沒在真機上驗過」。
8. 提交的名字和信箱會一起公開，先確認是你願意公開的那一個。

## 你改成自己的之後，想再公開

- 把套件名稱 `com.example.watchbridge` 換成你自己的，兩個 App 要一樣。
- **開一個新的倉庫，只放整理過的檔案。** 不要把一直在用的那個直接轉成公開：你以為刪掉的設定、紀錄、金鑰，都還在歷史裡。
- 想讓別人裝，要用自己的正式簽章。除錯用的簽章每台電腦都不一樣，換一台編，使用者就裝不上去，也連不到另一半。
- 把[會送出哪些資料](SECURITY.md)寫給使用者看，並且說清楚這不是醫療器材。
- 上架商店還有健康資料的申報，我們沒有做過，不知道細節。
