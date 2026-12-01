import Foundation
import CryptoKit
import ZIPFoundation

struct SavedCapture: Identifiable, Hashable {
    let prefix: String
    let integrity: String
    let bytes: UInt64
    let finishedDate: Date?
    let approximateSeconds: UInt64?
    let hasVideo: Bool
    var id: String { prefix }

    static func list(in directory: URL) -> [SavedCapture] {
        let files = (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)) ?? []
        let prefixes = Set(files.filter { $0.lastPathComponent.hasSuffix(".fifo.bin") }
            .map { String($0.lastPathComponent.dropLast(".fifo.bin".count)) })
        return prefixes.sorted(by: >).map { prefix in
            let resultURL = V4CaptureStore.url(directory, prefix, ".result.json")
            let data = try? Data(contentsOf:resultURL)
            let result = data.flatMap { try? JSONDecoder().decode(V4CaptureStore.Result.self,from:$0) }
            let details = data.flatMap { (try? JSONSerialization.jsonObject(with:$0)) as? [String:Any] }
            let finished = (details?["finished_utc"] as? String).flatMap { ISO8601DateFormatter().date(from:$0) }
            let duration:UInt64?
            if result?.integrity == "PASS",let status = result?.last_status,status.odr_hz>0 {
                duration = status.produced/13/UInt64(status.odr_hz)
            } else { duration = nil }
            let raw = V4CaptureStore.url(directory,prefix,".fifo.bin")
            let size = (try? raw.resourceValues(forKeys:[.fileSizeKey]).fileSize) ?? 0
            return SavedCapture(prefix:prefix,integrity:result?.integrity ?? "PARTIAL",bytes:UInt64(max(0,size)),
                finishedDate:finished,approximateSeconds:duration,
                hasVideo:FileManager.default.fileExists(atPath:V4CaptureStore.url(directory,prefix,".mp4").path))
        }
    }
}

// Shared manifest and original source suffixes are owned by docs/export-bundle-v1.md.
// ZIPFoundation handles bounded DEFLATE writes; CryptoKit supplies hashes.
enum V4Bundle {
    private static let maxTotal: UInt64 = 1024 * 1024 * 1024
    private static let maxSidecar: UInt64 = 64 * 1024 * 1024
    private static let suffixes = [("raw_fifo", ".fifo.bin"), ("anchors", ".anchors.jsonl"),
                                   ("receiver_result", ".result.json"), ("checkpoint", ".state.json"),
                                   ("annotations", ".trial.json"), ("calibration", ".calibration.json"),
                                   ("repone_raw", ".repone.jsonl"), ("repone_report", ".repone.report.json"),
                                   ("reference_link", ".reference-link.json")]
    private struct Stats: Equatable {
        let bytes: UInt64
        let sha256: String
        let crc: UInt32
    }
    private struct Member {
        let name: String
        let url: URL
        let stats: Stats
    }

