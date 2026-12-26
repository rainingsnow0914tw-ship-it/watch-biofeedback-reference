"""心率讀取 —— 走藍牙標準的心率服務，直接跟裝置要心率，不靠廠商的 SDK。

技術上怎麼讀到心率：
    藍牙聯盟定義了標準的 Heart Rate Service（UUID 0x180D），
    任何遵守標準的裝置都用同一套格式廣播心率。
    所以不需要三星的 SDK、不需要官方 APP，
    只要它有開這個服務就讀得到。

為什麼有開這個服務，還是常常讀不到：
    廣播裡寫著 0x180D，只代表裝置說自己有這個服務，不代表陌生的電腦可以讀。
    很多廠商的手環要求先配對綁定，或只讓自家 APP 讀；
    也有連得上、訂閱也成功，但當下沒在量測，所以一筆都不送的。
    這幾種在畫面上都是「沒反應」，原因卻完全不同，
    所以這支每一關分開講：掃不到、連不上、沒有這個服務、有服務但沒資料，不會假裝成功。

用法：
    python heartrate.py                    # 掃描有心率服務的裝置
    python heartrate.py --read <MAC>       # 連線並持續讀心率"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime

try:
    from bleak import BleakClient, BleakScanner
except ModuleNotFoundError as e:
    raise ModuleNotFoundError("要先裝 bleak：python -m pip install bleak", name=e.name) from None

import utf8_output

# 藍牙聯盟標準定義，所有廠商共用
HR_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HR_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"


def parse_hr(data: bytearray) -> int:
    """解析心率量測封包。

    格式（藍牙 GATT 規範）：
        byte 0 = 旗標。最低位元 0 → 心率是 1 byte；1 → 是 2 bytes
        後面才是心率值

    不能寫死讀 data[1]：裝置可以選 16-bit 格式，那時 data[1] 只是低位元組，
    平常的心率碰巧還是對的，看不出寫錯，照旗標讀才不用賭。"""
    if not data:
        return 0
    flags = data[0]
    if flags & 0x01:
        return int.from_bytes(data[1:3], "little")
    return data[1]


async def scan_hr_devices(seconds: int = 12) -> list:
    """找出附近有心率服務的裝置。"""
    print(f"掃描有心率服務的裝置（{seconds} 秒）…\n")
    found = await BleakScanner.discover(timeout=seconds, return_adv=True)

    hits = []
    for addr, (dev, adv) in found.items():
        uuids = {u.lower() for u in (adv.service_uuids or [])}
        uuids |= {u.lower() for u in adv.service_data.keys()}
        if HR_SERVICE in uuids or "180d" in " ".join(uuids):
            name = adv.local_name or dev.name or "(無名稱)"
            hits.append((addr, name, adv.rssi))
            print(f"  ✓ {name:<24} {addr}   {adv.rssi} dBm")

    if not hits:
        print("  ✗ 沒有裝置在廣播心率服務。")
        print("    手環通常只在「運動模式」或「連續心率監測開啟」時才廣播。")
    return hits


async def read_hr(address: str, duration: int = 60) -> None:
    """連上裝置並持續讀心率。

    最常見的失敗是裝置要求先配對綁定，或只讓自家 APP 讀。
    這種情況會拿到 authentication 相關的錯誤，要照實印出來，不要當成「沒有心跳」。"""
    print(f"連線到 {address}…")

    try:
        async with BleakClient(address, timeout=20.0) as client:
            print("已連線。檢查服務…\n")

            services = client.services
            has_hr = any(s.uuid.lower() == HR_SERVICE for s in services)

            if not has_hr:
                print("✗ 這台裝置連上後沒有提供心率服務。")
                print("  它廣播了 0x180D，但實際上沒開放讀取 ——")
                print("  代表它把心率鎖在自家 APP 的私有協議裡。")
                print("\n  可用的服務：")
                for s in services:
                    print(f"    {s.uuid}  {s.description}")
                return

            history: list[int] = []

            def on_data(_, data: bytearray) -> None:
                bpm = parse_hr(data)
                if bpm <= 0:
                    return
                history.append(bpm)
                recent = history[-10:]
                print(f"  {datetime.now():%H:%M:%S}  {bpm:>3} bpm  "
                      f"(最近 {len(recent)} 筆平均 {sum(recent) / len(recent):>5.1f})")

            await client.start_notify(HR_MEASUREMENT, on_data)
            print(f"讀取中（{duration} 秒，Ctrl+C 結束）…\n")
            await asyncio.sleep(duration)
            await client.stop_notify(HR_MEASUREMENT)

            if history:
                print(f"\n讀到 {len(history)} 筆。"
                      f"範圍 {min(history)}–{max(history)} bpm，"
                      f"平均 {sum(history)/len(history):.1f}")
            else:
                print("\n✗ 連上了，但一筆資料都沒收到。")
                print("  手環可能需要開啟「連續心率監測」才會持續推送。")

    except Exception as e:
        print(f"\n✗ 連線失敗：{type(e).__name__}")
        print(f"  {e}\n")
        print("  常見原因：")
        print("    1. 手環要求先在系統設定裡配對綁定")
        print("    2. 手環只允許自家 APP 連線（三星/小米/華為都常這樣）")
        print("    3. 手機 APP 正連著它 —— BLE 一次只能被一個主機佔用")


async def main() -> None:
    args = sys.argv[1:]

    if "--read" in args:
        i = args.index("--read")
        addr = args[i + 1] if i + 1 < len(args) else None
        if not addr:
            print("用法：python heartrate.py --read <MAC位址>")
            return
        await read_hr(addr)
    else:
        print("=" * 70)
        print("  心率裝置掃描")
        print("=" * 70)
        hits = await scan_hr_devices()
        if hits:
            print(f"\n  讀取心率：python heartrate.py --read {hits[0][0]}")
        print()


if __name__ == "__main__":
    utf8_output.on()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n已停止")
