package com.example.watchbridge

import java.time.LocalDate

/**
 * 👗 今天穿哪一套。純函式（不碰 Android），離線測試在 OutfitPolicyTest。
 *
 * 照**錶自己的日期**每天換一套、同一天不變。日期不能寫死某個時區：
 * 換個地方戴的時候，衣服會在大白天忽然換掉，或到了隔天還沒換。
 */
object OutfitPolicy {
    /** 第幾套（1～count）。today 不給就用錶現在的日期（跟著錶的時區走）。 */
    fun pick(count: Int, today: LocalDate = LocalDate.now()): Int = (today.toEpochDay() % count).toInt() + 1
}
