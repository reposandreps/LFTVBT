"""Offline, lossless LFTVBT v4 ZIP interchange (stdlib only; no GUI/BLE)."""
from __future__ import annotations
import argparse
import datetime as dt
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
import zlib

FORMAT = "lftvbt-capture-bundle"
SCHEMA = 1
PAIRED_SCHEMA = 2
MAX_FILE = 64 * 1024 * 1024  # non-FIFO sidecars
MAX_TOTAL = 1024 * 1024 * 1024
MAX_RAW = MAX_TOTAL
MAX_MANIFEST = 4 * 1024 * 1024
SUFFIX = {
    "raw_fifo": ".fifo.bin", "anchors": ".anchors.jsonl",
    "receiver_result": ".result.json", "checkpoint": ".state.json",
    "annotations": ".trial.json", "calibration": ".calibration.json",
}
REFERENCE_SUFFIX_V2 = {
    "repone_raw": ".repone.jsonl",
    "repone_report": ".repone.report.json",
    "reference_link": ".reference-link.json",
}
REQUIRED = {"raw_fifo", "anchors", "receiver_result"}
FRAME = {"protocol_version": 4, "imu": "BMI270", "fifo_frame_struct": "<B6h",
         "data_header_hex": "8c",
         "field_order": ["header", "gyro_x", "gyro_y", "gyro_z",
                         "accel_x", "accel_y", "accel_z"],
         "raw_units": "sensor_counts",
         "timing": "separate_original_anchors_jsonl"}


def _json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _decode(data):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate JSON key")
            out[k] = v
        return out
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))


def _utc(value):
    if value is None:
        value = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    date = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.utcoffset() != dt.timedelta(0):
        raise ValueError("time must explicitly be UTC")
    return date.isoformat(timespec="seconds")


def _source_path(prefix, role):
    # The existing annotation writer appends; receiver sidecars use with_suffix.
    return Path(str(prefix) + SUFFIX[role]) if role == "annotations" else prefix.with_suffix(SUFFIX[role])


@dataclass(frozen=True)
class _StreamStats:
    size: int
    sha256: str
    crc32: int


