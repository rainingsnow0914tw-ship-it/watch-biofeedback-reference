plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.chores"
    compileSdk = 35
    defaultConfig {
        // 想跟別的 App 並存就留著 com.example.chores；要發給別人前換成你自己的網域倒寫（例如 com.yourname.chores）。
        applicationId = "com.example.chores"
        minSdk = 30
        targetSdk = 35
        versionCode = 2
        versionName = "0.2-after-first-tourist"
    }
    buildTypes { release { isMinifyEnabled = false } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

// 沒有任何外部套件：通知、按鈕、回覆理由（RemoteInput）全用 Android 內建的。少一個套件就少一種安靜壞掉的方式。
dependencies { }
