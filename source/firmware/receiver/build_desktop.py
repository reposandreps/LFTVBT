#!/usr/bin/env python3
"""Build the same LFTVBT desktop source for the host operating system.

Only package on the target OS; PyInstaller does not cross-compile. The
packaged child runs the existing capture_fifo_v4.main(), not another receiver.
"""
from __future__ import annotations

import argparse
import plistlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLUETOOTH_USAGE = (
    "LFTVBT uses Bluetooth to connect to and record motion data "
    "from the LFTVBT sensor or optional RepOne reference Tether."
)


def executable_path(root: Path) -> Path:
    if sys.platform == "darwin":
        return root / "dist" / "LFTVBT.app" / "Contents" / "MacOS" / "LFTVBT"
    return root / "dist" / "LFTVBT" / ("LFTVBT.exe" if sys.platform == "win32" else "LFTVBT")


def macos_bundle(root: Path) -> Path:
    return root / "dist" / "LFTVBT.app"


def configure_macos_bluetooth(root: Path, *, bundle_identifier=None, display_name=None) -> None:
    if sys.platform != "darwin":
        return
    bundle = macos_bundle(root)
    plist_path = bundle / "Contents" / "Info.plist"
    with plist_path.open("rb") as file:
        info = plistlib.load(file)
    info["NSBluetoothAlwaysUsageDescription"] = BLUETOOTH_USAGE
    if bundle_identifier:
        info["CFBundleIdentifier"] = bundle_identifier
    if display_name:
        info["CFBundleDisplayName"] = display_name
    with plist_path.open("wb") as file:
        plistlib.dump(info, file)
    # PyInstaller signs before this Info.plist update. Re-sign for local QA;
    # Developer ID signing/notarization is a separate release requirement.
    subprocess.run(
        ["codesign", "--force", "--deep", "--sign", "-", str(bundle)], check=True,
    )


def verify_macos_bluetooth(root: Path, *, bundle_identifier=None, display_name=None) -> None:
    if sys.platform != "darwin":
        return
    bundle = macos_bundle(root)
    with (bundle / "Contents" / "Info.plist").open("rb") as file:
        info = plistlib.load(file)
    if info.get("NSBluetoothAlwaysUsageDescription") != BLUETOOTH_USAGE:
        raise RuntimeError("macOS Bluetooth usage description missing from packaged app")
    if bundle_identifier and info.get("CFBundleIdentifier") != bundle_identifier:
        raise RuntimeError("QA bundle identifier missing from packaged app")
    if display_name and info.get("CFBundleDisplayName") != display_name:
        raise RuntimeError("QA display name missing from packaged app")
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)


def verify_receiver(executable: Path) -> None:
    """Small frozen CLI smoke; hardware CRC must be qualified separately."""
    if not executable.is_file():
        raise FileNotFoundError(f"Built receiver not found: {executable}")
    test = subprocess.run(
        [str(executable), "--capture-receiver", "--help"],
        capture_output=True, text=True, timeout=30, check=True,
    )
    if "--stdin-stop" not in test.stdout or "--prefix" not in test.stdout:
        raise RuntimeError("Frozen receiver dispatch failed to expose v4 CLI")
    reference = subprocess.run(
        [str(executable), '--repone-receiver', '--help'],
        capture_output=True, text=True, timeout=30, check=True,
    )
    if '--device-id' not in reference.stdout or '--stdin-stop' not in reference.stdout:
        raise RuntimeError('Frozen RepOne receiver dispatch failed')
    print(f"Packaged M5 + optional RepOne receiver dispatch PASS: {executable}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-root", type=Path, default=HERE / ".build-desktop",
        help="isolated build output, never the capture directory",
    )
    parser.add_argument(
        "--verify-only", action="store_true",
        help="smoke-test an already built bundle without rebuilding",
    )
    parser.add_argument('--bundle-identifier', default=None,
                        help='optional separate macOS QA app identity')
    parser.add_argument('--display-name', default=None,
                        help='optional Finder display name for a QA build')
    args = parser.parse_args()
    output = args.output_root.expanduser().resolve()
    target = executable_path(output)
    if not args.verify_only:
        for kind in ("dist", "work", "spec"):
            (output / kind).mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, "-m", "PyInstaller",
            "--onedir", "--windowed", "--name", "LFTVBT",
            "--noconfirm", "--clean",
            "--distpath", str(output / "dist"),
            "--workpath", str(output / "work"),
            "--specpath", str(output / "spec"),
            str(HERE / "capture_gui_v4.py"),
        ]
        subprocess.run(command, check=True, cwd=HERE)
        configure_macos_bluetooth(output, bundle_identifier=args.bundle_identifier,
                                  display_name=args.display_name)
    verify_macos_bluetooth(output, bundle_identifier=args.bundle_identifier,
                           display_name=args.display_name)
    verify_receiver(target)


if __name__ == "__main__":
    main()