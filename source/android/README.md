# Android app

Original app source, resources, Gradle configuration and unit tests from [Android 0.1.1](https://github.com/reposandreps/LFTVBT/releases/tag/android-v0.1.1) (versionCode 3). For ordinary installation use the [Android installation guide](../../docs/android-installation.md).

## Build

Install JDK 17, Gradle 9.6 and Android SDK 36. Set `ANDROID_HOME` to your SDK directory or configure it in Android Studio. From this directory:

```sh
gradle :app:testDebugUnitTest :app:assembleDebug
```

The debug APK is under `app/build/outputs/apk/debug/`. This creates a separate developer installation; the official release signing key is not included. To build the unsigned release variant:

```sh
gradle :app:assembleRelease -PlftvbtVersionName=0.1.1 -PlftvbtVersionCode=3
```

A clean build from this public snapshot has not yet been rerun. The published release was built from these application inputs; the exact resolved runtime dependency and notice inventory is still under review.

Original code: [PolyForm Noncommercial 1.0.0](../../LICENSE). Required Notice: Copyright 2026 Luke Selway (LFTVBT). See [third-party notices](../../THIRD_PARTY_NOTICES.md).
