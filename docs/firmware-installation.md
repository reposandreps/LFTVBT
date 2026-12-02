---
type: how-to
status: current
---

# Install LFTVBT firmware on the M5StickS3

[Open the firmware installer](https://reposandreps.github.io/LFTVBT/get-started.html#firmware) · [Android app](android-installation.md) · [iPhone app](ios-installation.md)

You need an **M5StickS3** (not an M5StickC or another model), a computer with Chrome or Edge, and a USB data cable. Firmware is the software that runs on the device. Installation replaces the existing firmware. Check the installer page for availability before starting.

## Install or update

1. Finish recording and save your recordings in the phone app.
2. Connect the M5StickS3 to your computer by USB.
3. Open the installer page and choose **Install firmware**.
4. Select the M5StickS3 in the browser's connection prompt (it may be called USB JTAG/serial debug unit). Click **Connect**.
5. Choose **Install LFTVBT M5StickS3**.

   <img src="firmware-guide/images/install-menu.png" width="330" alt="LFTVBT M5StickS3 installation menu">

6. Leave **Erase device** unchecked for a normal installation or update. For a clean installation, select it only if you are happy to lose all existing device data and settings. Click **Next**.

   <img src="firmware-guide/images/erase-option.png" width="500" alt="Erase device checkbox left unchecked">

7. Confirm by clicking **Install**. Do not disconnect or power off during installation.

   <img src="firmware-guide/images/confirm-installation.png" width="360" alt="Firmware installation confirmation">

8. Wait until installation is complete and the device shows the LFTVBT screen. Close the installer, disconnect the cable and connect from the phone app.

   <img src="firmware-guide/images/installation-complete.png" width="300" alt="Installation complete">

## If installation fails

Try another USB data cable or USB port, and close other programs connected to the device. If it still fails or does not start after installation, leave it connected and ask for help before erasing or attempting recovery.

[Release notes and checksums](https://github.com/reposandreps/LFTVBT/releases) · [Testing community](https://discord.gg/b9uUA4tuAM)

Once your firmware is installed, follow the [mounting guide](mounting-guide.md) and the [Android user guide](lftvbt-user-guide.md) or [iPhone user guide](ios-user-guide.md).

[Software licences and third-party notices](../THIRD_PARTY_NOTICES.md).