def _file_identity(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("not a regular capture file")
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _measure(source, limit, destination=None):
    """Hash and optionally copy bounded chunks, never buffer a raw recording."""
    sha, crc, size = hashlib.sha256(), 0, 0
    while True:
        block = source.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > limit:
            raise ValueError("capture file exceeds size cap")
        sha.update(block)
        crc = zlib.crc32(block, crc)
        if destination is not None:
            destination.write(block)
    return _StreamStats(size, sha.hexdigest(), crc)


def _stream_stable(path, limit, destination=None):
    before = _file_identity(path)
    if before[2] > limit:
        raise ValueError("capture file exceeds size cap")
    with path.open("rb") as source:
        stats = _measure(source, limit, destination)
    if stats.size != before[2] or _file_identity(path) != before:
        raise ValueError("capture changed during export")
    return stats


def _read_stable(path):
    before = _file_identity(path)
    if before[2] > MAX_FILE:
        raise ValueError("capture file exceeds size cap")
    with path.open("rb") as source:
        data = source.read(MAX_FILE + 1)
    if len(data) != before[2] or _file_identity(path) != before:
        raise ValueError("capture changed during export")
    return data


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _check_source(artifacts, integrity, source_integrity):
    if integrity != "PASS":
        return
    if source_integrity != "PASS" or not REQUIRED.issubset(artifacts):
        raise ValueError("PASS trial missing receiver terminal evidence")
    result = _decode(artifacts["receiver_result"])
    if not isinstance(result, dict) or result.get("integrity") != "PASS":
        raise ValueError("receiver result cannot be relabelled PASS")
    state = result.get("last_status")
    if not isinstance(state, dict) or result.get("error") is not None:
        raise ValueError("invalid final receiver result")
    raw = artifacts["raw_fifo"]
    size, crc = raw.size, raw.crc32
    if (result.get("session") != state.get("session") or
        state.get("version") != 4 or state.get("mode") != 5 or
        state.get("produced") != size or state.get("acknowledged") != size or
        state.get("crc32") != crc or state.get("dropped_bytes") != 0 or
        state.get("bus_errors") != 0):
        raise ValueError("source CRC32 / ACK / v4 final status mismatch")
    if "checkpoint" in artifacts:
        cp = _decode(artifacts["checkpoint"])
        if (cp.get("version") != 4 or cp.get("session") != result["session"] or
            cp.get("acked_offset") != size or cp.get("crc32") != crc):
            raise ValueError("source checkpoint / CRC32 mismatch")
    anchors = artifacts["anchors"].splitlines()
    if size and not anchors:
        raise ValueError("PASS trial missing timing anchors")
    previous = -1
    for line in anchors:
        anchor = _decode(line)
        offset = anchor.get("start")
        if (type(offset) is not int or offset <= previous or
            not 0 <= offset < size):
            raise ValueError("invalid source timing anchor offset")
        previous = offset


def _info(name):
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100600 << 16
    return info


def pack_bundle(prefixes, destination, *, export_id=None, created_utc=None,
                participant_code=None, allow_incomplete=False):
    """Only explicitly selected completed capture prefixes; never live stream."""
    prefixes, destination = [Path(p) for p in prefixes], Path(destination)
    if not 1 <= len(prefixes) <= 1000:
        raise ValueError("select 1..1000 capture prefixes")
    if destination.exists():
        raise FileExistsError(destination)
    if participant_code is not None and (not isinstance(participant_code, str) or
            not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", participant_code)):
        raise ValueError("participant code must be anonymous simple text")
    manifest = {"format": FORMAT, "schema_version": SCHEMA,
                "export_id": str(uuid.UUID(export_id)) if export_id else str(uuid.uuid4()),
                "created_utc": _utc(created_utc), "producer": "LFTVBT",
                "frame": FRAME, "trials": []}
    if participant_code is not None:
        manifest["participant_code"] = participant_code
    members, seen, total = {}, set(), 0
    for prefix in prefixes:
        if prefix in seen:
            raise ValueError("duplicate selection")
        seen.add(prefix)
        original = {}
        for role in SUFFIX:
            path = _source_path(prefix, role)
            if path.exists() or path.is_symlink():
                if role == "raw_fifo":
                    data = _stream_stable(path, min(MAX_RAW, MAX_TOTAL - total))
                    size = data.size
                else:
                    data = _read_stable(path)
                    size = len(data)
                original[role] = data
                total += size
                if total > MAX_TOTAL:
                    raise ValueError("bundle exceeds total size limit")
        if not original:
            raise ValueError("no source files for selection")
        result = _decode(original["receiver_result"]) if "receiver_result" in original else None
        if result is not None and not isinstance(result, dict):
            raise ValueError("invalid terminal result JSON")
        source = result.get("integrity") if result else None
        integrity = ("PASS" if source == "PASS" and REQUIRED.issubset(original)
                     else "FAIL" if source == "FAIL" else "PARTIAL")
        if integrity != "PASS" and not allow_incomplete:
            raise ValueError("failed/partial capture requires --allow-incomplete")
        _check_source(original, integrity, source)
        session = result.get("session") if result else None
        raw_hash = original["raw_fifo"].sha256 if "raw_fifo" in original else _sha(b"")
        token = (f"v4:{session}:{raw_hash}" if session is not None
                 else f"partial:{prefix.name}:{raw_hash}")
        trial_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "lftvbt:" + token))
        if any(t["trial_id"] == trial_id for t in manifest["trials"]):
            raise ValueError("repeated trial identity")
        kind = "calibration" if "calibration" in original else "unknown"
        if "annotations" in original:
            anno = _decode(original["annotations"])
            if not isinstance(anno, dict):
                raise ValueError("invalid annotation")
            kind = anno.get("capture_kind", kind)
        if not isinstance(kind, str) or len(kind) > 80:
            raise ValueError("invalid capture kind")
        items = []
        for role, suffix in SUFFIX.items():
            if role not in original:
                continue
            name, data = f"trials/{trial_id}/{role}{suffix}", original[role]
            size, digest = ((data.size, data.sha256) if role == "raw_fifo"
                            else (len(data), _sha(data)))
            members[name] = (_source_path(prefix, role), size, digest)
            items.append({"role": role, "path": name,
                          "bytes": size, "sha256": digest})
        manifest["trials"].append({"trial_id": trial_id, "capture_kind": kind,
                                   "integrity": integrity,
                                   "receiver_integrity": source, "artifacts": items})
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".lftvbt-export-", suffix=".zip",
                                      dir=destination.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6) as archive:
            archive.writestr(_info("manifest.json"), _json(manifest), compresslevel=6)
            for name in sorted(members):
                source, size, digest = members[name]
                info = _info(name)
                info.file_size = size
                with archive.open(info, "w") as target:
                    stats = _stream_stable(source, size, target)
                if stats.size != size or stats.sha256 != digest:
                    raise ValueError("capture changed between verification and export")
        verify_bundle(temporary)
        if destination.exists():
            raise FileExistsError(destination)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return manifest


