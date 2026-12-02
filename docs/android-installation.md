---
type: how-to
status: current
---

# Install LFTVBT on Android

[Download LFTVBT](https://reposandreps.github.io/LFTVBT/get-started.html#android) · [Install the sensor firmware](firmware-installation.md) · [iPhone installation](ios-installation.md)

You need Android 11 or newer. LFTVBT is an experimental data collector, not a validated velocity meter. Check the download page for availability before starting. The screenshots are from Android 11; prompts can look different on your phone.

## Install

1. On your phone, open the download page and tap **Download Android app**. If the browser warns about APK downloads, confirm only if you are downloading from the official LFTVBT page.
2. Open the downloaded APK (Android installation file) from your browser or Downloads folder.
3. If Android asks for permission, tap **Settings**, enable **Allow from this source**, then go back.

   <img src="android-guide/images/allow-install-source.png" width="360" alt="Android settings showing Allow from this source enabled for Chrome">

4. Tap **Install**.

   <img src="android-guide/images/install-confirm.png" width="360" alt="Android installation confirmation for LFTVBT">

5. If Google Play Protect recommends a scan, tap **Scan app** and continue only if it reports that the app is safe.

   <img src="android-guide/images/play-protect-scan.png" width="310" alt="Google Play Protect offering to scan LFTVBT">

6. When installation finishes, tap **Open**. Turn off the browser's installation permission again in Settings if you enabled it.

   <img src="android-guide/images/install-complete.png" width="360" alt="Android confirms LFTVBT installed, with the Open button">

## Update

Export important recordings first. Download and open the new APK from the same page. Confirm that Android offers an update to the existing LFTVBT app, then tap **Install** or **Update**. Follow the same permission and Play Protect prompts if they appear again. Do not uninstall LFTVBT, as this can delete your recordings. Check that they are still present afterwards.

<img src="android-guide/images/update-confirm.png" width="360" alt="Android asks to update LFTVBT and says existing data will not be lost">

## Connect

Switch on the M5StickS3 with LFTVBT firmware installed. Enable Bluetooth and allow nearby-device access when prompted. On Android 11, Bluetooth scanning requires location permission while using the app. Follow the [Android user guide](lftvbt-user-guide.md) to connect, calibrate, record and save your first set.

## If installation fails

Check your Android version, free storage and that the download finished. If Android blocks the installation or update, ask for help before uninstalling the app or changing security settings.

[Release notes and checksums](https://github.com/reposandreps/LFTVBT/releases) · [Testing community](https://discord.gg/b9uUA4tuAM)

[Software licences and third-party notices](../THIRD_PARTY_NOTICES.md).
