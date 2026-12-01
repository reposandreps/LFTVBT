import Foundation

// Same editable sidecar schema as Android TrialAnnotations.kt and the desktop.
struct TrialDraft: Codable, Equatable {
    var exercise = ""
    var loadKg = ""
    var repetitions = ""
    var setNumber = ""
    var rpe = ""
    var mountPosition = ""
    var orientation = "Screen up"
    var calibrationProfile = ""
    var notes = ""
    var useRepOne = false

    // Android's verified-set workflow keeps exercise/load but clears the
    // per-set values rather than accidentally carrying them into a new set.
    func afterVerifiedSet() -> Self {
        var next = self
        next.setNumber = ""; next.repetitions = ""; next.rpe = ""; next.notes = ""
        return next
    }

    static func load() -> Self {
        guard let data = UserDefaults.standard.data(forKey: "trial-draft-v1"),
              let value = try? JSONDecoder().decode(Self.self, from: data) else { return Self() }
        return value
    }
    func save() throws {
        _ = try details()
        UserDefaults.standard.set(try JSONEncoder().encode(self), forKey: "trial-draft-v1")
    }
    static func trimmed(_ s: String) -> String {
        s.replacingOccurrences(of: "\r\n", with: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
    }
    static func decimal(_ s: String) -> Double? { Double(trimmed(s).replacingOccurrences(of: ",", with: ".")) }
    func details() throws -> TrialAnnotation.Details {
        let fields = [(exercise, 100), (mountPosition, 100), (orientation, 100), (calibrationProfile, 500), (notes, 1500)]
        try requireV4(fields.allSatisfy { $0.0.utf16.count <= $0.1 && !$0.0.contains("\0") }, "Trial text exceeds supported limit")
        func number(_ s: String, _ range: ClosedRange<Double>, _ label: String) throws -> Double? {
            if Self.trimmed(s).isEmpty { return nil }
            guard let n = Self.decimal(s), n.isFinite, range.contains(n) else { throw V4Error.invalid(label) }
            return n
        }
        func integer(_ s: String, _ range: ClosedRange<Int>, _ label: String) throws -> Int? {
            if Self.trimmed(s).isEmpty { return nil }
            guard let n = Int(Self.trimmed(s)), range.contains(n) else { throw V4Error.invalid(label) }
            return n
        }
        return try TrialAnnotation.Details(exercise: Self.trimmed(exercise),
            load_kg: number(loadKg, 0...1000, "Load must be 0–1000 kg"),
            repetitions: integer(repetitions, 0...200, "Repetitions must be a whole number 0–200"),
            mount_position: Self.trimmed(mountPosition), device_orientation: Self.trimmed(orientation),
            reference_device: useRepOne ? "RepOne" : "None", calibration_profile: Self.trimmed(calibrationProfile),
            notes: Self.trimmed(notes), set_number: integer(setNumber, 1...9999, "Set number must be 1–9999"),
            rpe: number(rpe, 1...10, "RPE must be 1–10"))
    }
}

struct TrialAnnotation: Codable {
    struct Details: Codable {
        let exercise: String
        let load_kg: Double?
        let repetitions: Int?
        let mount_position, device_orientation, reference_device, calibration_profile, notes: String
        let set_number: Int?
        let rpe: Double?
        var draft: TrialDraft {
            var d = TrialDraft()
            d.exercise = exercise; d.loadKg = load_kg.map { String($0) } ?? ""
            d.repetitions = repetitions.map { String($0) } ?? ""; d.mountPosition = mount_position
            d.orientation = device_orientation; d.calibrationProfile = calibration_profile; d.notes = notes
            d.useRepOne = reference_device == "RepOne"; d.setNumber = set_number.map { String($0) } ?? ""
            d.rpe = rpe.map { String($0) } ?? ""
            return d
        }
    }
    let schema_version: Int
    let capture_prefix, capture_kind, created_utc, updated_utc: String
    let details: Details

    static func read(_ directory: URL, _ prefix: String) throws -> Self? {
        try requireV4(prefix.range(of: "^[A-Za-z0-9_-]{1,100}$", options: .regularExpression) != nil, "Invalid prefix")
        let url = V4CaptureStore.url(directory, prefix, ".trial.json")
        guard FileManager.default.fileExists(atPath: url.path) else { return nil }
        let value = try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
        try requireV4(value.schema_version == 1 && value.capture_prefix == prefix, "Annotation identity mismatch")
        _ = try value.details.draft.details()
        return value
    }
    static func write(_ directory: URL, _ prefix: String, _ draft: TrialDraft, kind: String = "trial") throws {
        let old = try read(directory, prefix)
        let now = ISO8601DateFormatter().string(from: Date())
        let record = try Self(schema_version: 1, capture_prefix: prefix, capture_kind: old?.capture_kind ?? kind,
            created_utc: old?.created_utc ?? now, updated_utc: now, details: draft.details())
        try writeDurableJSON(record, to: V4CaptureStore.url(directory, prefix, ".trial.json"))
    }
    static func exerciseKey(_ exercise: String) -> String {
        TrialDraft.trimmed(exercise).folding(options:.caseInsensitive,locale:Locale(identifier:"en_US_POSIX"))
    }
    static func suggest(_ directory: URL, exercise: String) -> Int {
        suggestions(directory)[exerciseKey(exercise)] ?? 1
    }
    static func index(_ directory: URL) -> [String:TrialAnnotation] {
        var values: [String:TrialAnnotation] = [:]
        let files = (try? FileManager.default.contentsOfDirectory(at:directory,includingPropertiesForKeys:nil)) ?? []
        for file in files where file.lastPathComponent.hasSuffix(".trial.json") {
            let p = String(file.lastPathComponent.dropLast(".trial.json".count))
            if let a = try? read(directory,p) { values[p] = a }
        }
        return values
    }
    // Build once at explicit history changes, not during every SwiftUI render.
    static func suggestions(_ directory: URL, annotations: [String:TrialAnnotation]? = nil) -> [String:Int] {
        var counts: [String:(maximum:Int,legacy:Int)] = [:]
        for (p,a) in annotations ?? index(directory) {
            guard a.capture_kind == "trial" else { continue }
            let key = exerciseKey(a.details.exercise)
            guard !key.isEmpty else { continue }
            var count = counts[key] ?? (0,0)
            if let n = a.details.set_number { count.maximum = max(count.maximum,n) }
            else if let result = try? JSONDecoder().decode(V4CaptureStore.Result.self,
                        from: Data(contentsOf: V4CaptureStore.url(directory,p,".result.json"))),
                    result.integrity == "PASS" { count.legacy += 1 }
            counts[key] = count
        }
        return counts.mapValues { min(9999,max($0.maximum,$0.legacy)+1) }
    }
    static func newPrefix() -> String {
        let date = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
        return "v4-" + date + "-" + UUID().uuidString.lowercased().prefix(8)
    }
}