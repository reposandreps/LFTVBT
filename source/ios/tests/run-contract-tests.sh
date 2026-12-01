#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
zip_source="$(cd "${1:?Pass the pinned ZIPFoundation 0.9.20 Sources/ZIPFoundation directory}" && pwd)"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc -swift-version 5 -emit-library -emit-module -module-name ZIPFoundation "$zip_source"/*.swift -emit-module-path "$work/ZIPFoundation.swiftmodule" -o "$work/libZIPFoundation.dylib"
swiftc -swift-version 5 -I "$work" -L "$work" -lZIPFoundation LFTVBT/V4Core.swift LFTVBT/TrialAnnotation.swift LFTVBT/RepOneEvidence.swift LFTVBT/CalibrationQuality.swift LFTVBT/V4Engine.swift LFTVBT/V4Bundle.swift tests/V4ContractTests.swift -o "$work/contract-tests"
mkdir "$work/results"
DYLD_LIBRARY_PATH="$work" "$work/contract-tests" "$work/results"
for name in capture paired calibration; do
    python3 ../firmware/receiver/export_bundle_v1.py verify "$work/results/$name.zip"
    python3 ../firmware/receiver/export_bundle_v1.py import "$work/results/$name.zip" "$work/results/imported-$name"
done
python3 - "$work/results" <<'PYTHON'
import pathlib, sys, zipfile, json
root = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(root / "paired.zip") as archive:
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["schema_version"] == 2
    assert sum("reference" in trial for trial in manifest["trials"]) == 1
with zipfile.ZipFile(root / "video.zip") as archive:
    assert len(archive.namelist()) == 3
    for name in archive.namelist():
        assert archive.read(name) == (root / "captures" / name).read_bytes()
print("Paired v2 and original video ZIP byte checks PASS")
PYTHON