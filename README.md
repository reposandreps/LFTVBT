# LFTVBT

![LFTVBT device concept showing the splash screen](assets/lftvbt-device-splash.svg)

**Making velocity-based training more accessible and convenient.**

We track how much weight we lift and how many reps we do. Bar velocity gives us another way to track progress, estimate relative intensity and inform RPE and reps in reserve.

With LFTVBT, I'm working towards an affordable, compact device that attaches to the barbell and sends motion data to your phone. The idea is to turn a readily available development kit costing around US$20 into a convenient way to measure bar speed.

[**Explore the interactive device preview →**](https://reposandreps.github.io/LFTVBT/)

## Get involved

LFTVBT is still experimental. The current collector apps record raw motion data to help develop and validate velocity measurements, starting with the squat, bench press and deadlift. They are not yet validated velocity meters.

If you'd like to follow development, ask questions or contribute data, join the LFTVBT community.

[**Apply to join the LFTVBT Discord →**](https://discord.gg/b9uUA4tuAM)

### Testing LFTVBT

- **iPhone:** [Install, update and refresh LFTVBT](docs/ios-installation.md).
- **Android and device firmware:** ask in the Discord for the current testing builds and setup instructions.
- [iOS test builds and release notes](https://github.com/reposandreps/LFTVBT/releases).

## Hardware

The project uses the [M5StickS3](https://shop.m5stack.com/products/m5sticks3-esp32s3-mini-iot-dev-kit). I'm also exploring the [Watch Accessory Kit](https://shop.m5stack.com/products/watch-accessory-kit-for-m5stick-series) and [Clip-A-Brick Kit](https://shop.m5stack.com/products/m5stack-clip-a-brick-kit?variant=45762860155137) as mounting options.

Mounting options are still being tested. These links are not a validated assembly guide.

## Want to get started with VBT now?

You can already measure bar velocity using [QWIK VBT](https://qwik-vbt.com/) or a device like the [RepOne Tether](https://www.reponestrength.com/tether).

My free [Load-Velocity Profile Generator and testing protocol](https://strengthcoaching.online/resources/load-velocity-profile-generator) helps you use that data to estimate your 1RM and build a relative-intensity reference table. It supports exports from QWIK VBT and RepOne.
