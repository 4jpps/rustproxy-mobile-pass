import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release signing key: android/key.properties (never committed; the key is backed up in Vaultwarden
// as "RustProxy Mobile Pass: Android release keystore"). Without it, release builds use the debug key.
val keyProps = Properties().apply {
    val f = rootProject.file("key.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

// Date versions (Jeff 2026-11-22: YY.MM.DD.hhmm, the JPPS scheme). pubspec.yaml holds YY.MMDD.hhmm (three numbers,
// which pub accepts); the app shows YY.MM.DD.hhmm and its versionCode is minutes since 2020 by calendar fields,
// the same as JPPS VPN and Office (vendor/jpps-update): always rising, above the old 0.x codes, under Play's limit.
fun dateVersion(v: String): Pair<String, Int>? {
    val n = v.substringBefore('+').split('.').mapNotNull { it.toIntOrNull() }
    if (n.size != 3) return null
    val (yy, mmdd, hhmm) = n
    val (mm, dd, hh, mi) = listOf(mmdd / 100, mmdd % 100, hhmm / 100, hhmm % 100)
    if (yy !in 20..99 || mm !in 1..12 || dd !in 1..31 || hh > 23 || mi > 59) return null
    return "%02d.%02d.%02d.%04d".format(yy, mm, dd, hhmm) to (((yy - 20) * 372 + (mm - 1) * 31 + (dd - 1)) * 1440 + hh * 60 + mi)
}
val pubspecVersion: String = rootProject.file("../pubspec.yaml").readLines()
    .first { it.startsWith("version:") }.substringAfter(':').trim()
val jppsVersion: String = dateVersion(pubspecVersion)?.first ?: pubspecVersion.substringBefore('+')
val jppsVersionCode: Int = dateVersion(pubspecVersion)?.second ?: error("pubspec version $pubspecVersion isn't YY.MMDD.hhmm")

android {
    namespace = "us.jpps.rustproxy_mobile_pass"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "us.jpps.rustproxy_mobile_pass"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = jppsVersionCode
        versionName = jppsVersion
    }

    signingConfigs {
        if (keyProps.getProperty("storeFile") != null) {
            create("release") {
                storeFile = file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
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
