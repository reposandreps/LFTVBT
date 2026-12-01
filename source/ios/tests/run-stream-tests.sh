#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc -O -swift-version 5 LFTVBT/V4Core.swift LFTVBT/TrialAnnotation.swift LFTVBT/V4Engine.swift tests/V4StreamTests.swift -o "$work/stream-tests"
mkdir "$work/results"
"$work/stream-tests" "$work/results"
python3 - "$work/results" <<'PYTHON'
import hashlib, json, pathlib, sys, zlib
for directory in sorted(pathlib.Path(sys.argv[1]).iterdir()):
    raw = (directory / "stream.fifo.bin").read_bytes()
    expected = (directory / "expected.bin").read_bytes()
    result = json.loads((directory / "stream.result.json").read_text())
    state = json.loads((directory / "stream.state.json").read_text())
    anchors = [json.loads(line) for line in (directory / "stream.anchors.jsonl").read_text().splitlines()]
    status = result["last_status"]
    crc = zlib.crc32(raw)
    assert raw == expected and crc == status["crc32"] == state["crc32"]
    assert len(raw) == status["produced"] == status["acknowledged"] == state["acked_offset"]
    assert status["mode"] == 5 and result["integrity"] == "PASS"
    assert len(anchors) == len(raw) // 416
    assert [a["start"] for a in anchors] == list(range(0, len(raw), 416))
    assert (result["gap_events"] > 0) == (directory.name == "interrupted")
    assert result["reconnections"] == (1 if directory.name == "interrupted" else 0)
    print(directory.name, "independent CRC", crc, "anchors", len(anchors),
          "SHA256", hashlib.sha256(raw).hexdigest())
PYTHON
