import Foundation

// RepOne's stock 0273 packets are independent evidence, not M5 verification.
enum RepOneWire {
    static let service = "a5183278-ca65-45b7-b6c3-a68552f2026d"
    static let summary = "a5183278-ca65-45b7-b6c3-a68552f20273"
    static func decode(_ packet: Data, unix: UInt64, mono: UInt64) throws -> [String: Any] {
        try requireV4(packet.count == 22, "Expected 22-byte RepOne summary")
        let b = [UInt8](packet)
        let a = (0..<11).map { Int(V4Wire.uint(b, $0 * 2, 2)) }
        func optional(_ n: Int) -> Any { n == 65535 ? NSNull() as Any : n }
        return ["device_rep_id": a[0], "rep_number": a[1],
            "mean_velocity_mm_s": a[2], "mean_velocity_m_s": Double(a[2])/1000,
            "rom_mm": a[3], "peak_velocity_mm_s": a[4], "peak_velocity_m_s": Double(a[4])/1000,
            "peak_height_mm": a[5], "peak_location_pct": a[3] > 0 ? Double(a[5])*100/Double(a[3]) as Any : NSNull(),
            "duration_ms": a[6], "sample_count": optional(a[7]), "linear3d_mean_velocity_mm_s": optional(a[8]),
            "linear3d_rom_mm": optional(a[9]), "time_to_peak_velocity_ms": optional(a[10]),
            "host_time_unix_ns": unix, "host_time_monotonic_ns": mono]
    }
}

func hostClocks() -> (UInt64, UInt64) {
    (UInt64(Date().timeIntervalSince1970 * 1_000_000_000),
     UInt64(ProcessInfo.processInfo.systemUptime * 1_000_000_000))
}
func durableDictionary(_ value: [String: Any], to url: URL, replace: Bool = false) throws {
    try requireV4(replace || !FileManager.default.fileExists(atPath: url.path), "Sidecar already exists")
    var data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    data.append(10)
    #if os(iOS)
    try data.write(to:url,options:[.atomic,.completeFileProtectionUntilFirstUserAuthentication])
    #else
    try data.write(to: url, options: .atomic)
    #endif
    try syncPath(url)
    try syncPath(url.deletingLastPathComponent())
}

final class RepOneEvidence {
    private let directory: URL
    private let prefix: String
    private let identifier: String
    private let expected: Int?
    private let output: FileHandle
    private let start: (UInt64, UInt64)
    private var summaries: [[String: Any]] = []
    private var seen = Set<Int>()
    private var notifications = 0, malformed = 0, duplicates = 0
    private var failure: String?
    private var finished = false
    var count: Int { summaries.count }
    init(directory: URL, prefix: String, identifier: String, expected: Int?) throws {
        self.directory = directory; self.prefix = prefix; self.identifier = identifier; self.expected = expected
        let fm = FileManager.default
        let raw = V4CaptureStore.url(directory, prefix, ".repone.jsonl")
        try requireV4([".repone.jsonl", ".repone.report.json", ".reference-link.json"].allSatisfy {
            !fm.fileExists(atPath: V4CaptureStore.url(directory, prefix, $0).path)
        }, "Reference evidence already exists")
        #if os(iOS)
        let attributes: [FileAttributeKey: Any]? = [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication]
        #else
        let attributes: [FileAttributeKey: Any]? = nil
        #endif
        try requireV4(fm.createFile(atPath: raw.path, contents: nil, attributes:attributes), "Cannot create RepOne raw file")
        output = try FileHandle(forWritingTo: raw)
        start = hostClocks()
        try append(["event":"session_start", "mode":"repone_summary_reference", "device_identifier":identifier,
            "characteristics":[RepOneWire.summary], "time_utc":ISO8601DateFormatter().string(from: Date()),
            "time_unix_ns": start.0, "time_monotonic_ns": start.1,
            "safety":"0273 notifications only; no vendor writes or bulk ACK"])
        try output.synchronize()
        try syncPath(directory)
    }
    private func append(_ value: [String: Any]) throws {
        var data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
        data.append(10)
        try output.write(contentsOf: data)
    }
    func markFailure(_ message: String) { if failure == nil { failure = message } }
    func accept(_ packet: Data, unix: UInt64, mono: UInt64) {
        guard !finished && failure == nil else { return }
        do {
            // Preserve raw evidence before any decode.
            try append(["event":"notification","characteristic_uuid":RepOneWire.summary,
                "length":packet.count,"hex":packet.map { String(format:"%02x",$0) }.joined(),
                "time_unix_ns":unix,"time_monotonic_ns":mono])
            notifications += 1
            do {
                let summary = try RepOneWire.decode(packet, unix: unix, mono: mono)
                if let id = summary["device_rep_id"] as? Int, !seen.insert(id).inserted { duplicates += 1 }
                summaries.append(summary)
            } catch { malformed += 1 }
            if notifications % 32 == 0 { try output.synchronize() }
        } catch { markFailure(error.localizedDescription) }
    }
    func finish() throws {
        guard !finished else { return }
        finished = true
        let end = hostClocks()
        try append(["event":"session_end","count":notifications,"error":failure as Any? ?? NSNull(),
            "time_utc":ISO8601DateFormatter().string(from: Date()),"time_unix_ns":end.0,"time_monotonic_ns":end.1])
        try output.synchronize()
        try output.close()
        let integrity = failure != nil ? "ERROR" : summaries.isEmpty || malformed > 0 || duplicates > 0 ? "INCOMPLETE" : "SUMMARY_CAPTURED_UNVERIFIED"
        let raw = prefix + ".repone.jsonl", report = prefix + ".repone.report.json"
        try durableDictionary(["capture_type":"repone_summary_reference","integrity":integrity,"raw_file":raw,
            "device_identifier":identifier,"notification_count":notifications,"summary_count":summaries.count,
            "expected_repetitions":expected as Any? ?? NSNull(),"expected_count_mismatch":expected.map { $0 > 0 && $0 != summaries.count } ?? false,
            "malformed_packets":malformed,"duplicate_rep_ids":duplicates,"error":failure as Any? ?? NSNull(),
            "trajectory_status":"NOT_CAPTURED_UNQUALIFIED","timing":"host callback timestamps only; not precisely synchronized","summaries":summaries],
            to: V4CaptureStore.url(directory, prefix, ".repone.report.json"))
        try durableDictionary(["schema_version":1,"trial_prefix":prefix,"reference_type":"repone","device_identifier":identifier,
            "raw_file":raw,"report_file":report,"reference_integrity":integrity,
            "host_start_unix_ns":start.0,"host_start_monotonic_ns":start.1,"source_timing":"arrival only; no exact M5 alignment"],
            to: V4CaptureStore.url(directory, prefix, ".reference-link.json"))
    }
}