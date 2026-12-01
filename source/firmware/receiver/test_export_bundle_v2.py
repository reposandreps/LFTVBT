"""Cross-version LFTVBT ZIP: v1 unchanged, v2 adds the original RepOne evidence."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import uuid
import zipfile

from export_bundle_v1 import (
    FORMAT, FRAME, REFERENCE_SUFFIX_V2, SCHEMA, PAIRED_SCHEMA,
    pack_bundle, verify_bundle, import_bundle
)
from test_export_bundle_v1 import create_fixture


class TestPairedBundleV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _paired(self):
        prefix = create_fixture(self.root / "sources", "trial_pair", session=100)
        old = self.root / "m5-v1.zip"
        pack_bundle([prefix], old,
                    export_id="3b7c2dde-6517-4f86-bef0-1d370e7f842b",
                    created_utc="2026-11-18T19:00:00+00:00")
        with zipfile.ZipFile(old) as z:
            entries = {i.filename: z.read(i) for i in z.infolist()}
        manifest = json.loads(entries["manifest.json"])
        trial = manifest["trials"][0]
        trial_id = trial["trial_id"]
        raw = (
            '{"event":"session_start","device_identifier":"AA:BB"}\n'
            '{"event":"notification","length":22,'
            '"hex":"000102030405060708090a0b0c0d0e0f101112131415"}\n'
            '{"event":"session_end","count":1,"error":null}\n'
        ).encode()
        report = json.dumps({
            "capture_type": "repone_summary_reference",
            "integrity": "SUMMARY_CAPTURED_UNVERIFIED",
            "raw_file": "trial_pair.repone.jsonl",
            "device_identifier": "AA:BB",
            "notification_count": 1, "summary_count": 1, "expected_repetitions": 2,
            "malformed_packets": 0, "duplicate_rep_ids": 0,
            "summaries": [{"device_rep_id": 1, "mean_velocity_m_s": 1.23}]
        }).encode()
        link = json.dumps({
            "schema_version": 1, "trial_prefix": "trial_pair",
            "reference_type": "repone", "device_identifier": "AA:BB",
            "raw_file": "trial_pair.repone.jsonl",
            "report_file": "trial_pair.repone.report.json",
            "reference_integrity": "SUMMARY_CAPTURED_UNVERIFIED"
        }).encode()
        for role, data in [
            ("repone_raw", raw), ("repone_report", report), ("reference_link", link)
        ]:
            name = "trials/" + trial_id + "/" + role + REFERENCE_SUFFIX_V2[role]
            entries[name] = data
            trial["artifacts"].append({
                "role": role, "path": name, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()
            })
        trial["reference"] = {
            "type": "repone", "integrity_original": "SUMMARY_CAPTURED_UNVERIFIED",
            "summary_count": 1, "expected_repetitions": 2,
            "expected_count_mismatch": True,
            "timing": "host arrivals, not precisely synchronized"
        }
        manifest["schema_version"] = PAIRED_SCHEMA
        entries["manifest.json"] = json.dumps(manifest).encode() + b"\n"
        path = self.root / "paired-v2.zip"
        self._write(path, entries)
        return path, manifest, entries

    @staticmethod
    def _write(path, entries):
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in entries.items():
                z.writestr(name, data)

    def test_paired_bundle_verifies_and_imports_losslessly(self):
        path, manifest, original = self._paired()
        self.assertEqual(verify_bundle(path), manifest)
        out = self.root / "recipient"
        self.assertEqual(import_bundle(path, out), manifest)
        for name, data in original.items():
            self.assertEqual((out / name).read_bytes(), data)
        self.assertEqual(manifest["format"], FORMAT)
        self.assertEqual(manifest["schema_version"], 2)
        self.assertEqual(manifest["frame"], FRAME)

    def test_mixed_batch_accepts_unpaired_trial_without_fabricating_reference(self):
        _, manifest, entries = self._paired()
        single = create_fixture(self.root / "sources", "trial_single", session=101)
        archive = self.root / "single-v1.zip"
        pack_bundle([single], archive)
        with zipfile.ZipFile(archive) as z:
            extra = json.loads(z.read("manifest.json"))
            for item in z.infolist():
                if item.filename != "manifest.json":
                    entries[item.filename] = z.read(item)
        manifest["trials"].extend(extra["trials"])
        entries["manifest.json"] = json.dumps(manifest).encode()
        mixed = self.root / "mixed-v2.zip"
        self._write(mixed, entries)
        self.assertEqual(verify_bundle(mixed), manifest)
        imported = self.root / "mixed-import"
        self.assertEqual(import_bundle(mixed, imported), manifest)
        for name, data in entries.items():
            self.assertEqual((imported / name).read_bytes(), data)
        self.assertNotIn("reference", manifest["trials"][1])

    def test_reject_false_count_warning_and_missing_raw_reference(self):
        path, manifest, files = self._paired()
        wrong = json.loads(json.dumps(manifest))
        wrong["trials"][0]["reference"]["expected_count_mismatch"] = False
        altered = dict(files)
        altered["manifest.json"] = json.dumps(wrong).encode()
        bad = self.root / "bad-count.zip"
        self._write(bad, altered)
        with self.assertRaisesRegex(ValueError, "reference manifest"):
            verify_bundle(bad)
        missing = {k: v for k, v in files.items() if "repone_raw" not in k}
        omitted = self.root / "missing-reference.zip"
        self._write(omitted, missing)
        with self.assertRaises(ValueError):
            verify_bundle(omitted)

    def test_v1_does_not_accept_undeclared_reference_roles(self):
        path, _, files = self._paired()
        manifest = json.loads(files["manifest.json"])
        manifest["schema_version"] = SCHEMA
        files["manifest.json"] = json.dumps(manifest).encode()
        forged = self.root / "v1-forged.zip"
        self._write(forged, files)
        with self.assertRaisesRegex(ValueError, "unknown/repeated artifact role"):
            verify_bundle(forged)


if __name__ == "__main__":
    unittest.main()