# Third-party notices and release licensing

The [LFTVBT licence and Required Notice](LICENSING.md) cover original project-controlled software only. Third-party components retain their own licences, including commercial permissions where granted. The notices below are release-specific supplements; they do not represent a completed dependency audit.

## Firmware 0.1.0

The [original firmware application source and build configuration](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/firmware) are available. The [exact Arduino core and linked library source archive](https://github.com/reposandreps/LFTVBT/tree/b452ba4110f25089244bf82e3017e900223a7a7b/third-party/arduino-esp32) contains the 137 source/build files used by the released firmware, including the PlatformIO package's changes. The original firmware was relinked byte-for-byte; compiling and relinking a modified Arduino component also passed. See the [firmware build and modification instructions](source/firmware/). The full SDK and font licensing review remains outstanding.

- Arduino-ESP32 2.0.17 (PlatformIO framework package `3.20017.241212+sha.dcc1105b`): [LGPL 2.1 text](licenses/Arduino-ESP32-LGPL-2.1.md). Applicable file-level terms and underlying ESP-IDF component licences remain intact. Users retain the rights to modify the LGPL library and relink the application, including reverse engineering for debugging such modifications. The archived Arduino sources include SPI, Wire, WiFi, build scripts and the exact six core files that differ from upstream. A clean build from the exact published application source and verified archived Arduino files succeeded using the matching cached SDK and dependency packages. A cold installation/retrieval of the complete toolchain and byte-identical source-only reproduction remain unqualified.
- M5Unified (`96576a14247ddc935149145aa6b51943464120f1`): [MIT notice](licenses/M5Unified-96576a1-MIT.txt).
- M5GFX 0.3.0: [MIT notice](licenses/M5GFX-0.3.0-MIT.txt); upstream includes [Adafruit font library notice](licenses/M5GFX-GFXFF-license.txt) and [/efont/ notice](licenses/M5GFX-efont-copyright.txt). These additional notices are included conservatively while the retained font sections are reviewed.
- NimBLE-Arduino 2.5.2: [licence](licenses/NimBLE-Arduino-2.5.2-LICENSE.txt), [notice](licenses/NimBLE-Arduino-2.5.2-NOTICE.txt), bundled [NimBLE licence](licenses/NimBLE-upstream-LICENSE.txt) and [notice](licenses/NimBLE-upstream-NOTICE.txt), and [tinycrypt licence](licenses/NimBLE-tinycrypt-LICENSE.txt).

- ESP-IDF 4.4.7 (base commit [38eeba213a](https://github.com/espressif/esp-idf/tree/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3); build identifies itself as dirty): [Apache 2.0](licenses/ESP-IDF-4.4.7-Apache-2.0.txt), [FreeRTOS](licenses/ESP-IDF-FreeRTOS-LICENSE.md), [newlib](licenses/ESP-IDF-newlib-COPYING.NEWLIB.txt), [wpa_supplicant](licenses/ESP-IDF-wpa_supplicant-COPYING.txt), [lwIP](licenses/ESP-IDF-lwIP-COPYING.txt), [Mbed TLS](licenses/ESP-IDF-mbedTLS-LICENSE.txt) and [cJSON](licenses/ESP-IDF-cJSON-LICENSE.txt). Eight linked Espressif Wi-Fi, Bluetooth controller and PHY archives were byte-matched to the IDF revision's pinned upstream submodules, whose Apache-2.0 licence is identical to the supplied IDF text. SDK file-level notices and modifications remain under review.
- Xtensa GCC 8.4.0+2021r2-patch5: [GPL 3](licenses/Xtensa-GCC-GPL-3.txt) and [GCC Runtime Library Exception 3.1](licenses/Xtensa-GCC-runtime-exception.txt); [newlib](licenses/Xtensa-newlib-COPYING.NEWLIB.txt) and [libgloss](licenses/Xtensa-libgloss-COPYING.LIBGLOSS.txt) terms from the exact toolchain distribution.
- Bosch BMI270 configuration: [BSD-3-Clause notice](licenses/Bosch-BMI270-BSD-3-Clause.txt). The 8,192-byte configuration embedded via M5Unified matches the Bosch BMI270 SensorAPI v2.86.1 array exactly.
- The final ELF contains GNU FreeSans Bold 9, 12 and 24 point bitmap fonts, derived from [GNU FreeFont](https://www.gnu.org/software/freefont/) through Adafruit GFX. GNU FreeFont uses GPL with a special font exception; the precise original font revision and applicability of the exception to the embedded bitmap firmware still require review. The Adafruit notice does not replace the original font licence.

The same notices apply to the individual firmware parts and merged recovery image, as applicable. These materials are not a declaration that all dependencies or font redistribution rights have been cleared.

## Android 0.1.1 (versionCode 3)

[Application source and build configuration](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/android).

The released APK contains AndroidX (including Compose and CameraX) and Kotlin coroutines. See the [actual APK dependency evidence](licenses/Android-0.1.1-inventory.md) with 75 packaged version markers and 12 native library hashes. [Apache-2.0 text extracted from the APK](licenses/Android-0.1.1-Apache-2.0.txt) and Kotlin coroutines 1.11.0 [licence](licenses/Kotlinx-coroutines-1.11.0-LICENSE.txt) and [NOTICE](licenses/Kotlinx-coroutines-1.11.0-NOTICE.txt) are supplied. All 12 native libraries were byte-matched to the official AndroidX graphics-path 1.0.1 and CameraX camera-core 1.4.2 AARs. The 74 usable version markers were corroborated by their upstream POMs. CameraX camera-core declares bundled libyuv: [BSD-3-Clause licence](licenses/libyuv-LICENSE.txt) and [patent grant](licenses/libyuv-PATENTS.txt). The full resolved runtime graph, unmarked artifacts, exact vendored libyuv revision and native file-level/static runtime notices remain under review.

## iOS 0.2 (builds 2 and 3)

Application source: [build 2](https://github.com/reposandreps/LFTVBT/tree/475d0f732e78713acf85e6f42a28dba2a99e9901/source/ios) and [build 3](https://github.com/reposandreps/LFTVBT/tree/fbb699e1c2b6480e46a499d63be21cdcfd1fe9b3/source/ios).

Both released IPAs use ZIPFoundation 0.9.20. [MIT licence and copyright notice](licenses/ZIPFoundation-0.9.20-MIT.txt), Copyright (c) 2017-2025 Thomas Zoechling. This is separate from LFTVBT's own licence. Apple system frameworks are not redistributed as part of these IPAs. The MIT notice is provided with the public distribution documentation; the existing IPA files do not contain a separate licence entry. Future builds should also bundle the notice.

## Browser installer

The installer loads ESP Web Tools 10.5.2 from its upstream CDN. This is a separate third-party software component; it is not licensed by LFTVBT.

These supplements do not change any existing APK, IPA or firmware image.
