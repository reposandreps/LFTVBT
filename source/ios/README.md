# iPhone app

Original source for [iOS 0.2 build 3](https://github.com/reposandreps/LFTVBT/releases/tag/ios-v0.2-b3-20261201), including its recording widget, Xcode project, icon generator and tests. The [older build 2 source snapshot](https://github.com/reposandreps/LFTVBT/tree/475d0f732e78713acf85e6f42a28dba2a99e9901/source/ios) is also available. For normal installation use the [iPhone installation guide](../../docs/ios-installation.md).

## Build

On a Mac with Xcode and its command-line tools, from this directory run:

```sh
bash build-unsigned.sh /absolute/path/LFTVBT.ipa
```

The script generates the icon from the adjacent Android vector, resolves the pinned ZIPFoundation dependency and builds an unsigned IPA for arm64 iPhones. Use your own signing credentials to install it. No Apple signing keys are included. For development in Xcode, generate the icon first with `swift generate-app-icon.swift ../android/app/src/main/res/drawable/lftvbt_icon.xml LFTVBT/Assets.xcassets/AppIcon.appiconset/AppIcon.png`, then open `LFTVBT.xcodeproj`. The deployment target is iOS 17.

The tests in `tests/` are standalone shell scripts invoked with `bash`; the export contract test additionally uses the matching [Python export verifier](../firmware/receiver/export_bundle_v1.py) and a checkout of ZIPFoundation 0.9.20. A clean public-tree build has not yet been rerun. Original code: [PolyForm Noncommercial 1.0.0](../../LICENSE). Required Notice: Copyright 2026 Luke Selway (LFTVBT). See [third-party notices](../../THIRD_PARTY_NOTICES.md).
