---
type: how-to
status: current
---

# Using LFTVBT on iPhone

Already installed the [app](ios-installation.md) and [firmware](firmware-installation.md)? Here's how to record your first set. For the hardware, see the [mounting guide](mounting-guide.md).

LFTVBT currently records raw motion data. It doesn't calculate bar speed yet. RepOne and video are optional.

## Connect your device

Switch on the M5StickS3 and open LFTVBT. Allow Bluetooth access.

In **Session**, open **Choose M5 device**, tap **Scan for M5** and choose the device with the matching ID. Wait for **M5 · Connected**. You don't need to pair it in your phone's Bluetooth settings.

<img src="ios-user-guide/images/01-connected.svg" width="300" alt="M5 connected and ready">

If you have a RepOne Tether, you can turn on **RepOne reference** and connect it separately. Otherwise, leave it off.

## Calibration

Open **Calibration** and choose Basic (one position), Standard (three) or Extended (six). Follow the pictures in the app and tap **Record pose · 5 s** for each position. Keep the device still and repeat any positions the app flags.

<img src="ios-user-guide/images/02-calibration.svg" width="300" alt="Calibration screen">

These recordings are for later analysis. Follow the testing instructions in Discord for when to calibrate.

## Record a set

1. Check that the device is [securely attached to the bar](mounting-guide.md).
2. Under **Next set**, enter the exercise, weight and set number. Choose **Open-ended** to stop manually or **Timed** to set a duration.
3. Tap **Start recording**. Wait for the timer to start, do your set, then tap **Stop & verify** (or wait for the timer to finish). Keep the bar still briefly before and after the set.
4. Wait for **Saved** before starting another recording or switching off the M5.

<img src="ios-user-guide/images/03-recording.svg" width="300" alt="Recording a set">
<img src="ios-user-guide/images/04-saved.svg" width="300" alt="Saved set">

Saved means the raw recording has been checked, not that bar speed has been validated. You can also tap **Start rest** to time your rest between sets.

## Record video (optional)

Tap **Camera**, choose your front or rear camera and frame the lift. Start and stop recording from the camera screen. Keep the app open while filming, as leaving it can cut the video short. Keep your phone clear of the lifting area and avoid filming other people.

The original clip stays in the app. **Automatically save videos to Photos** also copies it to your camera roll if you allow Photos access. Your usual photo backup settings still apply.

## Save your recordings

Open **Recordings** to check your sets and edit their details. Tap **Select verified** to select all saved sets, or choose individual ones. To include calibration recordings, open **Calibration captures** and tap **Select verified calibration**.

<img src="ios-user-guide/images/05-recordings.svg" width="300" alt="Recordings and export controls">

Tap **Export** and choose **Save to Files** to keep the ZIP. To save a video separately, open its set and tap **Export original video + timing**.

**Keep your recordings for now.** We're not accepting data submissions yet. Please don't send recordings, videos or diagnostic files to the project, even in private messages. The app doesn't upload anything automatically.

## Having trouble?

If the M5 disconnects during a recording, keep it switched on, reconnect to the same device and use **Recover original** or **Stop & recover original** if offered. Don't start a new set or reset the device first. Keep failed recordings too.

If the app has expired, see the [refresh instructions](ios-installation.md#5-keep-lftvbt-working-and-install-updates). For other questions, [join the Discord](https://discord.gg/b9uUA4tuAM). Hide personal details in any screenshots you post.

*Screenshots from iPhone build 3, cropped to hide previous recording details.*
