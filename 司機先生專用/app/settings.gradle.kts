// 🧺 家務派工：做事的人手機上的小 App。獨立的 Gradle 專案，不依賴這個倉庫裡任何其他模組。
pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositories { google(); mavenCentral() }
}
rootProject.name = "chores"
include(":app")
include(":wear")   // ⌚ 錶上阿寶：跟手機 App 同一個 applicationId、同一把簽名（Wear 資料層要求），所以放同一個專案
