plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Explicit promotion versions; ordinary development builds retain the QA defaults.
val releaseVersion = providers.gradleProperty("lftvbtVersionName").orNull
val releaseCode = providers.gradleProperty("lftvbtVersionCode").orNull
require((releaseVersion == null) == (releaseCode == null)) { "Supply both LFTVBT version properties or neither." }
if (releaseVersion != null) {
    require(Regex("[0-9]+[.][0-9]+[.][0-9]+(-[0-9A-Za-z.-]+)?").matches(releaseVersion)) { "Invalid release version." }
    require((releaseCode?.toIntOrNull() ?: 0) in 2..2100000000) { "Release versionCode must be 2..2100000000." }
}

android {
    namespace = "org.lftvbt.collector"
    compileSdk = 36

    defaultConfig {
        // Preserve the existing owner QA installation and its private recordings.
        applicationId = if (releaseVersion != null) "org.lftvbt.android" else "org.lftvbt.collector"
        manifestPlaceholders["appLabel"] = if (releaseVersion != null) "LFTVBT" else "LFTVBT Collector"
        minSdk = 30
        targetSdk = 36
        versionCode = releaseCode?.toInt() ?: 1
        versionName = releaseVersion ?: "0.1-dev"
    }

    buildFeatures {
        compose = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.05.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.12.3")
    implementation("androidx.camera:camera-camera2:1.4.2")
    implementation("androidx.camera:camera-lifecycle:1.4.2")
    implementation("androidx.camera:camera-view:1.4.2")
    implementation("androidx.camera:camera-video:1.4.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517")
}