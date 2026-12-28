plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "net.lifeos.vyvod"
    compileSdk = 35

    defaultConfig {
        applicationId = "net.lifeos.vyvod"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // Оффлайн-кеш R:\Android\gradle-home: jdk7/jdk8-обёртки stdlib лежат в версии 1.9.20
    implementation("org.jetbrains.kotlin:kotlin-stdlib-jdk8:1.9.20")
    implementation("org.jetbrains.kotlin:kotlin-stdlib-jdk7:1.9.20")
}
