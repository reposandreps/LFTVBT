import Foundation

@MainActor final class FakeV4Link: V4Link {
    var connected = true
    var overflowed = false
    var mode: UInt8 = 0
    var session: UInt64 = 0
    var ack: UInt64 = 0
    var finalAcks = 0
    var startCommands = 0
    var badCRC = false
    var dropLiveOnce = false
    var dropEveryLive = false
    var deliverAllLive = false
    var staleLiveStatusReads = 0
    var staleReadsServed = 0
    var acksAheadOfReportedProduced = 0
    var stopCommands = 0
    var staleReadsAtStop = 0
    var lastReportedProduced: UInt64 = 0
    var liveOldestOverride: UInt64?
    var livePositiveAcks = 0
    var stoppedResumes = 0
    var stoppedChunkLimit: Int?
    var lossDrops: UInt64 = 0
    var refusesLostReplay = false
    var discardCommands = 0
    var onWait: ((TimeInterval) -> Void)?
    var reconnectAttempts = 0
    var replaceSessionOnReconnect = false
    var subscribed = false
    var queue: [Data] = []
    let sid: UInt64
    let source = Data((0..<4).flatMap { i in [UInt8(0x8c)] + Array(repeating: UInt8(i), count: 12) })
    init(_ sid: UInt64) { self.sid = sid }
    func le(_ x: UInt64, _ n: Int) -> [UInt8] { (0..<n).map { UInt8(truncatingIfNeeded: x >> (8*$0)) } }
    func status() async throws -> V4Wire.Status {
        var crc = SourceCRC32(); crc.update(source)
        var produced = session == 0 ? 0 : UInt64(source.count)
        var reportedAck = ack
        if mode == 1 && !subscribed && staleLiveStatusReads > 0 && produced > 13 {
            produced -= 13
            reportedAck = min(ack, produced)
            staleLiveStatusReads -= 1; staleReadsServed += 1
            crc = SourceCRC32(); crc.update(Data(source.prefix(Int(produced))))
        }
        lastReportedProduced = produced
        let oldest = mode == 1 && !subscribed ? (liveOldestOverride ?? reportedAck) : reportedAck
        var b = [UInt8(4), mode] + le(800, 2)
        for v in [session, oldest, produced, reportedAck] { b += le(v, 8) }
        b += le(UInt64(badCRC ? crc.value ^ 1 : crc.value), 4)
        b += le(lossDrops,4)
        for _ in 0..<4 { b += le(0, 4) }
        b += le(185, 2) + le(4, 2)
        return try V4Wire.Status(Data(b))
    }
    func subscribe() async throws { subscribed = true }
    func unsubscribe() async throws { subscribed = false }
    func packet(_ offset: Int) -> Data {
        var p = le(session, 8) + le(UInt64(offset), 8) + le(UInt64(offset), 8)
        for v: UInt64 in [1, 2, 3, 4] { p += le(v, 4) }
        p += le(13, 2) + Array(source[offset..<(offset+13)])
        return Data(p)
    }
    func writeControl(_ value: Data) async throws {
        let b = Array(value)
        switch b[0] {
        case 83: startCommands += 1; session = sid; mode = 1; ack = 0
        case 88: stopCommands += 1; staleReadsAtStop = staleReadsServed; mode = 2
        case 65:
            try requireV4(V4Wire.uint(b, 1, 8) == session, "Wrong ACK session")
            try requireV4(mode != 4,"Never ACK a terminal-invalid source")
            let requested = V4Wire.uint(b, 9, 8)
            try requireV4(requested >= ack && requested <= source.count, "ACK outside actual cache")
            if requested > lastReportedProduced { acksAheadOfReportedProduced += 1 }
            ack = requested
            if mode == 1 && ack > 0 { livePositiveAcks += 1 }
            if mode == 2 && ack == source.count { finalAcks += 1; mode = 5 }
        case 82:
            try requireV4(subscribed && V4Wire.uint(b, 1, 8) == session, "Wrong RESUME")
            let offset = Int(V4Wire.uint(b, 9, 8))
            // Deliberately skip a frame during live capture; stopped replay is complete.
            let offsets = Array(stride(from: offset, to: source.count, by: 13))
            if mode == 4 && refusesLostReplay { queue = []; return }
            if mode == 2 {
                stoppedResumes += 1
                queue = Array(offsets.prefix(stoppedChunkLimit ?? offsets.count)).map(packet)
            } else { queue = (mode == 1 && !deliverAllLive ? offsets.filter { $0 != 13 } : offsets).map(packet) }
            if let first = queue.first { queue.insert(first, at: 0) }
        case 68:
            try requireV4(mode == 4 && V4Wire.uint(b,1,8) == session &&
                          V4Wire.uint(b,9,8) == source.count,"Invalid discard")
            discardCommands += 1; mode = 0; session = 0; ack = 0; lossDrops = 0; queue = []
        default: throw V4Error.invalid("Unexpected command")
        }
    }
    func nextPacket(wait: TimeInterval) async throws -> Data? {
        if !queue.isEmpty {
            let packet = queue.removeFirst()
            if mode == 1 && (dropLiveOnce || dropEveryLive) {
                dropLiveOnce = false; connected = false; subscribed = false; queue = []
            }
            return packet
        }
        if wait > 0 {
            if let onWait { onWait(wait) }
            else { try await Task.sleep(nanoseconds: UInt64(wait * 1e9)) }
        }
        return nil
    }
    func temperature() async throws -> Data? { nil }
    func reconnectForCapture() async throws {
        reconnectAttempts += 1
        connected = true; overflowed = false; queue = []
        if replaceSessionOnReconnect { session += 1 }
    }
}

