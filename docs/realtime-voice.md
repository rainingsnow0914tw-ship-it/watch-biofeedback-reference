# 即時語音（陪伴聊天）／ Realtime voice companion

手機首頁按「聊」（側臉＋聲波圖示）直接跟阿寶講話：聽得到語氣、可以插話。用的是 OpenAI Realtime（WebRTC）。
Tap the talk button on the phone home screen and just talk — it hears tone, and you can interrupt.

## 記憶不能亂掉：四條規矩 Memory rules
1. **一個大腦說了算**：即時語音只是嘴巴和耳朵。它拿到的是手錶阿寶**同一份記憶包**的唯讀副本。
2. **即時語音不寫記憶**：聊完的逐字稿帶回家，存成一般的「回話」事件 → 手錶阿寶下一句就知道剛剛聊過什麼，每晚整理照常讀。
3. **要查就問家裡**：look／recall／search_web 三個工具，不准自己猜。
4. **要動手就交回去**：`hand_to_home` 把原話交給原本的流程（允許卡等規矩照樣有效）。

作者 2026-12-06 的真實例子：在即時語音裡說了晚安，19 分鐘後手錶阿寶看到手機亮、電腦在動，就說「妳剛剛才說完晚安…」。兩個入口，一份記憶。

## 路 The path
```
PC (即時語音.py): memory pack + body summary → OpenAI /v1/realtime/client_secrets → ephemeral key (2 h)
   → rides the 10-minute /home sync to the phone (Voice.savePass)
Phone (index.html "聊"): getUserMedia + RTCPeerConnection + data channel "oai-events"
   → SDP handshake via the cloud relay (/rt/sdp) → audio goes phone ⇄ OpenAI directly
   → transcripts (only completed responses) → Voice.log → back to PC on the next /home sync → saved as dialogue
Tools: phone → relay /rt/tool (look / recall / search_web) → result → function_call_output
```

## 為什麼要中轉站代轉握手 Why the relay handshake
如果手機 App 不走 VPN（例如為了控制區網裡的燈被排除在 VPN 外），而所在地區 OpenAI 不服務，直接打 `/v1/realtime/calls` 會回 `403 unsupported_country_region_territory`。
所以握手交給雲端中轉站（部署在 OpenAI 有服務的地區）代轉；**聲音不經過中轉站**，中轉站也沒有 OpenAI 金鑰（臨時通行證是電腦做好給的）。

中轉站要加的兩個路由（Flask，需 Bearer token）：
- `POST /rt/sdp {sdp, key}`：只收 `v=` 開頭的 SDP 和 `ek_` 開頭的臨時通行證，轉給 `https://api.openai.com/v1/realtime/calls`（`Content-Type: application/sdp`），回 `{sdp: answer}`。
- `POST /rt/tool {name, args}`：`look`（天氣／身體／在哪／幾點，用中轉站本來就有的資料）、`recall`（在記憶包裡找）、`search_web`（交給 Claude + web search，回三到五句口語）。

## 細節 Notes
- 工具名稱只能用英文字母、數字、底線（OpenAI 規定），中文名會 400。
- 只存「回應完成」的字幕；被打斷的半句不存。很短又沒有中文字的轉寫多半是雜音，不存。
- 一次最多 20 分鐘，到點自動掛斷（錢的保險）。
- 作者實測 10 分鐘：流暢、打斷接得住、聲音（marin）好聽；費用估約每 10 分鐘 US$0.6～1.1（未對過官方帳單）。

這不是醫療器材；健康相關的話只是陪伴，不是診斷。
