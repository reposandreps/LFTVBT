import Foundation

// Port of Android CalibrationQuality.kt: source integrity and stationary QC
// are independent. No correction coefficients are applied to raw samples.
enum CalibrationQuality {
    static let modes = ["Basic","Standard","Extended"]
    static let allPoses = ["back","long_edge","short_edge","opposite_back","opposite_long_edge","opposite_short_edge"]
    static func poses(_ mode: String) -> [String] {
        Array(allPoses.prefix(mode == "Extended" ? 6 : mode == "Standard" ? 3 : 1))
    }
    static let labels = ["back":"Back flat, screen up","long_edge":"Blue button right","short_edge":"Blue button high",
        "opposite_back":"Opposite back, screen down","opposite_long_edge":"Blue button left","opposite_short_edge":"Blue button low"]
    static let instructions = ["back":"Lay the back flat on a stable surface, screen up.",
        "long_edge":"Rest on the long edge, screen toward you, blue button right.",
        "short_edge":"Rest on the short edge, screen toward you, blue button high.",
        "opposite_back":"Turn over, screen down, back facing up. Rest securely.",
        "opposite_long_edge":"Rest on the opposite long edge, screen toward you, blue button left.",
        "opposite_short_edge":"Rest on the opposite short edge, screen toward you, blue button low."]
    struct Reading {
        var report: [String: Any]
        let direction: [Double]
        let warnings: [String]
    }
    static func analyze(_ directory: URL, _ prefix: String) throws -> Reading {
        let result = try JSONDecoder().decode(V4CaptureStore.Result.self, from: Data(contentsOf: V4CaptureStore.url(directory,prefix,".result.json")))
        guard let s = result.last_status else { throw V4Error.invalid("Missing calibration terminal status") }
        try s.checkSource(session: result.session)
        try requireV4(result.integrity == "PASS" && s.mode == 5 && s.version == 4 && s.produced == s.acknowledged &&
            s.produced >= 13 && s.produced <= 2_000_000 && s.produced % 13 == 0, "Calibration source not qualified")
        let url = V4CaptureStore.url(directory,prefix,".fifo.bin")
        try requireV4((try url.resourceValues(forKeys:[.fileSizeKey]).fileSize) == Int(s.produced), "Unexpected calibration source size")
        let raw = try Data(contentsOf: url)
        var crc = SourceCRC32(); crc.update(raw)
        try requireV4(raw.count == Int(s.produced) && crc.value == s.crc32, "Calibration source CRC mismatch")
        let anchors = try Data(contentsOf: V4CaptureStore.url(directory,prefix,".anchors.jsonl")).split(separator: 10)
            .map { try JSONDecoder().decode(V4Wire.Anchor.self, from: Data($0)) }.filter { $0.start < s.produced }
        var estimated: Double?
        if anchors.count >= 2, let a = anchors.first, let b = anchors.last, b.start > a.start {
            let dt = b.fifo_end_us &- a.fifo_end_us
            if dt > 0 && dt < 120_000_000 {
                let rate = Double(b.start-a.start)/13 * 1_000_000/Double(dt)
                if (300...1800).contains(rate) { estimated = rate }
            }
        }
        let hz = estimated ?? Double(s.odr_hz)
        try requireV4((300...1800).contains(hz), "Invalid stationary time scale")
        let lo = Int((0.5*hz).rounded()), hi = Int((3.5*hz).rounded())
        try requireV4(hi <= raw.count/13 && hi-lo >= 400, "Stationary window too short")
        let b = [UInt8](raw)
        var mean = Array(repeating:0.0,count:6), m2 = mean
        var n = 0
        for frame in lo..<hi {
            let i = frame*13
            try requireV4(b[i] == 0x8c, "Invalid FIFO frame")
            n += 1
            for j in 0..<6 {
                let v = Double(Int16(bitPattern: UInt16(V4Wire.uint(b,i+1+j*2,2))))
                let delta = v-mean[j]
                mean[j] += delta/Double(n)
                m2[j] += delta*(v-mean[j])
            }
        }
        let std = m2.map { sqrt(max(0,$0/Double(n))) }
        let gs = 2000.0/32768, aS = 8.0/32768
        func norm(_ a: [Double]) -> Double { sqrt(a.reduce(0) { $0+$1*$1 }) }
        let gyro = mean.prefix(3).map { $0*gs }
        let gyroNoise = norm(std.prefix(3).map { $0*gs })
        let accelNoise = norm(std.suffix(3).map { $0*aS })
        let gravity = mean.suffix(3).map { $0*aS }, magnitude = norm(gravity)
        let direction = magnitude > 0 ? gravity.map { $0/magnitude } : []
        var warnings: [String] = []
        if gyroNoise > 3 { warnings.append("Gyro movement/noise exceeds 3 deg/s RMS") }
        if accelNoise > 0.05 { warnings.append("Acceleration movement/noise exceeds 0.05 g RMS") }
        if gyro.contains(where:{abs($0)>5}) { warnings.append("Nonzero rotation too large") }
        if !(0.80...1.20).contains(magnitude) { warnings.append("Measured gravity inconsistent with 1 g") }
        let report: [String: Any] = ["kind":"stationary_calibration","schema_version":1,
            "capture_session":result.session,"capture_crc32":s.crc32,"capture_integrity":"PASS",
            "stationary_qc":warnings.isEmpty ? "PASS" : "REVIEW","qc_warnings":warnings,"window_seconds":[0.5,3.5],
            "window_samples":n,"rate_hz_estimated":hz,"timing_basis":estimated == nil ? "nominal v4 STATUS ODR" : "fifo-anchor cadence estimate",
            "anchor_count":anchors.count,"gyro_bias_counts_xyz":Array(mean.prefix(3)),"gyro_bias_dps_xyz_nominal":gyro,
            "gyro_noise_rms_dps_nominal":gyroNoise,"accel_mean_counts_xyz":Array(mean.suffix(3)),
            "accel_noise_rms_g_nominal":accelNoise,"initial_gravity_direction_sensor_xyz":direction.isEmpty ? NSNull() as Any : direction,
            "gravity_magnitude_g_nominal":magnitude,"scale_provenance":"M5Unified BMI270 assumed +/-8g, +/-2000 dps; actual range registers not verified",
            "limitations":"Stationary QC only; no coefficients applied to source samples"]
        return Reading(report: report,direction:direction,warnings:warnings)
    }
    static func poseWarning(mode: String, pose: String, direction: [Double], previous: [String:[Double]]) -> String? {
        guard direction.count == 3, poses(mode).contains(pose) else { return "Missing gravity direction" }
        func dot(_ a:[Double],_ b:[Double])->Double { zip(a,b).reduce(0) { $0+$1.0*$1.1 } }
        func axis(_ a:[Double])->Int { a.indices.max(by:{abs(a[$0])<abs(a[$1])}) ?? 0 }
        if pose.hasPrefix("opposite_") {
            guard let base = previous[String(pose.dropFirst("opposite_".count))], base.count == 3 else { return "Missing original pose" }
            if dot(base,direction) > -0.95 { return "Wrong side — flip to the opposite face or edge" }
            if abs(direction[axis(base)]) < 0.95 { return "Opposite pose is not aligned" }
        } else {
            let idx = axis(direction)
            if abs(direction[idx]) < (mode == "Extended" ? 0.95 : 0.80) { return "Pose is tilted; rest the device securely" }
            for other in previous.values where other.count == 3 {
                if axis(other) == idx || abs(dot(other,direction)) > 0.35 { return "Use a different perpendicular face or edge" }
            }
        }
        return nil
    }
}

struct CalibrationRun {
    var mode = "Basic"
    var group = UUID().uuidString.lowercased()
    var device: UUID?
    var active = false
    var captures: [String:String] = [:]
    var directions: [String:[Double]] = [:]
    var message = ""
    func displayMessage(connected: Bool) -> String {
        if !message.isEmpty { return message }
        return connected ? "Position the device and hold it still" : "Connect M5 in Session"
    }
    var poses: [String] { CalibrationQuality.poses(mode) }
    var next: String? { captures.count < poses.count ? poses[captures.count] : nil }
    var complete: Bool { captures.count == poses.count }
    mutating func accept(_ pose: String, prefix: String, direction: [Double]) throws {
        try requireV4(active && pose == next && !captures.values.contains(prefix), "Unexpected calibration pose")
        captures[pose] = prefix; directions[pose] = direction
        if complete { active = false; message = "All poses accepted; raw data saved for desktop calibration analysis" }
        else { message = "Pose accepted. Position the device for the next pose." }
    }
}