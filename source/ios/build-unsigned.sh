#!/bin/bash
set -euo pipefail

if [[ $# != 1 || "$1" != /* || "$1" != *.ipa ]]; then
    echo "Usage: bash ios/build-unsigned.sh /absolute/output.ipa" >&2
    exit 2
fi
out="$1"
[[ ! -e "$out" ]] || { echo "Output already exists: $out" >&2; exit 2; }
root="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Stage the project and generate the icon from the canonical Android vector,
# leaving the tracked sources and checkout unchanged.
mkdir -p "$tmp/project"
ditto "$root/LFTVBT" "$tmp/project/LFTVBT"
ditto "$root/LFTVBT.xcodeproj" "$tmp/project/LFTVBT.xcodeproj"
swift "$root/generate-app-icon.swift" \
    "$root/../android/app/src/main/res/drawable/lftvbt_icon.xml" \
    "$tmp/project/LFTVBT/Assets.xcassets/AppIcon.appiconset/AppIcon.png"

xcodebuild -version
xcodebuild -project "$tmp/project/LFTVBT.xcodeproj" -scheme LFTVBT \
    -configuration Release -sdk iphoneos \
    ARCHS=arm64 ONLY_ACTIVE_ARCH=NO \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO \
    -derivedDataPath "$tmp/derived" \
    CONFIGURATION_BUILD_DIR="$tmp/products" build

app="$tmp/products/LFTVBT.app"
test -f "$app/LFTVBT"
test -f "$app/Info.plist"
test -f "$app/PlugIns/RecordingWidget.appex/RecordingWidget"
test -f "$app/PlugIns/RecordingWidget.appex/Info.plist"
/usr/libexec/PlistBuddy -c 'Print :UIBackgroundModes:0' "$app/Info.plist" | grep -qx bluetooth-central
/usr/libexec/PlistBuddy -c 'Print :NSSupportsLiveActivities' "$app/Info.plist" | grep -qx true
if /usr/libexec/PlistBuddy -c 'Print :NSPhotoLibraryUsageDescription' "$app/Info.plist" >/dev/null 2>&1; then
    echo "Unexpected read/write Photos permission" >&2; exit 1
fi
test ! -e "$app/embedded.mobileprovision"
lipo -verify_arch arm64 "$app/LFTVBT"
mkdir -p "$tmp/Payload" "$(dirname "$out")"
ditto "$app" "$tmp/Payload/LFTVBT.app"
ditto -c -k --keepParent "$tmp/Payload" "$tmp/LFTVBT.ipa"
unzip -tq "$tmp/LFTVBT.ipa"
mv "$tmp/LFTVBT.ipa" "$out"
shasum -a 256 "$out"