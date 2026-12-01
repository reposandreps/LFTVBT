"""Synthetic four-frame golden fixture plus lossless and rejection checks."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
import zlib
from export_bundle_v1 import pack_bundle, verify_bundle, import_bundle, MAX_FILE, MAX_TOTAL
from unittest.mock import patch

GOLDEN_SHA = "a87e5cd260f7a3b4e225633cb5efe77aeff7c874a3ddb814234277aa8a0e56ac"
EXPORT_ID = "3b7c2dde-6517-4f86-bef0-1d370e7f842b"
TIME = "2026-11-18T19:00:00+00:00"


def create_fixture(root, name, session=100, *, terminal=True):
    root.mkdir(parents=True, exist_ok=True)
    prefix = root / name
    raw = b"".join(struct.pack("<B6h", 0x8c, i, i+1, i+2, 100+i, 200+i, 300+i)
                   for i in range(4))
    assert hashlib.sha256(raw).hexdigest() == GOLDEN_SHA
    prefix.with_suffix(".fifo.bin").write_bytes(raw)
    prefix.with_suffix(".anchors.jsonl").write_text(json.dumps({
        "start": 0, "tick24": 400, "clock_start_us": 100,
        "clock_end_us": 120, "fifo_end_us": 150}) + "\n")
    crc = zlib.crc32(raw)
    prefix.with_suffix(".state.json").write_text(json.dumps({
        "version": 4, "session": session, "acked_offset": len(raw), "crc32": crc}))
    if terminal:
        prefix.with_suffix(".result.json").write_text(json.dumps({
            "integrity": "PASS", "session": session, "error": None,
            "finished_utc": TIME, "last_status": {
                "version": 4, "mode": 5, "session": session,
                "produced": len(raw), "acknowledged": len(raw), "crc32": crc,
                "dropped_bytes": 0, "bus_errors": 0}}))
    Path(str(prefix)+".trial.json").write_text(json.dumps({
        "schema_version": 1, "capture_prefix": name, "capture_kind": "trial",
        "created_utc": TIME, "updated_utc": TIME,
        "details": {"exercise": "squat", "load_kg": 0,
                    "notes": "synthetic fixture; no person"}}))
    return prefix


class TestExport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def pack(self, two=False):
        p = create_fixture(self.root/"source", "one", session=100)
        prefixes = [p]
        if two:
            prefixes.append(create_fixture(self.root/"source", "two", session=101))
        target = self.root/"bundle.zip"
        result = pack_bundle(prefixes, target, export_id=EXPORT_ID, created_utc=TIME)
        return prefixes, target, result

    def test_golden_two_trial_deterministic_and_lossless(self):
        prefixes, path, result = self.pack(two=True)
        self.assertEqual([x["integrity"] for x in result["trials"]], ["PASS", "PASS"])
        self.assertEqual(verify_bundle(path), result)
        again = self.root/"again.zip"
        pack_bundle(prefixes, again, export_id=EXPORT_ID, created_utc=TIME)
        self.assertEqual(path.read_bytes(), again.read_bytes())
        dest = self.root/"imported"
        self.assertEqual(import_bundle(path, dest), result)
        for trial in result["trials"]:
            for artifact in trial["artifacts"]:
                imported = (dest / artifact["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(imported).hexdigest(), artifact["sha256"])
        self.assertEqual(hashlib.sha256(prefixes[0].with_suffix(".fifo.bin").read_bytes()).hexdigest(),
                         GOLDEN_SHA)

    def test_high_bit_calibration_session_survives_roundtrip(self):
        session = 18446744073709551614
        p = create_fixture(self.root/"source", "high_bit", session=session)
        sidecar = p.with_suffix(".calibration.json")
        sidecar.write_text(json.dumps({"kind": "stationary_calibration",
            "capture_session": session, "capture_integrity": "PASS"}))
        original = sidecar.read_bytes()
        target, dest = self.root/"high.zip", self.root/"imported"
        manifest = pack_bundle([p], target)
        self.assertEqual(verify_bundle(target), manifest)
        self.assertEqual(import_bundle(target, dest), manifest)
        item = next(x for x in manifest["trials"][0]["artifacts"] if x["role"] == "calibration")
        self.assertEqual((dest/item["path"]).read_bytes(), original)
        self.assertEqual(json.loads(original)["capture_session"], session)
        self.assertEqual(sidecar.read_bytes(), original)

    def test_corrupt_payload_rejected(self):
        _, path, _ = self.pack()
        with zipfile.ZipFile(path) as z:
            contents = {x.filename: z.read(x) for x in z.infolist()}
        raw_name = next(x for x in contents if x.endswith(".fifo.bin"))
        contents[raw_name] = b"x" + contents[raw_name]
        broken = self.root/"broken.zip"
        with zipfile.ZipFile(broken, "w") as z:
            for name, data in contents.items():
                z.writestr(name, data)
        with self.assertRaises(ValueError):
            verify_bundle(broken)
        with zipfile.ZipFile(broken, "a") as z:
            z.writestr("../escape", "bad")
        with self.assertRaises(ValueError):
            import_bundle(broken, self.root/"import-unsafe")
        self.assertFalse((self.root/"import-unsafe").exists())

    def test_source_crc_mismatch_rejected(self):
        p = create_fixture(self.root/"source", "crc")
        f = p.with_suffix(".fifo.bin")
        f.write_bytes(f.read_bytes()[:-1] + b"\x00")
        with self.assertRaisesRegex(ValueError, "CRC32"):
            pack_bundle([p], self.root/"bad.zip")
        self.assertFalse((self.root/"bad.zip").exists())

    def test_explicit_partial_and_fail(self):
        p = create_fixture(self.root/"source", "partial", terminal=False)
        with self.assertRaisesRegex(ValueError, "allow-incomplete"):
            pack_bundle([p], self.root/"partial.zip")
        partial = pack_bundle([p], self.root/"partial.zip", allow_incomplete=True)
        self.assertEqual(partial["trials"][0]["integrity"], "PARTIAL")
        self.assertEqual(verify_bundle(self.root/"partial.zip"), partial)
        q = create_fixture(self.root/"source", "fail", session=200)
        f = q.with_suffix(".result.json")
        value = json.loads(f.read_text())
        value["integrity"], value["error"] = "FAIL", "BLE lost"
        f.write_text(json.dumps(value))
        failed = pack_bundle([q], self.root/"failed.zip", allow_incomplete=True)
        self.assertEqual(failed["trials"][0]["integrity"], "FAIL")

    def test_future_schema_undeclared_and_no_overwrite(self):
        _, path, _ = self.pack()
        with zipfile.ZipFile(path) as z:
            members = {x.filename: z.read(x) for x in z.infolist()}
        original = members["manifest.json"]
        value = json.loads(original)
        value["schema_version"] = 99
        members["manifest.json"] = json.dumps(value).encode()
        future = self.root/"future.zip"
        with zipfile.ZipFile(future, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "schema"):
            verify_bundle(future)
        members["manifest.json"] = original
        extra = self.root/"extra.zip"
        with zipfile.ZipFile(extra, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
            z.writestr("unmanifested.txt", "extra")
        with self.assertRaisesRegex(ValueError, "unmanifested"):
            verify_bundle(extra)
        with self.assertRaises(FileExistsError):
            pack_bundle([self.root/"source"/"one"], path)
        dest = self.root/"imported"
        import_bundle(path, dest)
        with self.assertRaises(FileExistsError):
            import_bundle(path, dest)

    def test_forged_manifest_cannot_promote_failed_source_to_pass(self):
        p = create_fixture(self.root/"source", "failed")
        f = p.with_suffix(".result.json")
        result = json.loads(f.read_text())
        result["integrity"] = "FAIL"
        result["error"] = "incomplete recovery"
        f.write_text(json.dumps(result))
        bundle = self.root/"failure.zip"
        pack_bundle([p], bundle, allow_incomplete=True)
        with zipfile.ZipFile(bundle) as z:
            files = {x.filename: z.read(x) for x in z.infolist()}
        manifest = json.loads(files["manifest.json"])
        manifest["trials"][0]["integrity"] = "PASS"
        manifest["trials"][0]["receiver_integrity"] = "PASS"
        files["manifest.json"] = json.dumps(manifest).encode()
        forged = self.root/"forged.zip"
        with zipfile.ZipFile(forged, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "receiver integrity"):
            verify_bundle(forged)

    def test_source_sidecars_unmodified(self):
        p = create_fixture(self.root/"source", "normal")
        before = {q.name: hashlib.sha256(q.read_bytes()).hexdigest()
                  for q in (self.root/"source").iterdir()}
        pack_bundle([p], self.root/"out.zip")
        after = {q.name: hashlib.sha256(q.read_bytes()).hexdigest()
                 for q in (self.root/"source").iterdir()}
        self.assertEqual(before, after)

    def test_large_fifo_streams_losslessly_beyond_legacy_cap(self):
        prefix = create_fixture(self.root/"source", "large")
        raw = prefix.with_suffix(".fifo.bin")
        frame = struct.pack("<B6h", 0x8c, 1, 2, 3, 100, 200, 300)
        frames = MAX_FILE // len(frame) + 1
        size, crc, sha = frames * len(frame), 0, hashlib.sha256()
        with raw.open("wb") as out:
            while frames:
                count = min(frames, 65536)
                block = frame * count
                out.write(block)
                crc = zlib.crc32(block, crc)
                sha.update(block)
                frames -= count
        # Shared with the Android JVM large-member test.
        expected = "2f8b64b6f99d1acf427bc1630f42fe17d2685962abb2d44836698d609fe2ee73"
        self.assertEqual(size, 67108873)
        self.assertEqual(crc, 2080624034)
        self.assertEqual(sha.hexdigest(), expected)
        for suffix in (".state.json", ".result.json"):
            path = prefix.with_suffix(suffix)
            value = json.loads(path.read_text())
            if suffix == ".state.json":
                value.update(acked_offset=size, crc32=crc)
            else:
                value["last_status"].update(produced=size, acknowledged=size, crc32=crc)
            path.write_text(json.dumps(value))
        target, destination = self.root/"large.zip", self.root/"imported"
        # Regression guard: the ZIP reader must never materialize raw FIFO.
        original_read = zipfile.ZipFile.read
        def guarded_read(archive, name, *args, **kwargs):
            if isinstance(name, str) and name.endswith(".fifo.bin"):
                raise AssertionError("Raw FIFO must be streamed")
            return original_read(archive, name, *args, **kwargs)
        with patch.object(zipfile.ZipFile, "read", guarded_read):
            manifest = pack_bundle([prefix], target)
            self.assertEqual(verify_bundle(target), manifest)
            self.assertEqual(import_bundle(target, destination), manifest)
        artifact = next(a for a in manifest["trials"][0]["artifacts"] if a["role"] == "raw_fifo")
        self.assertEqual(artifact["bytes"], size)
        self.assertEqual(artifact["sha256"], expected)
        for path in (raw, destination/artifact["path"]):
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            self.assertEqual(digest.hexdigest(), expected)

    def test_large_raw_and_sidecar_caps_and_aggregate_budget(self):
        prefix = create_fixture(self.root/"source", "too_large")
        raw = prefix.with_suffix(".fifo.bin")
        with raw.open("r+b") as out:
            out.truncate(MAX_TOTAL + 1)
        with patch("export_bundle_v1._measure", side_effect=AssertionError("must reject before read")):
            with self.assertRaisesRegex(ValueError, "size cap"):
                pack_bundle([prefix], self.root/"too_large.zip")
        self.assertFalse((self.root/"too_large.zip").exists())
        # Sparse metadata is still subject to the original sidecar bound.
        prefix = create_fixture(self.root/"source", "sidecar")
        with prefix.with_suffix(".anchors.jsonl").open("r+b") as out:
            out.truncate(MAX_FILE + 1)
        with self.assertRaisesRegex(ValueError, "size cap"):
            pack_bundle([prefix], self.root/"sidecar.zip")
        self.assertFalse((self.root/"sidecar.zip").exists())

        prefix = create_fixture(self.root/"source", "aggregate")
        bundle = self.root/"aggregate.zip"
        manifest = pack_bundle([prefix], bundle)
        size = sum(a["bytes"] for a in manifest["trials"][0]["artifacts"])
        with patch("export_bundle_v1.MAX_TOTAL", size - 1):
            with self.assertRaisesRegex(ValueError, "total size limit"):
                pack_bundle([prefix], self.root/"aggregate-over.zip")
            with self.assertRaisesRegex(ValueError, "decompressed size exceeds cap"):
                verify_bundle(bundle)


if __name__ == "__main__":
    unittest.main()