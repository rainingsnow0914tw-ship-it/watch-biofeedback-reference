package com.example.watchbridge

/**
 * 錄音送到了沒：看資料層裡那一筆還在不在。手機寫檔成功才會把它刪掉，所以「不見了」就是真的收到了。
 *
 * 獨立成一支，是為了守住一件事：**「這次沒問到」不能當成「一筆都不在」**。
 * 後面那句的意思是「全部送達」。藍牙一忙、問逾時一次，還沒送到的錄音就整批被記成送過了，永遠不會再送：
 * 錶上寫著已送出，手機那邊什麼都沒有，也沒有任何錯誤訊息。
 */
object AudioReceiptPolicy {
    /**
     * @param pending 等回執的：代號 → 當初放進資料層的路徑
     * @param live    資料層裡現在還在的路徑。這次沒問到就給 null，不要給空的
     * @return 可以記成「送到了」的代號
     */
    fun delivered(pending: Map<String, String>, live: Set<String>?): Set<String> =
        if (live == null) emptySet() else pending.filterValues { it !in live }.keys
}