func reject(_ label: String, _ action: () throws -> Void) throws {
    do { try action() } catch { return }
    throw V4Error.invalid("Expected rejection: " + label)
}

@MainActor func rejectAsync(_ label: String, _ action: () async throws -> Void) async throws {
    do { try await action() } catch { return }
    throw V4Error.invalid("Expected rejection: " + label)
}

@MainActor func verifyLaggingStatus(_ directory: URL) async throws {
    var elapsed = 0.0
    let engine = V4CaptureEngine(directory:directory,clock:{ elapsed }) { _ in }
    let rolling = FakeV4Link(0xfedcba9876543250)
    rolling.deliverAllLive = true
    rolling.staleLiveStatusReads = 2
    rolling.onWait = { elapsed += $0 }
    try await engine.record(rolling,seconds:18)
    try requireV4(rolling.staleReadsServed == 2 && rolling.livePositiveAcks >= 2 &&
                  rolling.acksAheadOfReportedProduced == 1 &&
                  rolling.finalAcks == 1 && rolling.startCommands == 1,
                  "Direct durable ACK despite lag; wait for confirmation")
    let stopping = FakeV4Link(0xfedcba9876543251)
    stopping.deliverAllLive = true; stopping.staleLiveStatusReads = 100
    stopping.onWait = { elapsed += $0 }
    try await engine.record(stopping,seconds:1)
    try requireV4(stopping.staleReadsAtStop == 1 && stopping.stopCommands == 1 &&
                  stopping.finalAcks == 1 && stopping.startCommands == 1,
                  "STOP must not wait for live upper-bound coverage")
    let stale = FakeV4Link(0xfedcba9876543252)
    stale.deliverAllLive = true; stale.staleLiveStatusReads = 100
    stale.onWait = { elapsed += $0 }
    try await rejectAsync("Persistent stale ACK confirmation") { try await engine.record(stale,seconds:18) }
    try requireV4(stale.staleReadsServed >= 2 && stale.staleReadsServed <= 34 &&
                  stale.livePositiveAcks == 1 && stale.finalAcks == 0,
                  "Bound confirmation; no terminal PASS without observed ACK")
    let lost = FakeV4Link(0xfedcba9876543253)
    lost.liveOldestOverride = 26
    lost.onWait = { elapsed += $0 }
    try await rejectAsync("Actual retention loss") { try await engine.record(lost,seconds:18) }
    try requireV4(lost.livePositiveAcks == 0 && lost.finalAcks == 0,
                  "Retention loss still refuses ACK")

    // A valid local checkpoint can be newer than the live published tail.
    let recovery = FakeV4Link(0xfedcba9876543254)
    recovery.session = recovery.sid; recovery.mode = 1; recovery.ack = 13
    recovery.staleLiveStatusReads = 2
    let originalPrefix = "stale-recovery-original"
    do {
        let store = try V4CaptureStore(directory:directory,prefix:originalPrefix,session:recovery.sid)
        for offset in stride(from:0,to:recovery.source.count,by:13) {
            _ = try store.accept(V4Wire.Fragment(recovery.packet(offset)))
        }
        _ = try store.checkpoint()
    }
    let originalURL = V4CaptureStore.url(directory,originalPrefix,".fifo.bin")
    let original = try Data(contentsOf:originalURL)
    try requireV4(try await engine.hasRecoverableCheckpoint(recovery), "Refresh before hiding valid checkpoint")
    recovery.staleLiveStatusReads = 100
    try await rejectAsync("Persistent recovery STATUS lag") { try await engine.recover(recovery) }
    try requireV4(recovery.stopCommands == 0 && recovery.finalAcks == 0 && recovery.startCommands == 0,
                  "Do not stop or acknowledge unqualified recovery checkpoint")
    recovery.staleLiveStatusReads = 3
    try await engine.recover(recovery)
    try requireV4(recovery.stopCommands == 1 && recovery.finalAcks == 1 && recovery.startCommands == 0 &&
                  (try Data(contentsOf:originalURL)) == original,
                  "Recover same original after STATUS catches up; preserve files")
    print("Direct durable ACK, delayed confirmation, prompt STOP and recovery STATUS lag PASS")
}

