# M5StickS3 firmware

Original application source and PlatformIO configuration matching the [firmware 0.1.0 release](https://github.com/reposandreps/LFTVBT/releases/tag/firmware-v0.1.0). The released collector uses the `sticks3-fifo-v4-lab` target; the other targets are older experimental variants.

## Build

Install [PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/index.html), open a terminal in this directory and run:

```sh
pio run -e sticks3-fifo-v4-lab
```

The output is `.pio/build/sticks3-fifo-v4-lab/firmware.bin`. PlatformIO resolves the board platform and dependencies from `platformio.ini`. This source matches the original application's build inputs; a fresh public-tree build has not yet been verified. Exact corresponding Arduino/SDK source, dependency redistribution and modified-library relinking verification remain outstanding. This directory is not yet a complete corresponding-source package for the distributed binary.

For normal installation, follow the [firmware installation guide](../../docs/firmware-installation.md). For dependency terms see [third-party notices](../../THIRD_PARTY_NOTICES.md). Original code: [PolyForm Noncommercial 1.0.0](../../LICENSE). Required Notice: Copyright 2026 Luke Selway (LFTVBT).

The [desktop collector and export tools](receiver/) are separate from the embedded firmware build.
