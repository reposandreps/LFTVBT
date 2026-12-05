# LFTVBT

**Making velocity-based training more accessible and convenient.**

LFTVBT is an experimental project to turn an affordable, compact, barbell-mounted sensor into a convenient way to measure bar speed during strength training.

You can already use the device and phone apps to record raw motion data from your training. I'm using this data to develop and validate velocity measurements. **LFTVBT is not yet a validated velocity meter.**

[**Get started with LFTVBT →**](https://reposandreps.github.io/LFTVBT/get-started.html) · [Explore the interactive device preview](https://reposandreps.github.io/LFTVBT/)

![LFTVBT device concept showing the splash screen](assets/lftvbt-device-splash.svg)

## What you need

- An [M5StickS3](https://shop.m5stack.com/products/m5sticks3-esp32s3-mini-iot-dev-kit) — the device that records movement.
- A way to attach it securely to your barbell. The [mounting guide](docs/mounting-guide.md) shows the parts I use and how to put them together.
- An Android phone (Android 11 or newer) or an iPhone (iOS 17 or newer).

## Set up LFTVBT

1. **Prepare the device.** Follow the [firmware installation guide](docs/firmware-installation.md) to install LFTVBT on your M5StickS3.
2. **Install the phone app.** Follow the [Android installation guide](docs/android-installation.md) or [iPhone installation guide](docs/ios-installation.md). The iPhone app uses AltStore Classic, which is free; initial setup requires a Mac or Windows PC and a USB data cable.
3. **Mount the device.** Follow the [mounting guide](docs/mounting-guide.md) to attach it securely to your barbell.
4. **Record your first set.** Follow the [Android user guide](docs/lftvbt-user-guide.md) or [iPhone user guide](docs/ios-user-guide.md) to connect, calibrate and record your training.

[**All installation and download options →**](https://reposandreps.github.io/LFTVBT/get-started.html)

## Get involved

Help develop LFTVBT by trying the device and app, recording your normal training, sharing feedback or joining the discussion. You don't need a device or previous experience with velocity-based training to join the community.

[**Apply to join the LFTVBT Discord →**](https://discord.gg/b9uUA4tuAM)

[Find out how to get involved](docs/contributing-data.md). Keep your recordings for now; data submissions are not open yet.

## Frequently asked questions

### Can I measure bar speed with LFTVBT yet?

Not as a validated velocity meter. The current apps record raw motion data so that accurate velocity measurements can be developed and tested.

If you want to measure bar velocity now, you can use [QWIK VBT](https://qwik-vbt.com/) or a device such as the [RepOne Tether](https://www.reponestrength.com/tether). My free [Load-Velocity Profile Generator and testing protocol](https://strengthcoaching.online/resources/load-velocity-profile-generator) can help you estimate your 1RM and build a relative-intensity reference table from that data.

### How do I update LFTVBT?

Visit the [Get Started page](https://reposandreps.github.io/LFTVBT/get-started.html) for the latest firmware and app downloads. See the [releases and release notes](https://github.com/reposandreps/LFTVBT/releases) for changes.

Already using AltStore? [Add LFTVBT to AltStore](https://altstore.io/source/reposandreps.github.io/LFTVBT/altstore.json) or follow the [refresh and update instructions](docs/ios-installation.md#5-keep-lftvbt-working-and-install-updates).

Export important recordings before updating. Do not uninstall the app to update it, as this can delete your recordings.

### Do I need to share my training data?

No. Data sharing is optional, and the public apps do not upload recordings automatically. Data submissions are not open yet; please keep recordings and any videos on your own phone or storage. See the [contribution guide](docs/contributing-data.md) for details.

### Do I need to build the software myself?

No. Ready-to-install apps and firmware are available from the [Get Started page](https://reposandreps.github.io/LFTVBT/get-started.html). If you're interested in development, see the [source code and build instructions](source/).

### What licence does LFTVBT use?

Original LFTVBT software is offered under [PolyForm Noncommercial 1.0.0](LICENSE). Commercial use outside the licence's permissions requires separate permission. See the [licensing scope](LICENSING.md) and [third-party notices](THIRD_PARTY_NOTICES.md) for details.
