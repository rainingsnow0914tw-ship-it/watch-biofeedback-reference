// ⌚ 錶上阿寶（錶這一端）。applicationId 跟手機那支一樣（com.example.chores）＋同一把簽名，Wear 資料層才會通。
// 不需要三星 SDK、不讀任何身體資料；只有麥克風（錶自己把聲音變字）、震動、唸出來。
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.chores.wear"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.example.chores"
        minSdk = 30
        targetSdk = 35
        versionCode = 3
        versionName = "0.3-watch-abao"
    }
    buildTypes { release { isMinifyEnabled = false } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies { implementation("com.google.android.gms:play-services-wearable:18.2.0") }