@main struct V4ContractTests {
    @MainActor static func main() async throws {
        let output = URL(fileURLWithPath: CommandLine.arguments[1])
        try await verifyLaggingStatus(output.appendingPathComponent("status-lag"))
        let directory = output.appendingPathComponent("captures")
        let engine = V4CaptureEngine(directory: directory) { _ in }
        let link = FakeV4Link(0xfedcba9876543210)
        try requireV4(try await engine.readyForNewCapture(link), "Idle source can start")
        try await engine.record(link, seconds: 0.05)
        try requireV4(try await engine.readyForNewCapture(link), "Verified source can start again")
        try requireV4(link.finalAcks == 1 && link.mode == 5 && link.startCommands == 1, "Normal terminal ACK")
        let first = SavedCapture.list(in: directory).filter { $0.integrity == "PASS" }
        try requireV4(first.count == 1, "Expected one verified capture")
        try requireV4(try Data(contentsOf: V4CaptureStore.url(directory, first[0].prefix, ".fifo.bin")) == link.source, "Replay bytes mismatch")
        let recovered = FakeV4Link(0xfedcba9876543211)
        recovered.session = recovered.sid; recovered.mode = 1; recovered.ack = 13
        try requireV4(!(try await engine.readyForNewCapture(recovered)), "Retained active source cannot be replaced")
        let old = V4CaptureStore.url(directory, "interrupted", ".fifo.bin")
        do {
            let partial = try V4CaptureStore(directory: directory, prefix: "interrupted", session: recovered.sid)
            _ = try partial.accept(V4Wire.Fragment(recovered.packet(0)))
            _ = try partial.checkpoint()
        }
        let oldBytes = try Data(contentsOf: old)
        try await engine.recover(recovered)
        try requireV4(recovered.startCommands == 0 && recovered.finalAcks == 1, "Recovery must not START")
        try requireV4(try Data(contentsOf: old) == oldBytes, "Original partial changed")
        let broken = FakeV4Link(0xfedcba9876543212); broken.badCRC = true
        var rejected = false
        do { try await engine.record(broken, seconds: 0.05) } catch { rejected = true }
        try requireV4(rejected && broken.finalAcks == 0, "Bad source CRC must withhold terminal ACK")
        let saved = SavedCapture.list(in: directory).filter { $0.integrity == "PASS" }
        try requireV4(saved.count == 2, "Only verified sessions eligible")
        try V4Bundle.export(directory: directory, prefixes: saved.map { $0.prefix }, to: output.appendingPathComponent("capture.zip"))
        print("Simulated capture, gap/replay, original-session recovery, CRC rejection and ZIP export PASS")
        // Annotations remain independent from all original FIFO evidence.
        let paired = first[0].prefix
        let source = V4CaptureStore.url(directory, paired, ".fifo.bin")
        let original = try Data(contentsOf: source)
        var draft = TrialDraft()
        draft.exercise = "Bench press"; draft.loadKg = "100,5"; draft.repetitions = "3"
        draft.setNumber = "2"; draft.rpe = "8.5"; draft.useRepOne = true
        try TrialAnnotation.write(directory, paired, draft)
        let annotation = try TrialAnnotation.read(directory, paired)
        try requireV4(annotation?.details.load_kg == 100.5 && annotation?.details.repetitions == 3 &&
            annotation?.details.set_number == 2 && annotation?.details.rpe == 8.5, "Annotation roundtrip")
        try requireV4(TrialAnnotation.suggest(directory, exercise: "bench press") == 3, "Set suggestion")
        draft.notes = "edited"
        try TrialAnnotation.write(directory, paired, draft)
        try requireV4(try TrialAnnotation.read(directory, paired)?.created_utc == annotation?.created_utc, "Annotation creation timestamp")
        try requireV4(try Data(contentsOf: source) == original, "Editing must never mutate raw source")
        var bad = draft; bad.loadKg = "nan"
        try reject("Invalid load") { _ = try bad.details() }
        let invalidExport = output.appendingPathComponent("invalid-paired.zip")
        try reject("Missing reference evidence") { try V4Bundle.export(directory: directory, prefixes: [paired], to: invalidExport) }
        let recorder = try RepOneEvidence(directory: directory, prefix: paired, identifier: "fixture-reference", expected: 3)
        let values: [UInt64] = [1, 2, 500, 400, 800, 200, 900, 65535, 500, 400, 450]
        let packet = Data(values.flatMap { link.le($0, 2) })
        let decoded = try RepOneWire.decode(packet, unix: 10, mono: 20)
        try requireV4(decoded["mean_velocity_m_s"] as? Double == 0.5 &&
            decoded["peak_velocity_m_s"] as? Double == 0.8 && decoded["sample_count"] is NSNull, "RepOne wire units and null sentinel")
        recorder.accept(packet, unix: 10, mono: 20)
        recorder.accept(packet, unix: 11, mono: 21)
        recorder.accept(Data([1]), unix: 12, mono: 22)
        try recorder.finish()
        let reportURL = V4CaptureStore.url(directory, paired, ".repone.report.json")
        let reference = try JSONSerialization.jsonObject(with: Data(contentsOf: reportURL)) as! [String: Any]
        try requireV4(reference["notification_count"] as? Int == 3 && reference["summary_count"] as? Int == 2 &&
            reference["duplicate_rep_ids"] as? Int == 1 && reference["malformed_packets"] as? Int == 1 &&
            reference["expected_count_mismatch"] as? Bool == true && reference["integrity"] as? String == "INCOMPLETE", "Reference error provenance")
        try V4Bundle.export(directory: directory, prefixes: saved.map { $0.prefix }, to: output.appendingPathComponent("paired.zip"))
        // A stable, level five-second raw fixture: exact 800 Hz, 1 g on Z.
        let cal = "fixture-calibration", sid: UInt64 = 0xfedcba9876543220
        var frame = Data([0x8c]); frame.append(Data(repeating: 0, count: 10)); frame.append(contentsOf: [0,16])
        var raw = Data()
        for _ in 0..<4000 { raw.append(frame) }
        let n = UInt64(raw.count)
        var checksum = SourceCRC32(); checksum.update(raw)
        var statusBytes: [UInt8] = [4,5] + link.le(800,2)
        for v in [sid,n,n,n] { statusBytes += link.le(v,8) }
        statusBytes += link.le(UInt64(checksum.value),4)
        for _ in 0..<5 { statusBytes += link.le(0,4) }
        statusBytes += link.le(185,2) + link.le(2,2)
        let status = try V4Wire.Status(Data(statusBytes))
        try raw.write(to: V4CaptureStore.url(directory,cal,".fifo.bin"))
        let anchors = [
            V4Wire.Anchor(start: 0, fifo_end_us: 0, tick24: 0, clock_start_us: 0, clock_end_us: 0),
            V4Wire.Anchor(start: 13*800, fifo_end_us: 1_000_000, tick24: 0, clock_start_us: 0, clock_end_us: 0)
        ]
        var anchorData = Data()
        for a in anchors { anchorData.append(try JSONEncoder().encode(a)); anchorData.append(10) }
        try anchorData.write(to: V4CaptureStore.url(directory,cal,".anchors.jsonl"))
        try writeDurableJSON(V4CaptureStore.Result(integrity: "PASS", session: sid, last_status: status, error: nil), to: V4CaptureStore.url(directory,cal,".result.json"))
        let reading = try CalibrationQuality.analyze(directory,cal)
        try requireV4(reading.warnings.isEmpty && reading.direction == [0,0,1] &&
            reading.report["window_samples"] as? Int == 2400, "Stationary calibration")
        try requireV4(CalibrationQuality.poseWarning(mode:"Extended",pose:"opposite_back",direction:[0,0,-1],previous:["back":[0,0,1]]) == nil, "Opposite pose")
        try requireV4(CalibrationQuality.poseWarning(mode:"Standard",pose:"long_edge",direction:[0,0,1],previous:["back":[0,0,1]]) != nil, "Reject same axis")
        let initialRun = CalibrationRun()
        try requireV4(initialRun.displayMessage(connected:false) == "Connect M5 in Session", "Disconnected calibration prompt")
        try requireV4(initialRun.displayMessage(connected:true) == "Position the device and hold it still", "Connected calibration prompt")
        var run = CalibrationRun(mode:"Extended",active:true)
        for (pose, direction) in zip(run.poses, [[0.0,0,1],[1,0,0],[0,1,0],[0,0,-1],[-1,0,0],[0,-1,0]]) {
            try requireV4(CalibrationQuality.poseWarning(mode:run.mode,pose:pose,direction:direction,previous:run.directions) == nil, "Pose sequence")
            try run.accept(pose,prefix:pose,direction:direction)
        }
        try requireV4(run.complete && !run.active, "Extended sequence completion")
        try requireV4(run.displayMessage(connected:true) == run.message, "Preserve completion message")
        try durableDictionary(reading.report,to:V4CaptureStore.url(directory,cal,".calibration.json"))
        try V4Bundle.export(directory:directory,prefixes:[cal],to:output.appendingPathComponent("calibration.zip"))
        raw[0] ^= 1
        try raw.write(to: V4CaptureStore.url(directory,cal,".fifo.bin"))
        try reject("Corrupt calibration raw") { _ = try CalibrationQuality.analyze(directory,cal) }
        // This fixture tests original-byte video ZIP packaging, not camera encoding.
        let clip = Data([0,0,0,8,102,116,121,112])
        try clip.write(to: V4CaptureStore.url(directory,paired,".mp4"))
        let video = ["capture_prefix":paired,"schema_version":1,"integrity":"SAVED","bytes":clip.count] as [String:Any]
        try durableDictionary(video,to:V4CaptureStore.url(directory,paired,".video.json"))
        try V4Bundle.exportVideo(directory:directory,prefix:paired,to:output.appendingPathComponent("video.zip"))
        try durableDictionary(["capture_prefix":"other","schema_version":1,"integrity":"SAVED","bytes":clip.count],to:V4CaptureStore.url(directory,paired,".video.json"),replace:true)
        try reject("Video association mismatch") { try V4Bundle.exportVideo(directory:directory,prefix:paired,to:output.appendingPathComponent("wrong-video.zip")) }
        try durableDictionary(video,to:V4CaptureStore.url(directory,paired,".video.json"),replace:true)
        print("Annotation, paired reference, stationary calibration, pose sequence and video archive regressions PASS")
        // Simulate suspension/transport loss after receiving the first packet:
        // the live reconnect must replay from a durable offset, never START again.
        let reconnectDirectory = output.appendingPathComponent("live-reconnect")
        let reconnectEngine = V4CaptureEngine(directory:reconnectDirectory) { _ in }
        let interrupted = FakeV4Link(0xfedcba9876543230)
        interrupted.dropLiveOnce = true
        try await reconnectEngine.record(interrupted,seconds:0.2)
        let resumed = SavedCapture.list(in:reconnectDirectory).filter { $0.integrity == "PASS" }
        try requireV4(interrupted.reconnectAttempts == 1 && interrupted.startCommands == 1 &&
            interrupted.finalAcks == 1 && resumed.count == 1,"Live reconnect must not create a new source")
        try requireV4(try Data(contentsOf:V4CaptureStore.url(reconnectDirectory,resumed[0].prefix,".fifo.bin")) == interrupted.source,
            "Live reconnect original-byte mismatch")
        let changed = FakeV4Link(0xfedcba9876543231)
        changed.dropLiveOnce = true; changed.replaceSessionOnReconnect = true
        try await rejectAsync("Changed source during reconnect") { try await reconnectEngine.record(changed,seconds:0.2) }
        try requireV4(changed.finalAcks == 0 && changed.startCommands == 1,"Never ACK another source")
        print("Same-session live reconnect and wrong-session rejection PASS")
        let longerDirectory = output.appendingPathComponent("longer")
        var elapsed = 0.0
        let longer = V4CaptureEngine(directory:longerDirectory,clock:{ elapsed }) { _ in }
        let rolling = FakeV4Link(0xfedcba9876543240)
        rolling.onWait = { elapsed += $0 }
        rolling.stoppedChunkLimit = 1
        try await longer.record(rolling,seconds:18)
        try requireV4(rolling.livePositiveAcks >= 2 && rolling.stoppedResumes >= 2 &&
                      rolling.finalAcks == 1,"Periodic rolling ACK and multi-round stopped replay")
        let noProgress = FakeV4Link(0xfedcba9876543241)
        noProgress.dropEveryLive = true
        try await rejectAsync("Repeated no-progress reconnect") { try await longer.record(noProgress) }
        try requireV4(noProgress.reconnectAttempts == 3 && noProgress.finalAcks == 0 &&
                      noProgress.startCommands == 1,"Bound repeated reconnects without new START")
        let exhausted = FakeV4Link(0xfedcba9876543242)
        exhausted.onWait = { elapsed += $0 }; exhausted.stoppedChunkLimit = 0
        try await rejectAsync("Stopped replay exhaustion") { try await longer.record(exhausted,seconds:1) }
        try requireV4(exhausted.stoppedResumes == 5 && exhausted.finalAcks == 0,"Bound stopped replay")
        print("Periodic live ACK, repeated reconnect exhaustion and stopped replay bounds PASS")

        let lostDir = output.appendingPathComponent("lost")
        let lostEngine = V4CaptureEngine(directory:lostDir,clock:{ elapsed }) { _ in }
        let lost = FakeV4Link(0xfedcba9876543250)
        lost.mode = 4; lost.session = lost.sid; lost.ack = 13; lost.lossDrops = 13
        lost.onWait = { elapsed += $0 }
        do {
            let partial = try V4CaptureStore(directory:lostDir,prefix:"lost-original",session:lost.sid)
            _ = try partial.accept(V4Wire.Fragment(lost.packet(0)))
            _ = try partial.checkpoint()
        }
        try requireV4(!(try await lostEngine.readyForNewCapture(lost)),"Terminal loss is not ready for START")
        try await rejectAsync("Terminal loss remains partial") { try await lostEngine.recover(lost) }
        let salvage = SavedCapture.list(in:lostDir).first { $0.prefix.hasSuffix("-salvage") }!
        let report = try JSONSerialization.jsonObject(with:Data(contentsOf:V4CaptureStore.url(lostDir,salvage.prefix,".result.json"))) as! [String:Any]
        try requireV4(salvage.integrity == "PARTIAL" && report["retained_prefix_crc_matches"] as? Bool == true &&
            lost.finalAcks == 0 && lost.discardCommands == 0 && lost.ack == 13 &&
            (try Data(contentsOf:V4CaptureStore.url(lostDir,salvage.prefix,".fifo.bin"))) == lost.source,
            "Frozen source replay must preserve bytes and loss verdict")
        try requireV4(try Data(contentsOf:V4CaptureStore.url(lostDir,"lost-original",".fifo.bin")) == lost.source.prefix(13),"Original local prefix immutable")
        try V4Bundle.exportPartial(directory:lostDir,prefix:salvage.prefix,to:output.appendingPathComponent("partial.zip"))
        try reject("Partial must not become normal bundle") { try V4Bundle.export(directory:lostDir,prefixes:[salvage.prefix],to:output.appendingPathComponent("invalid-loss.zip")) }
        let expected = lostEngine.salvagedStatus!
        lost.session += 1
        try await rejectAsync("Changed invalid session") { try await lostEngine.resetInvalid(lost,expected:expected) }
        try requireV4(lost.discardCommands == 0,"No discard of a changed session")
        lost.session = lost.sid
        try await lostEngine.resetInvalid(lost,expected:expected)
        try requireV4(lost.discardCommands == 1 && lost.mode == 0,"Explicit confirmed reset")

        let suffix = FakeV4Link(0xfedcba9876543251)
        suffix.session = suffix.sid; suffix.mode = 4; suffix.ack = 26; suffix.lossDrops = 13
        suffix.onWait = { elapsed += $0 }
        try await rejectAsync("Retained suffix") { try await lostEngine.recover(suffix) }
        let suffixCapture = SavedCapture.list(in:lostDir).first { item in
            guard let data = try? Data(contentsOf:V4CaptureStore.url(lostDir,item.prefix,".result.json")),
                  let result = try? JSONDecoder().decode(V4CaptureStore.Result.self,from:data) else { return false }
            return result.session == suffix.sid
        }!
        let suffixReport = try JSONSerialization.jsonObject(with:Data(contentsOf:V4CaptureStore.url(lostDir,suffixCapture.prefix,".result.json"))) as! [String:Any]
        try requireV4(suffixReport["raw_start_offset"] as? UInt64 == 26 &&
            suffixReport["raw_end_offset"] as? UInt64 == 52 &&
            (try Data(contentsOf:V4CaptureStore.url(lostDir,suffixCapture.prefix,".fifo.bin"))) == suffix.source.dropFirst(26),
            "Suffix retains original absolute offsets")
        let oldFirmware = FakeV4Link(0xfedcba9876543252)
        oldFirmware.session = oldFirmware.sid; oldFirmware.mode = 4; oldFirmware.lossDrops = 13
        oldFirmware.refusesLostReplay = true; oldFirmware.onWait = { elapsed += $0 }
        try await rejectAsync("Old firmware refuses overflow replay") { try await lostEngine.recover(oldFirmware) }
        try requireV4(lostEngine.salvagedStatus?.session == oldFirmware.sid &&
                      oldFirmware.discardCommands == 0 && oldFirmware.finalAcks == 0,"Old firmware leaves explicit partial/reset path")
        // Simulate a crash after suffix bytes are written but before the
        // terminal report: the durable origin must still accompany the bytes.
        let interruptedPrefix = "crashed-salvage"
        for ext in [".fifo.bin",".anchors.jsonl",".salvage.json"] {
            try FileManager.default.copyItem(at:V4CaptureStore.url(lostDir,suffixCapture.prefix,ext),
                to:V4CaptureStore.url(lostDir,interruptedPrefix,ext))
        }
        try V4Bundle.exportPartial(directory:lostDir,prefix:interruptedPrefix,to:output.appendingPathComponent("partial-crash.zip"))
        print("Terminal-invalid retained prefix/suffix, legacy refusal, export isolation and explicit reset PASS")
        var failedDraft = draft; failedDraft.setNumber = "7"
        try TrialAnnotation.write(directory,"failed-numbered",failedDraft)
        try requireV4(TrialAnnotation.suggest(directory,exercise:"BENCH PRESS") == 8,"Failed numbered sets count like Android")
        let next = failedDraft.afterVerifiedSet()
        try requireV4(next.setNumber.isEmpty && next.repetitions.isEmpty && next.rpe.isEmpty && next.notes.isEmpty &&
                      next.exercise == failedDraft.exercise && next.loadKg == failedDraft.loadKg,
                      "Verified set clears only per-set fields like Android")
    }
}