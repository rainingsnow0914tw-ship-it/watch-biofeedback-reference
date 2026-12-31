// 兩套錶面：聖誕（三款每個整點輪流）、新年（跨年前是禮物盒，到了新年自己拆開）。
// 用的是 Watch Face Format：沒有程式碼，只有圖和一份 watchface.xml。說明在 docs/watchfaces.md。
//
//   ./gradlew :watchface:assembleXmasDebug       聖誕
//   ./gradlew :watchface:assembleNewyearDebug    新年
//
// 兩套用同一個套件名，錶上同一時間只會有一套，裝另一套就是把這一套換掉。
// 套件名要跟錶 App 的 UpdateService.kt 裡 FACE_PKG 寫的一樣，藍牙那條安裝路才收得下來。
plugins {
    id("com.android.application")
}

android {
    namespace = "com.example.abaocatface"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.example.abaocatface"
        // AndroidManifest.xml 宣告的是 Watch Face Format 第 2 版，Wear OS 5 起才有。
        // 這裡寫 33，是因為在真錶上跑過的那一份就是這樣設的，沒有改過。
        minSdk = 33
        targetSdk = 34
    }

    // 一套錶面一個口味：圖、watchface.xml、名字各自放在 src/<口味>/res/。
    flavorDimensions += "face"
    productFlavors {
        // 版本號：系統不收比錶上那一份小的。新年比聖誕大，所以聖誕 → 新年可以直接蓋；
        // 要從新年換回聖誕，先在錶上把錶面移除，或用 adb install -r -d。
        create("xmas") {
            dimension = "face"
            versionCode = 11
            versionName = "xmas-rotate"
        }
        create("newyear") {
            dimension = "face"
            versionCode = 13
            versionName = "newyear-2027"
        }
    }
}