def _safe_name(name):
    return (bool(name) and not name.startswith("/") and "\\" not in name and
            "\x00" not in name and all(x not in ("", ".", "..") for x in name.split("/"))
            and str(PurePosixPath(name)) == name)


def _check_reference_v2(artifacts, manifest_reference):
    """Verify paired extension without modifying the original M5 source verdict."""
    if set(REFERENCE_SUFFIX_V2) - artifacts.keys():
        raise ValueError("paired bundle missing reference source files")
    if not isinstance(manifest_reference, dict) or manifest_reference.get("type") != "repone":
        raise ValueError("invalid paired reference metadata")
    report = _decode(artifacts["repone_report"])
    link = _decode(artifacts["reference_link"])
    if not isinstance(report, dict) or not isinstance(link, dict):
        raise ValueError("reference report/association must be JSON objects")
    if link.get("reference_type") != "repone" or not isinstance(link.get("trial_prefix"), str):
        raise ValueError("invalid reference association")
    prefix = link["trial_prefix"]
    if (report.get("raw_file") != prefix + ".repone.jsonl" or
        link.get("raw_file") != prefix + ".repone.jsonl" or
        link.get("report_file") != prefix + ".repone.report.json" or
        report.get("device_identifier") != link.get("device_identifier")):
        raise ValueError("reference association disagrees with original report")
    if "annotations" in artifacts:
        annotation = _decode(artifacts["annotations"])
        if annotation.get("capture_prefix") != prefix:
            raise ValueError("reference trial prefix differs from original annotations")
    lines = [_decode(x) for x in artifacts["repone_raw"].splitlines() if x.strip()]
    if not lines or lines[0].get("event") != "session_start" or lines[-1].get("event") != "session_end":
        raise ValueError("reference raw notification session boundaries are missing")
    notifications = [x for x in lines if x.get("event") == "notification"]
    if any(x.get("event") not in ("notification", "session_start", "session_end") for x in lines):
        raise ValueError("unknown reference raw event")
    for row in notifications:
        length, payload = row.get("length"), row.get("hex")
        if (type(length) is not int or length < 0 or length > 1024 or
            not isinstance(payload, str) or len(payload) != length * 2 or
            not re.fullmatch(r"[0-9a-f]*", payload)):
            raise ValueError("malformed original reference notification bytes")
    summary_count = report.get("summary_count")
    expected_reps = report.get("expected_repetitions")
    if (type(summary_count) is not int or summary_count < 0 or
        not isinstance(report.get("summaries"), list) or
        len(report["summaries"]) != summary_count or
        report.get("notification_count") != len(notifications) or
        type(report.get("malformed_packets")) is not int or
        type(report.get("duplicate_rep_ids")) is not int):
        raise ValueError("reference report counts disagree with raw source")
    if expected_reps is not None and (type(expected_reps) is not int or expected_reps < 0):
        raise ValueError("invalid expected reference rep count")
    warning = expected_reps is not None and expected_reps > 0 and summary_count != expected_reps
    if (manifest_reference.get("integrity_original") != report.get("integrity") or
        manifest_reference.get("summary_count") != summary_count or
        manifest_reference.get("expected_repetitions") != (expected_reps if expected_reps and expected_reps > 0 else None) or
        manifest_reference.get("expected_count_mismatch") is not warning or
        not isinstance(manifest_reference.get("timing"), str)):
        raise ValueError("paired reference manifest differs from original evidence")