    private static func measure(_ url: URL, limit: UInt64) throws -> Stats {
        let before = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey, .contentModificationDateKey])
        try requireV4(before.isRegularFile == true && before.isSymbolicLink != true, "Not a regular source file")
        let input = try FileHandle(forReadingFrom: url)
        defer { try? input.close() }
        var hash = SHA256(), crc = SourceCRC32(), count: UInt64 = 0
        while let block = try input.read(upToCount: 1024 * 1024), !block.isEmpty {
            count += UInt64(block.count)
            try requireV4(count <= limit, "Capture exceeds export size limit")
            hash.update(data: block); crc.update(block)
        }
        let after = try url.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        try requireV4(before.fileSize == after.fileSize && before.contentModificationDate == after.contentModificationDate &&
                      count == UInt64(before.fileSize ?? 0), "Source changed during verification")
        return Stats(bytes: count, sha256: hash.finalize().map { String(format: "%02x", $0) }.joined(), crc: crc.value)
    }

    private static func trialID(session: UInt64, rawHash: String) -> String {
        var namespace = UUID(uuidString: "6ba7b811-9dad-11d1-80b4-00c04fd430c8")!.uuid
        var bytes = withUnsafeBytes(of: &namespace) { Data($0) }
        bytes.append(Data(("lftvbt:v4:" + String(session) + ":" + rawHash).utf8))
        var a = Array(Insecure.SHA1.hash(data: bytes).prefix(16))
        a[6] = (a[6] & 0x0f) | 0x50; a[8] = (a[8] & 0x3f) | 0x80
        return UUID(uuid: (a[0],a[1],a[2],a[3],a[4],a[5],a[6],a[7],a[8],a[9],a[10],a[11],a[12],a[13],a[14],a[15])).uuidString.lowercased()
    }

    static func export(directory: URL, prefixes: [String], to destination: URL) throws {
        try requireV4((1...1000).contains(prefixes.count) && Set(prefixes).count == prefixes.count, "Select 1–1000 distinct captures")
        let fm = FileManager.default
        try requireV4(!fm.fileExists(atPath: destination.path), "Export already exists")
        try fm.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
        var members: [Member] = [], trials: [[String: Any]] = [], total: UInt64 = 0
        var ids = Set<String>()
        var paired = false
        for prefix in prefixes {
            try requireV4(prefix.range(of: "^[A-Za-z0-9_-]{1,100}$", options: .regularExpression) != nil, "Invalid capture prefix")
            var stats: [String: Stats] = [:]
            for (role, suffix) in suffixes {
                let url = V4CaptureStore.url(directory, prefix, suffix)
                if !fm.fileExists(atPath: url.path) { continue }
                let entry = try measure(url, limit: min(maxTotal - total, role == "raw_fifo" ? maxTotal : maxSidecar))
                total += entry.bytes
                stats[role] = entry
            }
            guard let raw = stats["raw_fifo"], stats["anchors"] != nil,
                  stats["receiver_result"] != nil else { throw V4Error.invalid("Missing original source artifacts") }
            let result = try JSONDecoder().decode(V4CaptureStore.Result.self,
                from: Data(contentsOf: V4CaptureStore.url(directory, prefix, ".result.json")))
            guard let status = result.last_status else { throw V4Error.invalid("Missing terminal STATUS") }
            try status.checkSource(session: result.session)
            try requireV4(result.integrity == "PASS" && result.error == nil && status.version == 4 &&
                          status.mode == 5 && status.produced == raw.bytes && status.acknowledged == raw.bytes &&
                          status.crc32 == raw.crc, "Only original CRC/ACK verified recordings can be exported")
            if stats["checkpoint"] != nil {
                let cp = try JSONDecoder().decode(V4CaptureStore.Checkpoint.self,
                    from: Data(contentsOf: V4CaptureStore.url(directory, prefix, ".state.json")))
                try requireV4(cp.version == 4 && cp.session == result.session &&
                              cp.acked_offset == raw.bytes && cp.crc32 == raw.crc, "Checkpoint CRC/offset mismatch")
            }
            let anchors = try Data(contentsOf: V4CaptureStore.url(directory, prefix, ".anchors.jsonl")).split(separator: 10)
            try requireV4(raw.bytes == 0 || !anchors.isEmpty, "Missing source anchors")
            var previous: UInt64?
            for line in anchors {
                let a = try JSONDecoder().decode(V4Wire.Anchor.self, from: Data(line))
                try requireV4(a.start < raw.bytes && (previous == nil || a.start > previous!), "Invalid anchor ordering")
                previous = a.start
            }
            let tid = trialID(session: result.session, rawHash: raw.sha256)
            try requireV4(ids.insert(tid).inserted, "Duplicate source trial identity")
            var artifacts: [[String: Any]] = []
            for (role, suffix) in suffixes {
                guard let stat = stats[role] else { continue }
                let name = "trials/" + tid + "/" + role + suffix
                artifacts.append(["role": role, "path": name, "bytes": stat.bytes, "sha256": stat.sha256])
                members.append(Member(name: name, url: V4CaptureStore.url(directory, prefix, suffix), stats: stat))
            }
            var kind = stats["calibration"] == nil ? "unknown" : "calibration"
            if stats["annotations"] != nil {
                let value = try JSONSerialization.jsonObject(with: Data(contentsOf: V4CaptureStore.url(directory, prefix, ".trial.json")))
                guard let annotation = value as? [String: Any] else { throw V4Error.invalid("Invalid annotation JSON") }
                if let annotatedKind = annotation["capture_kind"] {
                    guard let string = annotatedKind as? String, string.count <= 80 else { throw V4Error.invalid("Invalid capture kind") }
                    kind = string
                }
            }
            var trial: [String: Any] = ["trial_id": tid, "capture_kind": kind, "integrity": "PASS",
                           "receiver_integrity": "PASS", "artifacts": artifacts]
            let referenceRoles = ["repone_raw", "repone_report", "reference_link"]
            let present = referenceRoles.filter { stats[$0] != nil }.count
            let annotatedRepOne = try TrialAnnotation.read(directory, prefix)?.details.reference_device == "RepOne"
            try requireV4(present == 0 || present == 3, "Incomplete reference evidence")
            try requireV4(!annotatedRepOne || present == 3, "Selected RepOne sidecars missing")
            if present == 3 {
                trial["reference"] = try referenceMetadata(directory, prefix)
                paired = true
            }
            trials.append(trial)
            try requireV4(members.count <= 6000, "Too many members; split the selection")
        }
        let frame: [String: Any] = ["protocol_version": 4, "imu": "BMI270", "fifo_frame_struct": "<B6h",
            "data_header_hex": "8c", "field_order": ["header", "gyro_x", "gyro_y", "gyro_z", "accel_x", "accel_y", "accel_z"],
            "raw_units": "sensor_counts", "timing": "separate_original_anchors_jsonl"]
        let manifest: [String: Any] = ["format": "lftvbt-capture-bundle", "schema_version": paired ? 2 : 1,
            "export_id": UUID().uuidString.lowercased(), "created_utc": ISO8601DateFormatter().string(from: Date()),
            "producer": "LFTVBT", "frame": frame, "trials": trials]
        var data = try JSONSerialization.data(withJSONObject: manifest, options: [.sortedKeys])
        data.append(10)
        try requireV4(data.count <= 4 * 1024 * 1024, "Manifest exceeds size limit")
        let temporary = destination.deletingLastPathComponent().appendingPathComponent("." + UUID().uuidString + ".zip")
        defer { try? fm.removeItem(at: temporary) }
        try writeArchive(temporary, manifest: data, members: members)
        try requireV4(!fm.fileExists(atPath: destination.path), "Export destination exists")
        try fm.moveItem(at: temporary, to: destination)
    }

    private static func referenceMetadata(_ directory: URL, _ prefix: String) throws -> [String: Any] {
        func read(_ suffix: String) throws -> [String: Any] {
            guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: V4CaptureStore.url(directory, prefix, suffix))) as? [String: Any] else {
                throw V4Error.invalid("Invalid reference JSON")
            }
            return value
        }
        let report = try read(".repone.report.json"), link = try read(".reference-link.json")
        try requireV4(link["trial_prefix"] as? String == prefix && link["reference_type"] as? String == "repone" &&
            link["raw_file"] as? String == prefix + ".repone.jsonl" && report["raw_file"] as? String == prefix + ".repone.jsonl" &&
            link["report_file"] as? String == prefix + ".repone.report.json" &&
            (link["device_identifier"] as? String) != nil && link["device_identifier"] as? String == report["device_identifier"] as? String,
            "Reference association mismatch")
        guard let count = report["summary_count"] as? Int, count >= 0, let summaries = report["summaries"] as? [[String: Any]],
              summaries.count == count, let integrity = report["integrity"] as? String,
              let notificationCount = report["notification_count"] as? Int,
              report["malformed_packets"] is Int, report["duplicate_rep_ids"] is Int else {
            throw V4Error.invalid("Invalid reference counts")
        }
        let rows = try Data(contentsOf: V4CaptureStore.url(directory, prefix, ".repone.jsonl")).split(separator: 10).map { line -> [String: Any] in
            guard let row = try JSONSerialization.jsonObject(with: Data(line)) as? [String: Any] else { throw V4Error.invalid("Invalid reference event") }
            return row
        }
        try requireV4(rows.first?["event"] as? String == "session_start" && rows.last?["event"] as? String == "session_end", "Reference session boundaries missing")
        var n = 0
        for row in rows.dropFirst().dropLast() {
            guard row["event"] as? String == "notification", let length = row["length"] as? Int, (0...1024).contains(length),
                  let hex = row["hex"] as? String, hex.utf8.count == length * 2,
                  hex.range(of: "^[0-9a-f]*$", options: .regularExpression) != nil else {
                throw V4Error.invalid("Malformed reference notification evidence")
            }
            n += 1
        }
        try requireV4(n == notificationCount, "Reference notification count mismatch")
        let expected = report["expected_repetitions"] as? Int
        try requireV4(expected == nil || expected! >= 0, "Invalid expected repetitions")
        return ["type": "repone", "integrity_original": integrity, "summary_count": count,
                "expected_repetitions": expected.flatMap { $0 > 0 ? $0 : nil } as Any? ?? NSNull(),
                "expected_count_mismatch": expected.map { $0 > 0 && $0 != count } ?? false,
                "timing": "host arrivals only; not precisely synchronized"]
    }

    // Diagnostic evidence is intentionally not a v1/v2 training-data bundle.
    // Preserve original files and offsets; never let a failed source appear PASS.
    static func exportPartial(directory: URL, prefix: String, to destination: URL) throws {
        try requireV4(prefix.range(of:"^[A-Za-z0-9_-]{1,100}$",options:.regularExpression) != nil,"Invalid prefix")
        let fm = FileManager.default
        try requireV4(!fm.fileExists(atPath:destination.path),"Export already exists")
        let resultURL = V4CaptureStore.url(directory,prefix,".result.json")
        let result = (try? JSONSerialization.jsonObject(with:Data(contentsOf:resultURL))) as? [String:Any]
        try requireV4(result?["integrity"] as? String != "PASS","Use verified recording export")
        let origin = (try? JSONSerialization.jsonObject(with:Data(contentsOf:V4CaptureStore.url(directory,prefix,".salvage.json")))) as? [String:Any]
        let checkpoint = (try? JSONDecoder().decode(V4CaptureStore.Checkpoint.self,
            from:Data(contentsOf:V4CaptureStore.url(directory,prefix,".state.json"))))
        var members: [Member] = []; var total: UInt64 = 0
        for (_,suffix) in suffixes + [("salvage_origin",".salvage.json")] {
            let url = V4CaptureStore.url(directory,prefix,suffix)
            guard fm.fileExists(atPath:url.path) else { continue }
            let stats = try measure(url,limit:min(maxTotal-total,suffix == ".fifo.bin" ? maxTotal : maxSidecar))
            total += stats.bytes
            members.append(Member(name:url.lastPathComponent,url:url,stats:stats))
        }
        try requireV4(members.contains { $0.name.hasSuffix(".fifo.bin") },"No partial FIFO evidence")
        let manifest: [String:Any] = ["kind":"lftvbt-unverified-source-evidence",
            "integrity":"PARTIAL","capture_prefix":prefix,
            "raw_start_offset":result?["raw_start_offset"] ?? origin?["raw_start_offset"] ?? (checkpoint == nil ? NSNull() : 0) as Any,
            "raw_end_offset":result?["raw_end_offset"] ?? NSNull(),
            "members":members.map { ["name":$0.name,"bytes":$0.stats.bytes,"sha256":$0.stats.sha256] as [String:Any] }]
        let json = try JSONSerialization.data(withJSONObject:manifest,options:[.sortedKeys])
        let temporary = destination.deletingLastPathComponent().appendingPathComponent("." + UUID().uuidString + ".zip")
        defer { try? fm.removeItem(at:temporary) }
        try writeArchive(temporary,manifest:json,members:members)
        try requireV4(!fm.fileExists(atPath:destination.path),"Export destination exists")
        try fm.moveItem(at:temporary,to:destination)
    }

    static func exportVideo(directory: URL, prefix: String, to destination: URL) throws {
        try requireV4(prefix.range(of: "^[A-Za-z0-9_-]{1,100}$", options: .regularExpression) != nil, "Invalid capture prefix")
        let fm = FileManager.default
        try requireV4(!fm.fileExists(atPath:destination.path),"Export already exists")
        let members = try [".mp4",".video.json",".result.json"].map { suffix -> Member in
            let url = V4CaptureStore.url(directory,prefix,suffix)
            return Member(name:url.lastPathComponent,url:url,stats:try measure(url,limit:UInt64(Int64.max)))
        }
        let report = try JSONSerialization.jsonObject(with: Data(contentsOf: V4CaptureStore.url(directory,prefix,".video.json"))) as? [String: Any]
        try requireV4(report?["capture_prefix"] as? String == prefix && report?["schema_version"] as? Int == 1 &&
            members[0].stats.bytes > 0, "Video report association or source missing")
        if report?["integrity"] as? String == "SAVED" {
            try requireV4(report?["bytes"] as? UInt64 == members[0].stats.bytes, "Saved video size differs from report")
        }
        let temporary = destination.deletingLastPathComponent().appendingPathComponent("." + UUID().uuidString + ".zip")
        defer { try? fm.removeItem(at:temporary) }
        try writeArchive(temporary,manifest:nil,members:members)
        try requireV4(!fm.fileExists(atPath:destination.path),"Export destination exists")
        try fm.moveItem(at:temporary,to:destination)
    }

    private static func writeArchive(_ url: URL, manifest: Data?, members: [Member]) throws {
        let archive = try Archive(url: url, accessMode: .create)
        // ZIP timestamps are local calendar fields; fixed local date matches
        // the Python fixture convention without depending on source mtime.
        let stamp = DateComponents(calendar: Calendar(identifier: .gregorian), year: 1980, month: 1, day: 1).date!
        if let manifest {
            try archive.addEntry(with: "manifest.json", type: .file, uncompressedSize: Int64(manifest.count),
                                 modificationDate: stamp, permissions: 0o600, compressionMethod: .deflate) { position, size in
                let start = Int(position)
                return manifest.subdata(in: start..<min(start + size, manifest.count))
            }
        }
        for member in members.sorted(by: { $0.name < $1.name }) {
            let input = try FileHandle(forReadingFrom: member.url)
            defer { try? input.close() }
            var count: UInt64 = 0, hash = SHA256(), crc = SourceCRC32()
            try archive.addEntry(with: member.name, type: .file, uncompressedSize: Int64(member.stats.bytes),
                                 modificationDate: stamp, permissions: 0o600, compressionMethod: .deflate) { position, size in
                try requireV4(position >= 0 && UInt64(position) == count, "Unexpected ZIP source position")
                let chunk = try input.read(upToCount: Int(min(UInt64(size), member.stats.bytes - count))) ?? Data()
                try requireV4(!chunk.isEmpty || count == member.stats.bytes, "Truncated ZIP source")
                count += UInt64(chunk.count); hash.update(data: chunk); crc.update(chunk)
                return chunk
            }
            let measured = Stats(bytes: count, sha256: hash.finalize().map { String(format: "%02x", $0) }.joined(), crc: crc.value)
            try requireV4(measured == member.stats && (try input.read(upToCount: 1) ?? Data()).isEmpty,
                          "Original source changed during export")
        }
    }
}