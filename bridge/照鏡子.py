"""照鏡子 —— 長期跑的小幫手，啟動時先看「同名的我是不是已經在跑」，有就安靜退下。

為什麼要有這支：
    開機捷徑和看門狗各叫一輪，同一支程式就會有兩份同時在跑。
    兩份都去手機拉、都往同一個檔寫，外表看不出來，只會覺得電腦變慢。
    真的發生過：重開機之後每一支都變成兩份，其中兩份搶同一個只能給一支用的裝置，搶不到就一直重試，各燒掉兩個多小時的 CPU。

做法：Windows 具名互斥鎖（CreateMutexW）。程式死掉、被殺、當機，系統都會自動放鎖，
    不用 pid 檔、不會留殭屍鎖。venv 的 pythonw 啟動器會多開一層同名父程序，但它不跑 Python 碼，不受影響。

用法（放在長跑迴圈開始之前；一次性的 --once 模式不要鎖）：
    import 照鏡子; 照鏡子.獨占("hc_puller")"""
import ctypes, sys, time
from pathlib import Path

_HANDLES = []            # 握著不放，程式活著鎖就在
ERROR_ALREADY_EXISTS = 183


def 獨占(名字: str, 退出=True) -> bool:
    """拿到鎖回 True。拿不到：退出=True 就寫一行日誌後 sys.exit(0)；否則回 False。"""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k32.CreateMutexW(None, False, rf"Local\watch-bridge-{名字}")      # 要 raw 字串：\a 是響鈴字元
    已有人 = (ctypes.get_last_error() == ERROR_ALREADY_EXISTS)
    if h and not 已有人:
        _HANDLES.append(h)
        return True
    if h:
        k32.CloseHandle(h)      # 沒搶到，手上也會有同一把鎖的把手；不還回去，原本那支死了鎖也放不開
    try:
        log = Path(__file__).resolve().parent / "照鏡子.log"
        with log.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {名字}：已經有一個在跑，我退下（argv={sys.argv[1:]}）\n")
    except Exception:
        pass
    if 退出:
        sys.exit(0)
    return False
