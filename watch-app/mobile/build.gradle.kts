plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.watchbridge.phone"
    compileSdk = 35

    defaultConfig {
        // ⚠ 必須跟手錶那支**同一個 applicationId**，而且用同一把簽章金鑰。
        // Wearable Data Layer 就是靠這兩件事把手機端和手錶端配成一對；
        // 不一樣的話兩邊看不到對方，而且**不會報錯**，只是永遠收不到東西。
        applicationId = "com.example.watchbridge"
        minSdk = 30
        targetSdk = 35
        versionCode = 67
        versionName = "0.66.1"
    }
    buildTypes { release { isMinifyEnabled = false } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("com.google.android.gms:play-services-wearable:18.2.0")
    // 活動辨識（靜止／走路／跑步／車上／騎車）：Google 的 ActivityTransition API，
    // 系統端用加速度計低功耗判，只在「狀態轉換」時叫醒我們一次（不輪詢）。要執行期權限 ACTIVITY_RECOGNITION。
    implementation("com.google.android.gms:play-services-location:21.3.0")

    // Health Connect —— 三星健康判好的睡眠會同步到這裡。
    //
    // ⚠ 為什麼要自己讀，而不是借別的 App 轉手：
    //   中間多一個人，就多一把鑰匙、多一種安靜壞掉的方式。以前靠別的 App 轉手時，
    //   兩把鑰匙在電腦端放同一格、換一把就蓋掉另一把，連續三天一筆睡眠都沒進來，而且沒有任何地方紅燈。
    //
    // 停在 1.1.0-alpha07，不用 1.1.0：它要 AGP 8.9.1＋compileSdk 36，這專案是 8.7.3／35。
    //   為了一個讀取器去升整個建置系統，風險遠大於收益 —— 手機這支 app 是活的資料橋。
    implementation("androidx.health.connect:connect-client:1.1.0-alpha07")
    // Health Connect 的 API 是 suspend function，要協程才叫得動
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    // 錶上通話：手機用 WebSocket 把錶的聲音送去 OpenAI。Android 內建沒有 WebSocket 客戶端。
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
