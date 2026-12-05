# LFTVBT

<p align="center"><strong>Making velocity-based training more accessible and convenient.</strong></p>

LFTVBT is an experimental project to turn an affordable, compact, barbell-mounted sensor into a convenient way to measure bar speed during strength training.

The device and phone apps already record raw motion data from training to support the development and validation of velocity measurements.

<p align="center">
  <strong><a href="https://reposandreps.github.io/LFTVBT/get-started.html">Get started with LFTVBT →</a></strong>
  &nbsp;·&nbsp;
  <a href="https://reposandreps.github.io/LFTVBT/">Interactive device preview</a>
</p>

<p align="center">
  <img src="assets/lftvbt-device-splash.svg" width="520" alt="LFTVBT device concept showing the splash screen">
</p>

## What you need

- **Sensor:** an [M5StickS3](https://shop.m5stack.com/products/m5sticks3-esp32s3-mini-iot-dev-kit).
- **Barbell mount:** see the [mounting guide](docs/mounting-guide.md) for parts.
- **Phone:** Android 11+ or iOS 17+.

## Set up LFTVBT

### 1. Prepare the device

Install LFTVBT on your M5StickS3 using the [firmware installation guide →](docs/firmware-installation.md).

### 2. Install the phone app

| Android | iPhone |
| :--- | :--- |
| Android 11+ | iOS 17+ |
| [Installation guide →](docs/android-installation.md) | [Installation guide →](docs/ios-installation.md) |

The iPhone app uses AltStore Classic (free). Initial setup requires a Mac or Windows PC and a USB data cable.

### 3. Mount the device

Attach the sensor securely to your barbell using the [mounting guide →](docs/mounting-guide.md).

### 4. Record your first set

Connect, calibrate and record your training using the guide for your phone:

[**Android user guide →**](docs/lftvbt-user-guide.md) · [**iPhone user guide →**](docs/ios-user-guide.md)

## Project roadmap

| Stage | Goal |
| :--- | :--- |
| **1. Device and apps — Available now** | Affordable barbell-mounted sensor, firmware and phone apps for recording training data. |
| **2. Data collection — In progress** | Build a dataset of real training sets across exercises and lifting speeds, including comparisons with existing VBT devices and video-based measurements. |
| **3. Velocity estimation — Planned** | Develop methods to turn sensor recordings into bar speed and per-repetition training metrics. |
| **4. Accuracy testing — Planned** | Test and refine the measurements against reference systems across different exercises, loads and lifting speeds. |
| **5. Everyday VBT — Planned** | Bring the resulting measurements into the device and apps for convenient, real-time velocity-based training. |

## Get involved

Help develop LFTVBT by trying it, recording your training or sharing feedback. You don't need a device or VBT experience to join the community.

[**Apply to join the LFTVBT Discord →**](https://discord.gg/b9uUA4tuAM)

[Find out how to get involved](docs/contributing-data.md).

---

## Frequently asked questions

### How can I measure bar speed in the meantime?

You can use [QWIK VBT](https://qwik-vbt.com/) or a device such as the [RepOne Tether](https://www.reponestrength.com/tether). My free [Load-Velocity Profile Generator and testing protocol](https://strengthcoaching.online/resources/load-velocity-profile-generator) can help you estimate your 1RM and build a relative-intensity reference table from that data.

### How do I update LFTVBT?

Get the latest firmware and app downloads from the [Get Started page](https://reposandreps.github.io/LFTVBT/get-started.html). See the [release notes](https://github.com/reposandreps/LFTVBT/releases) for changes.

Already using AltStore? [Add LFTVBT to AltStore](https://altstore.io/source/reposandreps.github.io/LFTVBT/altstore.json) or follow the [refresh and update instructions](docs/ios-installation.md#5-keep-lftvbt-working-and-install-updates).

Export important recordings before updating. Do not uninstall the app to update it, as this can delete your recordings.

### Do I need to share my training data?

No. Data sharing is optional, and the public apps do not upload recordings automatically. Data submissions are not open yet; please keep recordings and any videos on your own phone or storage. See the [contribution guide](docs/contributing-data.md) for details.

### Do I need to build the software myself?

No. Ready-to-install apps and firmware are available above. Developers can find the [source code and build instructions](source/).

### What licence does LFTVBT use?

Original LFTVBT software is offered under [PolyForm Noncommercial 1.0.0](LICENSE). Commercial use outside the licence's permissions requires separate permission. See the [licensing scope](LICENSING.md) and [third-party notices](THIRD_PARTY_NOTICES.md) for details.