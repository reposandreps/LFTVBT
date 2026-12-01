---
type: how-to
status: current
---

# Using LFTVBT on Android

Already installed the [app](android-installation.md) and [firmware](firmware-installation.md)? Here's how to record your first set. For the hardware, see the [mounting guide](mounting-guide.md).

LFTVBT currently records raw motion data. It doesn't calculate bar speed yet. RepOne and video are optional.

## Connect your device

Switch on the M5StickS3 and open LFTVBT. Allow Bluetooth access (and location while using the app on Android 11).

Under **Session**, open **Choose M5 device**, tap **Scan for M5** and select the device with the matching ID. The app connects when you select it. Wait until it says **Ready**. You don't need to pair it in your phone's Bluetooth settings.

<img src="user-guide/images/app-session.svg" width="370" alt="Session screen before connecting">
<img src="user-guide/images/app-connected.svg" width="370" alt="M5 connected and ready">

The screen on the M5 turns off after three minutes of inactivity. Press the blue button to wake it up. It stays on while recording.

<img src="user-guide/images/device-controls.svg" width="620" alt="Illustration of the device buttons">

If you also have a RepOne Tether, turn on **RepOne reference** and connect it separately. If it won't connect, close RepOne Personal and pull the tether out once to wake it up. Otherwise, leave it off.

## Calibration

Open **Calibration** and choose Basic (one position), Standard (three) or Extended (six). Follow the pictures in the app and tap **Record pose · 5 s** and hold the device still for each recording. Repeat any positions the app flags.

<img src="user-guide/images/app-calibration.svg" width="370" alt="Calibration screen">

These recordings are for later analysis. Follow the testing instructions in Discord for when to calibrate.

## Record a set

1. Check that the device is [securely attached to the bar](mounting-guide.md).
2. Under **Next set**, enter the exercise, weight and set number. Reps and RPE are optional.
3. Tap **Start recording**. Wait for the timer to start, do your set, then tap **Stop & verify**. Keep the bar still briefly before and after the set.
4. Wait for **Saved** before starting another recording or switching off the M5.

<img src="user-guide/images/app-setup.svg" width="430" alt="Next set details">
<img src="user-guide/images/app-recording.svg" width="370" alt="Recording a set">
<img src="user-guide/images/app-saved.svg" width="370" alt="Saved set">

Saved means the raw recording has been checked, not that bar speed has been validated.

You can also choose a timed recording under **Recording options**, or tap **Start rest** to time your rest between sets.

<img src="user-guide/images/app-rest.svg" width="430" alt="Rest timer">

## Record video (optional)

Tap **Camera**, choose your front or rear camera and frame the lift. Start and stop recording from the camera screen. Keep your phone clear of the lifting area and avoid filming other people.

The app requests 60 FPS, but the actual frame rate depends on your phone. Videos are silent and saved to the app. By default they're also copied to the LFTVBT album in your gallery; you can turn this off under **Recording options**. Your usual photo backup settings still apply.

## Save your recordings

Open **Recordings** to check your sets and edit their details.

<img src="user-guide/images/app-recordings.svg" width="500" alt="Recordings and export controls">

Select the sets you want (or tap **Select verified**). To include calibration recordings, open **Calibration captures** and tap **Select verified calibration**. Tap **Export** and save the ZIP somewhere on your phone. To save a video separately, open its set and use the video export or gallery option.

**Keep your recordings for now.** We're not accepting data submissions yet. Please don't send recordings, videos or diagnostic files to the project, even in private messages. The app doesn't upload anything automatically.

## Having trouble?

If the M5 disconnects during a recording, keep it switched on, reconnect to the same device and use **Stop & recover original** if offered. Don't start a new set or reset the M5 first. Keep failed recordings too.

If you have questions, [join the Discord](https://discord.gg/b9uUA4tuAM). Let me know what happened, which app and firmware versions you're using and any error message. Hide personal details in screenshots.

*The app screenshots are cropped or redacted examples. The device button image is an illustration.*
