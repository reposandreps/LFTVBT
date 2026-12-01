#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc LFTVBT/V4Core.swift tests/V4CoreTests.swift -o "$work/core-tests"
"$work/core-tests"