def verify_bundle(path):
    """Recheck bundle hashes plus independent source CRC/ACK for every PASS."""
    with zipfile.ZipFile(path, "r") as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if not 2 <= len(infos) <= 6001 or len(set(names)) != len(names) or "manifest.json" not in names:
            raise ValueError("invalid ZIP member inventory")
        total = 0
        for info in infos:
            if (not _safe_name(info.filename) or info.is_dir() or
                stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1 or
                info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or
                info.file_size > (MAX_RAW if info.filename.endswith("/raw_fifo.fifo.bin")
                                  else MAX_FILE)):
                raise ValueError("unsafe ZIP path, file or compression")
            if info.filename != "manifest.json":
                total += info.file_size
                if total > MAX_TOTAL:
                    raise ValueError("ZIP decompressed size exceeds cap")
        if archive.getinfo("manifest.json").file_size > MAX_MANIFEST:
            raise ValueError("oversized manifest")
        manifest = _decode(archive.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT or
            manifest.get("schema_version") not in (SCHEMA, PAIRED_SCHEMA) or manifest.get("frame") != FRAME or
            not isinstance(manifest.get("trials"), list) or
            not 1 <= len(manifest["trials"]) <= 1000):
            raise ValueError("unsupported/invalid schema version")
        try:
            uuid.UUID(manifest["export_id"])
            _utc(manifest["created_utc"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("invalid bundle ID or time") from exc
        code = manifest.get("participant_code")
        if code is not None and (not isinstance(code, str) or
                                not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", code)):
            raise ValueError("invalid participant code")
        expected, seen = {"manifest.json"}, set()
        schema = manifest["schema_version"]
        suffixes = SUFFIX if schema == SCHEMA else {**SUFFIX, **REFERENCE_SUFFIX_V2}
        for trial in manifest["trials"]:
            if not isinstance(trial, dict):
                raise ValueError("invalid trial entry")
            tid = trial.get("trial_id")
            try:
                canonical = str(uuid.UUID(tid))
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid trial ID") from exc
            if tid != canonical or tid in seen:
                raise ValueError("duplicate/noncanonical trial ID")
            seen.add(tid)
            integrity = trial.get("integrity")
            if integrity not in ("PASS", "FAIL", "PARTIAL"):
                raise ValueError("invalid integrity label")
            if not isinstance(trial.get("capture_kind"), str):
                raise ValueError("invalid capture kind")
            entries = trial.get("artifacts")
            if not isinstance(entries, list) or not entries:
                raise ValueError("missing artifact entries")
            original = {}
            for item in entries:
                if not isinstance(item, dict):
                    raise ValueError("invalid artifact entry")
                role = item.get("role")
                if role not in suffixes or role in original:
                    raise ValueError("unknown/repeated artifact role")
                name = f"trials/{tid}/{role}{suffixes[role]}"
                if item.get("path") != name or name in expected or name not in names:
                    raise ValueError("unexpected/missing artifact path")
                if (type(item.get("bytes")) is not int or
                    item["bytes"] != archive.getinfo(name).file_size or
                    not isinstance(item.get("sha256"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])):
                    raise ValueError("invalid artifact bytes or SHA")
                if role == "raw_fifo":
                    with archive.open(name) as source:
                        data = _measure(source, item["bytes"])
                    digest = data.sha256
                    if data.size != item["bytes"]:
                        raise ValueError("raw FIFO size mismatch")
                else:
                    data = archive.read(name)
                    digest = _sha(data)
                original[role] = data
                if digest != item["sha256"]:
                    raise ValueError("SHA-256 mismatch")
                expected.add(name)
            if schema == PAIRED_SCHEMA and (set(REFERENCE_SUFFIX_V2) & original.keys() or "reference" in trial):
                _check_reference_v2(original, trial.get("reference"))
            elif "reference" in trial:
                raise ValueError("v1 bundle cannot carry a paired reference")
            actual_source = (_decode(original["receiver_result"]).get("integrity")
                             if "receiver_result" in original else None)
            if actual_source != trial.get("receiver_integrity"):
                raise ValueError("manifest receiver integrity disagrees with original result")
            if integrity == "PASS":
                _check_source(original, integrity, actual_source)
            elif integrity == "FAIL":
                if actual_source != "FAIL":
                    raise ValueError("FAIL label without failed source")
            elif actual_source == "FAIL" or (actual_source == "PASS" and REQUIRED.issubset(original)):
                raise ValueError("mislabelled source capture")
        if set(names) != expected:
            raise ValueError("unmanifested ZIP content")
        return manifest


def import_bundle(archive_path, destination):
    """Verify before atomic extraction into a new directory; never overwrite."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    manifest = verify_bundle(archive_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".lftvbt-import-", dir=destination.parent))
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for entry in archive.infolist():
                target = stage.joinpath(*PurePosixPath(entry.filename).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, target.open("xb") as dest:
                    shutil.copyfileobj(src, dest, length=1024 * 1024)
        if destination.exists():
            raise FileExistsError(destination)
        os.replace(stage, destination)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    pack = commands.add_parser("pack")
    pack.add_argument("destination", type=Path)
    pack.add_argument("prefixes", nargs="+", type=Path)
    pack.add_argument("--allow-incomplete", action="store_true")
    pack.add_argument("--participant-code")
    check = commands.add_parser("verify")
    check.add_argument("archive", type=Path)
    load = commands.add_parser("import")
    load.add_argument("archive", type=Path)
    load.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.cmd == "pack":
        value = pack_bundle(args.prefixes, args.destination,
                            allow_incomplete=args.allow_incomplete,
                            participant_code=args.participant_code)
    elif args.cmd == "verify":
        value = verify_bundle(args.archive)
    else:
        value = import_bundle(args.archive, args.destination)
    print(json.dumps({"export_id": value["export_id"],
                      "trials": len(value["trials"]),
                      "integrity": [t["integrity"] for t in value["trials"]]}))


if __name__ == "__main__":
    main()