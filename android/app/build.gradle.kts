import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release imzo kaliti: android/key.properties (git'ga tushmaydi, .gitignore'da).
// Namuna: android/key.properties.example. Fayl bo'lmasa release YIG'IB BO'LMAYDI:
// ilgari jimgina debug kalit bilan imzolanardi — bunday APK Google Play'ga chiqmaydi
// va yangilanishlarni boshqa kalit bilan imzolab bo'lmay qolardi.
val kalitFayl = rootProject.file("key.properties")
val kalit = Properties().apply {
    if (kalitFayl.exists()) kalitFayl.inputStream().use { load(it) }
}
val releaseVazifasi = gradle.startParameter.taskNames.any { it.contains("release", ignoreCase = true) }
if (releaseVazifasi && !kalitFayl.exists()) {
    throw GradleException(
        "Release build uchun android/key.properties topilmadi. " +
            "key.properties.example'ni nusxalab to'ldiring (kalit: keytool -genkey ...). " +
            "Sinov uchun debug build ishlating: flutter build apk --debug"
    )
}

android {
    namespace = "uz.savdoyim.app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "uz.savdoyim.app"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // pubspec.yaml dagi `version: 1.0.0+1` dan olinadi
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (kalitFayl.exists()) {
            create("release") {
                keyAlias = kalit.getProperty("keyAlias")
                keyPassword = kalit.getProperty("keyPassword")
                storeFile = file(kalit.getProperty("storeFile"))
                storePassword = kalit.getProperty("storePassword")
            }
        }
    }

    buildTypes {
        release {
            if (kalitFayl.exists()) {
                signingConfig = signingConfigs.getByName("release")
            }
            // Kod va resurslarni siqish (APK kichikroq, string/nomlar ochiq qolmaydi).
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
