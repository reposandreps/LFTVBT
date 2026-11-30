---
type: how-to
status: current
---

# Install LFTVBT on your iPhone

LFTVBT is an experimental app for recording data from the M5StickS3 motion sensor. It is not available in the Apple App Store yet. This guide takes you through installing it for testing, using **AltStore Classic**.

Everything in this guide is free. You do not need to pay for an Apple Developer membership, and you do not need to jailbreak your iPhone.

## Before you start

You will need:

- An iPhone running iOS 17 or newer. To check, open **Settings → General → About** and look for the iOS version.
- A Mac (macOS 11 or newer) or Windows PC (Windows 10 or newer) that you can use for the initial setup.
- A USB cable that can transfer data, not just charge your phone.
- Your Apple Account (formerly called Apple ID), its password and access to any verification codes.
- A Wi-Fi connection.

You will install two free apps on your iPhone: **AltStore Classic**, which installs and updates LFTVBT, and **LocalDevVPN**, which lets AltStore do this without your computer after the first setup.

Already have AltStore Classic 2.3 or newer? Skip to [step 3](#3-set-up-remote-altserver).

## 1. Install AltStore Classic using your computer

Open [altstore.io](https://altstore.io/) on your computer. Scroll to **AltStore Classic** and download **AltServer** for your computer.

**Choose Classic, not AltStore PAL.** PAL is a different app marketplace and cannot install this version of LFTVBT.

Follow only the instructions for your computer: [Mac](#on-a-mac) or [Windows](#on-a-windows-pc). Then continue to [step 2](#2-allow-altstore-to-run-on-your-iphone).

### On a Mac

1. Download AltServer from the [official download page](https://altstore.io/).
2. Open the downloaded ZIP file. Drag **AltServer.app** into your **Applications** folder, then double-click it to open it.
3. Plug in your unlocked iPhone. If your iPhone or Mac asks whether you trust the other device, select **Trust** and enter your iPhone passcode if prompted.
4. Open **Finder**, select your iPhone in the sidebar, and under **General** tick **Show this iPhone when on Wi-Fi**. Click **Apply** if shown.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/878b40c6-6ef3-4f18-858e-7fa266818163.jpeg" width="620" alt="Finder General settings for an iPhone, including Show this iPhone when on Wi-Fi">

5. Click the small diamond-shaped AltServer icon in the menu bar at the top of your Mac. Choose **Install AltStore**, then select your iPhone.
6. Enter your Apple Account email and password in the official AltServer window. Complete any Apple verification prompts.
7. Keep your phone connected and unlocked until AltServer confirms the installation.

[Official Mac instructions and screen recordings](https://faq.altstore.io/altstore-classic/how-to-install-altstore-macos)

### On a Windows PC

1. Install **iTunes** and **iCloud for Windows** using the direct Apple download links in the [official Windows instructions](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows). Use those versions rather than the Microsoft Store versions unless you are following AltStore's alternate setup instructions.
2. Download AltServer for Windows from [altstore.io](https://altstore.io/).
3. Right-click the downloaded ZIP file, choose **Extract All**, open the extracted folder and run **Setup.exe**.
4. Search for **AltServer** in the Start menu. Right-click it and choose **Run as administrator**. If Windows asks, allow access on private networks.
5. Connect your unlocked iPhone with a USB cable. Tap **Trust** if your phone asks and enter its passcode.
6. Open iTunes, sign in with your Apple Account if needed, select your phone and enable **Sync with this iPhone over Wi-Fi**. Click **Apply**.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/002_sync-iphone-over-wifi-1999751-0242f5c1b2814ecaac3b49815c365c59.webp" width="620" alt="iTunes iPhone settings showing the Wi-Fi sync option">

7. Click the AltServer icon in the notification area near the Windows clock. You may need to click the small up arrow to reveal it. Select **Install AltStore**, then your iPhone.
8. Enter your Apple Account details in the official AltServer window and complete any Apple verification prompts. Wait for the installation confirmation.

[Official Windows instructions and screen recordings](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows)

Only enter your Apple Account password in AltServer or Apple's own sign-in prompts. LFTVBT does not need your password, and nobody on the project needs your verification codes.

## 2. Allow AltStore to run on your iPhone

AltStore should now appear on your iPhone's Home Screen or in the App Library.

1. On your iPhone, open **Settings → General → VPN & Device Management**.
2. Under **Developer App**, tap your Apple Account, then tap **Trust** (or **Allow**) and follow any confirmation or restart prompts.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/Trusting%20Developer%20(3).png" width="360" alt="iPhone developer trust screen in Settings">

3. Open **Settings → Privacy & Security → Developer Mode**. Switch **Developer Mode** on.
4. Restart the iPhone when asked. After restarting, unlock it and confirm **Turn On** if prompted.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/FcejvMRXgAE8k3R.jpg" width="360" alt="iPhone Developer Mode settings and restart or confirmation prompts">

Developer Mode is Apple's setting for running development apps outside the App Store. Only install apps from developers you trust.

5. Open **AltStore**. You should be able to reach its main screen. If you see a message about an untrusted developer, repeat the trust step above.

If AltStore is already installed but the remote setup option is missing, update AltStore to the latest Classic version using the official AltServer before continuing.

## 3. Set up Remote AltServer

This is a one-time setup that lets you install and renew apps over Wi-Fi without keeping your computer running.

Keep your iPhone connected to the computer for now, with AltServer open.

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

The remote service is built into AltStore. Use its default public server; you do not need to enter your own server address. You can now unplug your iPhone and quit AltServer on your computer.

[Official Remote AltServer instructions](https://faq.altstore.io/altstore-classic/remote-altservers)

## 4. Add LFTVBT to AltStore and install it

Make sure your iPhone is connected to Wi-Fi and **LocalDevVPN** says it is connected.

Open this link on your iPhone:

**[Add the LFTVBT source to AltStore](https://altstore.io/source/reposandreps.github.io/LFTVBT/altstore.json)**

If that does not open AltStore, add it manually:

1. Copy the following address (you can press and hold the text on your phone):

   `https://reposandreps.github.io/LFTVBT/altstore.json`

2. Open AltStore, tap **Sources** at the bottom, and tap the **+** button.
3. Paste the address into the source URL field. Select **Add Source** when the LFTVBT source appears.

Adding a source is like adding a new app catalogue. You only need to add the LFTVBT source once.

4. In AltStore, open **Browse** or tap the LFTVBT source. Select **LFTVBT**, then tap the install button (it may say **FREE**).
5. Sign in with the same Apple Account if AltStore asks. If asked whether to remove app extensions, choose **Keep App Extensions** so the recording Live Activity remains available.
6. Wait for the installation to finish. Tap **Open** or launch LFTVBT from your Home Screen.

<img src="ios-guide/images/lftvbt-installed.svg" width="400" alt="Actual LFTVBT listing in AltStore showing Open after installation">

7. Open AltStore's **My Apps** tab. Both AltStore and LFTVBT should be listed as active. If LFTVBT opens and appears here, it is ready for future updates and refreshes.

LFTVBT is an early test build for collecting raw sensor data, not a validated velocity measurement app. Follow the testing instructions agreed with the project when you start recording.

## 5. Keep LFTVBT working and install updates

Apps installed with a free Apple Account need to be renewed every seven days. AltStore calls this a **refresh**. Refreshing does not normally delete recordings.

To refresh:

1. Connect your iPhone to Wi-Fi.
2. Open LocalDevVPN and tap **Connect** if needed.
3. Open AltStore and tap **My Apps → Refresh All**.
4. Wait for the expiry indicators for AltStore and LFTVBT to return to seven days.

<img src="https://raw.githubusercontent.com/altstoreio/FAQ/8408480011c19aff6a3e59b4f779b43aecbaf489/.gitbook/assets/IMG_3952.jpeg" width="310" alt="AltStore My Apps screen with Refresh All and app expiry indicators">

*The screenshot shows an earlier AltStore layout with example apps. Look for LFTVBT in your own list.*

AltStore can attempt to refresh in the background. Until automatic renewal has been confirmed on your device, manually check every few days and refresh before either app expires. You can disconnect LocalDevVPN after refreshing or updating; turn it on again when needed. It is not required for recording training data in LFTVBT.

To install a new version, open **My Apps** and tap the available **Update** button for LFTVBT. Use the same Apple Account and keep the extensions.

**Do not delete LFTVBT before updating or refreshing.** Deleting the app can remove your recordings. Export important recordings before updating.

## If something goes wrong

| Problem | What to try |
| --- | --- |
| Your computer cannot see your iPhone | Unlock the iPhone, check the USB cable supports data, accept the trust prompt, and check Finder or iTunes before retrying AltServer. |
| AltStore does not open | Check developer trust and Developer Mode in step 2. If AltStore has expired, reconnect to your computer and install AltStore over the existing installation without deleting it. |
| No Remote AltServer option | Check that AltStore Classic is version 2.3 or newer and update using official AltServer if necessary. |
| Remote server unavailable or cannot connect | Check Wi-Fi (not mobile data), open LocalDevVPN and confirm it is connected. Restart the iPhone if necessary. In AltStore Settings → Remote AltServer → Choose Server, try another built-in server. |
| No free app slots or App IDs | A free Apple Account normally allows three active sideloaded apps including AltStore, and ten App IDs at a time. Extensions also use App IDs. If you have other sideloaded apps, ask for help before removing them; App IDs expire after a week. |
| LFTVBT is missing from Browse | Check that the source was added under Sources and that the URL is correct. Refresh AltStore's catalogue. |
| LFTVBT is expired or won't open | First try Refresh All in AltStore over Wi-Fi with LocalDevVPN enabled. If AltStore itself has expired, reinstall AltStore with the computer as above, without deleting LFTVBT. |

If you get stuck, ask in the [LFTVBT Discord](https://discord.gg/b9uUA4tuAM). Tell us whether you use Mac or Windows, your iOS and AltStore versions, and which step you reached. A screenshot of the error helps, but hide any Apple Account details, passwords or verification codes. Do not post private recordings publicly.

For further AltStore help, see the [official troubleshooting guide](https://faq.altstore.io/altstore-classic/troubleshooting-guide).

---

Setup screenshots are linked from the official [AltStore documentation](https://faq.altstore.io/), including the Developer Mode image credited there to 9to5Mac. The LFTVBT listing is a cropped screenshot from our actual iPhone installation.