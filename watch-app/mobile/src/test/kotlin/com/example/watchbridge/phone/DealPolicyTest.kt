package com.example.watchbridge.phone

/** 離線測試（自帶 main，不用 JUnit）：哪些通知要轉到錶上；電信商沒設定時，那段判斷不作用。例子裡的電信商是編的。 */
object DealPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        fun case(name: String, block: () -> Unit) { block(); passed += 1; println("PASS $name") }
        val P = DealPolicy
        val none = DealPolicy.Carrier()
        val mine = DealPolicy.Carrier(" com.example.carrier ", "範例電信", "範例電信, ExampleTel")

        case("三星商店講手錶 → 轉") { check(P.matches(P.STORE, "Galaxy Watch 週末優惠", none)) }
        case("三星商店講別的 → 不轉") { check(!P.matches(P.STORE, "耳機週末優惠", none)) }
        case("Facebook 提到三星＋手錶 → 轉") { check(P.matches(P.FACEBOOK, "Samsung 穿戴裝置特價", none)) }
        case("Facebook 只提到手錶、沒提到在意的來源 → 不轉") { check(!P.matches(P.FACEBOOK, "二手手錶出清", none)) }
        case("別的 App 講手錶 → 不轉") { check(!P.matches("com.example.shop", "手錶特價", none)) }

        // 電信商預設是空的
        case("★ 沒設定電信商 → 電信商 App 的通知不看") {
            check(!none.on); check(!P.watched("com.example.carrier", none)); check(!P.matches("com.example.carrier", "手錶月租方案", none))
        }
        case("★ 沒設定電信商 → 空白套件名、空白關鍵字不會變成「什麼都符合」") {
            check(!P.watched("", none)); check(!none.mentionedIn("隨便一段字")); check(!P.matches(P.FACEBOOK, "範例電信 手錶月租", none))
        }
        case("★ 只填關鍵字、沒填套件名 → 還是算沒設定") {
            val half = DealPolicy.Carrier("", "範例電信", "範例電信")
            check(!half.on); check(!P.matches(P.FACEBOOK, "範例電信 手錶月租", half))
        }
        case("設定好之後：電信商 App 講手錶 → 轉，錶上寫它的名字") {
            check(P.matches("com.example.carrier", "智慧手錶月租方案", mine)); check(P.source("com.example.carrier", "智慧手錶月租方案", mine) == "範例電信")
        }
        case("設定好之後：Facebook 提到自己電信商（大小寫不拘）＋手錶 → 轉") {
            check(P.matches(P.FACEBOOK, "exampletel 手錶快閃", mine)); check(P.source(P.FACEBOOK, "exampletel 手錶快閃", mine) == "範例電信 臉書")
        }
        case("來源名字：三星商店＝三星、Facebook 沒提到電信商＝三星臉書") {
            check(P.source(P.STORE, "Watch", mine) == "三星"); check(P.source(P.FACEBOOK, "三星 Watch", mine) == "三星臉書")
        }
        println("ALL $passed PASSED")
    }
}
