#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc -swift-version 5 -whole-module-optimization LFTVBT/V4Core.swift LFTVBT/RepOneEvidence.swift LFTVBT/VideoCamera.swift tests/VideoWriterTests.swift -o "$work/video-tests"
"$work/video-tests" "$work"
