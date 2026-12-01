#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc -swift-version 5 -whole-module-optimization LFTVBT/V4Core.swift LFTVBT/GalleryVideos.swift tests/GalleryReceiptTests.swift -o "$work/gallery-tests"
"$work/gallery-tests" "$work"
