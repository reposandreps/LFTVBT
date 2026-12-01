---
type: how-to
status: current
---

# Install LFTVBT on your iPhone

[All installation options](https://reposandreps.github.io/LFTVBT/get-started.html) · [Device firmware](firmware-installation.md) · [Install from AltStore](#4-add-lftvbt-to-altstore-and-install-it) · [Refresh or update](#5-keep-lftvbt-working-and-install-updates) · [First recording](#6-connect-and-record) · [Troubleshooting](#if-something-goes-wrong)

Install LFTVBT using **AltStore Classic** for free, without a paid Apple Developer membership or jailbreak. It is an experimental data collector, not a validated velocity meter. The latest build is offered automatically through the [LFTVBT AltStore source](https://reposandreps.github.io/LFTVBT/altstore.json); check the [Get Started page](https://reposandreps.github.io/LFTVBT/get-started.html#iphone) for its version.

New to AltStore? Follow steps 1–4. Already installed LFTVBT? Go straight to [step 5](#5-keep-lftvbt-working-and-install-updates).

## Before you start

You will need:

- An iPhone running iOS 17 or newer. To check, open **Settings → General → About** and look for the iOS version.
- A Mac (macOS 11 or newer) or Windows PC (Windows 10 or newer) that you can use for the initial setup.
- A USB cable that can transfer data, not just charge your phone.
- Your Apple Account (formerly called Apple ID), its password and access to any verification codes.
- A Wi-Fi connection.
- To collect motion data, an M5StickS3 with [LFTVBT firmware installed](firmware-installation.md). You can install the iPhone app first.

**AltStore Classic** is the app installer on your iPhone. **AltServer** runs on your computer for the initial setup. **LocalDevVPN** allows AltStore to use a remote signing server over Wi-Fi after setup, so you normally do not need your computer for updates or refreshes.

Already have AltStore Classic 2.3 or newer working on your iPhone? Skip to [step 3](#3-set-up-remote-altserver), or [step 4](#4-add-lftvbt-to-altstore-and-install-it) if Remote AltServer is already set up.

## 1. Install AltStore Classic using your computer

Download **AltServer** from the **AltStore Classic** section of [altstore.io](https://altstore.io/) on your computer. Do not select AltStore PAL.

Follow only the instructions for your computer: [Mac](#on-a-mac) or [Windows](#on-a-windows-pc). Then continue to [step 2](#2-allow-altstore-to-run-on-your-iphone).

### On a Mac

1. Open the downloaded ZIP file.
2. Drag **AltServer.app** into your **Applications** folder, then double-click it to open it.
3. Plug in your unlocked iPhone. If your iPhone or Mac asks whether you trust the other device, select **Trust** and enter your iPhone passcode if prompted.
4. Open **Finder**, select your iPhone in the sidebar, and under **General** tick **Show this iPhone when on Wi-Fi**. Click **Apply** if shown.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/878b40c6-6ef3-4f18-858e-7fa266818163.jpeg" width="620" alt="Finder General settings for an iPhone, including Show this iPhone when on Wi-Fi">

5. Click the small diamond-shaped AltServer icon in the menu bar at the top of your Mac. Choose **Install AltStore**, then select your iPhone.
6. Enter your Apple Account email and password in the official AltServer window. Complete any Apple verification prompts.
7. Keep your phone connected and unlocked until AltServer confirms the installation.

[Official Mac instructions and screen recordings](https://faq.altstore.io/altstore-classic/how-to-install-altstore-macos)

### On a Windows PC

1. Install **iTunes** and **iCloud for Windows** using the Apple download links in the [official Windows instructions](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows), rather than the Microsoft Store.
2. Right-click the AltServer ZIP file and choose **Extract All**.
3. Open the extracted folder and run **Setup.exe**.
4. Search for **AltServer** in the Start menu. Right-click it and choose **Run as administrator**. If Windows asks, allow access on private networks.
5. Connect your unlocked iPhone with a USB cable. Tap **Trust** if your phone asks and enter its passcode.
6. Open iTunes, sign in with your Apple Account if needed, select your phone and enable **Sync with this iPhone over Wi-Fi**. Click **Apply**.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/002_sync-iphone-over-wifi-1999751-0242f5c1b2814ecaac3b49815c365c59.webp" width="620" alt="iTunes iPhone settings showing the Wi-Fi sync option">

7. Click the AltServer icon in the notification area near the Windows clock. You may need to click the small up arrow to reveal it. Select **Install AltStore**, then your iPhone.
8. Enter your Apple Account details in the official AltServer window and complete any Apple verification prompts. Wait for the installation confirmation.

[Official Windows instructions and screen recordings](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows)

Only enter your Apple Account password in the official AltServer or Apple sign-in window. Never share your password or verification codes with the LFTVBT project.

## 2. Allow AltStore to run on your iPhone

AltStore should now appear on your iPhone's Home Screen or in the App Library.

1. On your iPhone, open **Settings → General → VPN & Device Management**.
2. Under **Developer App**, tap your Apple Account, then tap **Trust** (or **Allow**) and follow any confirmation or restart prompts.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/Trusting%20Developer%20(3).png" width="360" alt="iPhone developer trust screen in Settings">

3. Open **Settings → Privacy & Security → Developer Mode**. Switch **Developer Mode** on.
4. Restart the iPhone when asked. After restarting, unlock it and confirm **Turn On** if prompted.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/FcejvMRXgAE8k3R.jpg" width="360" alt="iPhone Developer Mode settings and restart or confirmation prompts">

Only install development apps from developers you trust.

5. Open **AltStore** on your iPhone.

## 3. Set up Remote AltServer

Keep your iPhone connected to your computer with AltServer open.

1. In AltStore on your iPhone, tap **Settings** at the bottom right.
2. Find **Remote AltServer** and tap **Set up Remote AltServer…**.
3. Follow the setup wizard. When it asks you to connect to a computer, keep the phone plugged in and tap **Pair with AltServer**. If your version offers a pairing step on the phone itself, follow that prompt instead.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_4957.PNG" width="310" alt="AltStore Settings showing Set up Remote AltServer">
<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_4958.PNG" width="310" alt="Remote AltServer setup screen asking you to connect to a computer">

4. When asked, install [LocalDevVPN from the App Store](https://apps.apple.com/app/id6755608044).
5. Open **LocalDevVPN**, tap **Connect**, and tap **Allow** when iOS asks to add a VPN configuration. Enter your passcode if prompted.
6. Return to AltStore and finish the setup. Keep your iPhone on Wi-Fi and LocalDevVPN connected.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_4960.PNG" width="310" alt="Remote AltServer wizard prompting installation of LocalDevVPN">
<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_4961.PNG" width="310" alt="Remote AltServer setup complete screen explaining Wi-Fi and VPN">

In AltStore Settings, turn on **Prefer Remote AltServer** if it is available. Use a built-in remote server. Once setup is complete, AltStore supports installation and renewal without the computer. If the remote route fails, keep or reconnect your computer with AltServer running as a fallback.

[Official Remote AltServer instructions](https://faq.altstore.io/altstore-classic/remote-altservers)

## 4. Add LFTVBT to AltStore and install it

Make sure your iPhone is connected to Wi-Fi and **LocalDevVPN** says it is connected.

Open this link on your iPhone:

**[Add the LFTVBT source to AltStore](https://altstore.io/source/reposandreps.github.io/LFTVBT/altstore.json)**

If the link does not work, copy this address:

`https://reposandreps.github.io/LFTVBT/altstore.json`

Open AltStore → **Sources → +**, paste the address and tap **Add Source**.

Once the source is added:

1. Select **LFTVBT** in the source or **Browse** tab and tap the install button (**FREE**).
2. Sign in with the same Apple Account if asked. Choose **Keep App Extensions** if prompted to retain the recording Live Activity (the timer shown on the Lock Screen).
3. When installation finishes, tap **Open** or launch LFTVBT from your Home Screen.

<img src="ios-guide/images/lftvbt-installed.svg" width="400" alt="Actual LFTVBT listing in AltStore showing Open after installation">

4. Check **My Apps** in AltStore. Both AltStore and LFTVBT should be listed as active. Continue to [connect and record](#6-connect-and-record) when your sensor is ready.

## 5. Keep LFTVBT working and install updates

Apps installed with a free Apple Account need to be renewed every seven days. AltStore calls this a **refresh**. Refreshing does not normally delete recordings.

To refresh (before either app expires):

1. Connect your iPhone to Wi-Fi.
2. Open LocalDevVPN and tap **Connect** if needed.
3. Open AltStore and tap **My Apps → Refresh All**. For LFTVBT alone, touch and hold its entry and choose **Refresh**.
4. Wait for the expiry indicators for AltStore and LFTVBT to return to seven days.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_3952.jpeg" width="310" alt="AltStore My Apps screen with Refresh All and app expiry indicators">

*The screenshot shows an earlier AltStore layout with example apps. Look for LFTVBT in your own list.*

AltStore attempts to refresh apps in the background, but check every few days and refresh manually before either app expires. You can disconnect LocalDevVPN after refreshing or updating; LFTVBT does not need it to record training data.

To install a new version, finish recording and export important recordings first. Open **My Apps** and tap **Update** for LFTVBT. If a new build is not showing, close and reopen AltStore to reload the source. Keep the same Apple Account and the app extensions. Open LFTVBT afterwards and check that your recordings are still present.

See the [iOS release notes](https://github.com/reposandreps/LFTVBT/releases) for changes in each test build.

**Do not delete LFTVBT before updating or refreshing.** Deleting the app can remove your recordings. Export important recordings before updating.

## 6. Connect and record

1. Switch on the M5StickS3 with [LFTVBT firmware installed](firmware-installation.md). Open LFTVBT and allow Bluetooth access. Disconnect any other phone or desktop collector from the sensor first.
2. In **Session**, open **Choose M5 device**, tap **Scan for M5** and select the device with the matching ID on its screen. You do not need to pair in the iPhone's Bluetooth settings.
3. Wait for **M5 · Connected**. Leave the optional RepOne reference off unless you have that device. Use **Calibration** for a stationary reference if needed; follow the on-screen positioning instructions.
4. Tap **Start recording**. For a manual recording, tap **Stop & verify** when finished. Wait for **Saved** before switching off the sensor or closing the app.
5. In **Recordings**, check the saved set. For raw data export, tap **Select verified**; this selects all verified sets. Tap **Clear** and select the specific sets you want if you only need some of them. Tap **Export** with the correct count, then choose **Save to Files** to keep the ZIP or share it with a researcher you trust. Keep original recordings until the transfer is confirmed.

Camera recording is optional. Allow camera and add-only Photos access if you want to record and save training clips. Original video export is separate from the raw-data ZIP. LFTVBT does not automatically upload recordings.

## If something goes wrong

| Problem | What to try |
| --- | --- |
| Your computer cannot see your iPhone | Unlock the iPhone, check the USB cable supports data, accept the trust prompt, and check Finder or iTunes before retrying AltServer. |
| AltStore does not open | Check [step 2](#2-allow-altstore-to-run-on-your-iphone). If AltStore has expired, reinstall it using your computer without deleting the existing app. |
| No Remote AltServer option | Check that AltStore Classic is version 2.3 or newer and update using official AltServer if necessary. |
| Remote server unavailable or cannot connect | Check Wi-Fi (not mobile data), open LocalDevVPN and confirm it is connected. Restart the iPhone if necessary. In AltStore Settings → Remote AltServer → Choose Server, try another built-in server. |
| No free app slots or App IDs | Free accounts allow three active sideloaded apps (including AltStore) and ten App IDs. Extensions use IDs too. Ask for help before removing apps. |
| LFTVBT is missing from Browse or an update is missing | Check the [source address](https://reposandreps.github.io/LFTVBT/altstore.json) under Sources. Close and reopen AltStore to reload the catalogue. |
| M5 will not connect | Check that it is on, Bluetooth is allowed and no other collector is connected. In Session, try a fresh Scan for M5 and select the matching ID. If needed, reopen LFTVBT when no recording is active. |
| A recording cannot be verified | Do not delete it or reset the sensor. Keep the original data and follow the recovery prompt; ask the testing community for help. |
| LFTVBT has expired | Try **Refresh All** over Wi-Fi with LocalDevVPN connected. Do not delete LFTVBT. |

Need help? Ask in the [LFTVBT Discord](https://discord.gg/b9uUA4tuAM). Include the step you reached, your iOS and AltStore versions, and a screenshot of the error. Hide personal account details and never share passwords or verification codes.

For further AltStore help, see the [official troubleshooting guide](https://faq.altstore.io/altstore-classic/troubleshooting-guide).

---

Setup screenshots are linked from the official [AltStore documentation](https://faq.altstore.io/), including the Developer Mode image credited there to 9to5Mac.
