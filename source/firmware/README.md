# M5StickS3 firmware

Original application source and PlatformIO configuration matching the [firmware 0.1.0 release](https://github.com/reposandreps/LFTVBT/releases/tag/firmware-v0.1.0). The released collector uses the `sticks3-fifo-v4-lab` target; the other targets are older experimental variants.

## Build

Install [PlatformIO Core 6.1.18](https://docs.platformio.org/en/latest/core/installation/index.html), open a terminal in this directory and run:

```sh
pio run -e sticks3-fifo-v4-lab
```

The output is `.pio/build/sticks3-fifo-v4-lab/firmware.bin`. PlatformIO resolves the board platform and dependencies from `platformio.ini`. This source matches the original application's build inputs. A clean compile from the ten exact public application files and the 137 hash-verified archived Arduino files passed using matching cached SDK and dependencies; the fresh binary is not byte-identical to the historical binary. The exact Arduino source and modified-library relinking checks have passed; a cold toolchain/dependency installation, byte-identical source-only reproduction and remaining SDK/font obligations are still outstanding.

## Modify or relink Arduino

The [exact Arduino core, SPI, Wire, WiFi source and build scripts](https://github.com/reposandreps/LFTVBT/tree/b452ba4110f25089244bf82e3017e900223a7a7b/third-party/arduino-esp32) are separately archived under their upstream licences. The release used PlatformIO framework package `3.20017.241212+sha.dcc1105b`, Xtensa/RISC-V toolchains `8.4.0+2021r2-patch5`, esptoolpy `4.9.0`, and the library versions in `platformio.ini`. The [PlatformIO package registry](https://registry.platformio.org/tools/platformio/framework-arduinoespressif32) supplies the matching framework including SDK headers and precompiled libraries. Use an isolated PlatformIO Core directory when modifying dependencies; do not overwrite a shared installation. Install the matching framework package, verify its `package.json` version, copy the archived source files over the corresponding paths in the isolated framework package (verify `SHA256SUMS` before editing), make your changes, then run `pio run -e sticks3-fifo-v4-lab` from the exact application source. The original recovered build objects were relinked to the published SHA-256 `074d61dae2fcd999d6503629c04c17ca277d63a8ffc49b2bd683a8b39dc1d4e1`; a separately compiled modification to Arduino's `millis()` linked into a distinct image. A clean source build using the exact cached packages passed (firmware SHA-256 `6877ab18873d9076c6b96ed657a0e7af82a29293847e149c23b6de4f55b48ca7`), but differs from the original release. This is not a claim of byte-identical source-only reproducibility, cold dependency installation or a complete SDK source package.

For normal installation, follow the [firmware installation guide](../../docs/firmware-installation.md). For dependency terms see [third-party notices](../../THIRD_PARTY_NOTICES.md). Original code: [PolyForm Noncommercial 1.0.0](../../LICENSE). Required Notice: Copyright 2026 Luke Selway (LFTVBT).

The [desktop collector and export tools](receiver/) are separate from the embedded firmware build.
