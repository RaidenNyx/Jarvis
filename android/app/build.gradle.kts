import java.util.Properties

plugins {
    id("com.android.application")
}

val keystorePropsFile = File(
    System.getenv("JARVIS_KEYSTORE_PROPERTIES")
        ?: "${System.getProperty("user.home")}/.jarvis-android/keystore.properties"
)
val keystoreProps = Properties().apply {
    if (keystorePropsFile.isFile) {
        keystorePropsFile.inputStream().use { load(it) }
    }
}

android {
    namespace = "com.raidennyx.jarvis"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.raidennyx.jarvis"
        minSdk = 24
        targetSdk = 35
        versionCode = 3
        versionName = "1.4.2"

        manifestPlaceholders["hostName"] = "jarvis-hud.cloud.run"
        manifestPlaceholders["defaultUrl"] = "https://jarvis-hud.cloud.run/"
    }

    signingConfigs {
        if (keystorePropsFile.isFile) {
            create("release") {
                storeFile = file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            if (keystorePropsFile.isFile) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        debug {
            applicationIdSuffix = ".debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.google.androidbrowserhelper:androidbrowserhelper:2.5.0")
    implementation("androidx.browser:browser:1.8.0")
    implementation("androidx.core:core:1.13.1")
}
