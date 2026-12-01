# Third-party notices and release licensing

The [LFTVBT licence and Required Notice](LICENSING.md) cover original project-controlled software only. Third-party components retain their own licences, including commercial permissions where granted. The notices below are release-specific supplements; they do not represent a completed dependency audit.

## Firmware 0.1.0

The [original firmware application source and build configuration](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/firmware) are available. The third-party corresponding-source package and relinking qualification remain outstanding.

- Arduino-ESP32 2.0.17 (PlatformIO framework package `3.20017.241212+sha.dcc1105b`): [LGPL 2.1 text](licenses/Arduino-ESP32-LGPL-2.1.md). Applicable file-level terms and underlying ESP-IDF component licences remain intact. Users retain the rights to modify the LGPL library and relink the application, including reverse engineering for debugging such modifications. The complete corresponding source and relinking materials for this exact release are not yet provided here; this is an outstanding obligation, not a completed source offer.
- M5Unified (`96576a14247ddc935149145aa6b51943464120f1`): [MIT notice](licenses/M5Unified-96576a1-MIT.txt).
- M5GFX 0.3.0: [MIT notice](licenses/M5GFX-0.3.0-MIT.txt); upstream includes [Adafruit font library notice](licenses/M5GFX-GFXFF-license.txt) and [/efont/ notice](licenses/M5GFX-efont-copyright.txt). These additional notices are included conservatively while the retained font sections are reviewed.
- NimBLE-Arduino 2.5.2: [licence](licenses/NimBLE-Arduino-2.5.2-LICENSE.txt), [notice](licenses/NimBLE-Arduino-2.5.2-NOTICE.txt), bundled [NimBLE licence](licenses/NimBLE-upstream-LICENSE.txt) and [notice](licenses/NimBLE-upstream-NOTICE.txt), and [tinycrypt licence](licenses/NimBLE-tinycrypt-LICENSE.txt).

Additional SDK, runtime, font, codec and other file-level terms are under review. The same notices apply to the individual firmware parts and the merged recovery image, as applicable.

## Android 0.1.1 (versionCode 3)

[Application source and build configuration](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/android).

The APK contains AndroidX (including Compose and CameraX) and Kotlin coroutines. It contains Apache-2.0 licence copies under META-INF. The complete resolved dependency and native library notice inventory is still being reviewed. [Apache-2.0 text](licenses/NimBLE-Arduino-2.5.2-LICENSE.txt) is also supplied here; this does not establish that every Android component uses that licence.

## iOS 0.2 (builds 2 and 3)

Application source: [build 2](https://github.com/reposandreps/LFTVBT/tree/475d0f732e78713acf85e6f42a28dba2a99e9901/source/ios) and [build 3](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/ios).

Both released IPAs use ZIPFoundation 0.9.20. [MIT licence and copyright notice](licenses/ZIPFoundation-0.9.20-MIT.txt), Copyright (c) 2017-2025 Thomas Zoechling. This is separate from LFTVBT's own licence. Apple system frameworks are not redistributed as part of these IPAs.

## Browser installer

The installer loads ESP Web Tools 10.5.2 from its upstream CDN. This is a separate third-party software component; it is not licensed by LFTVBT.

These supplements do not change any existing APK, IPA or firmware image.
