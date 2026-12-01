import Foundation

// The engine serializes all BLE commands and source-file writes. The platform
// adapter owns notification buffering and rejects ATT operations on stale links.
@MainActor
protocol V4Link: AnyObject {
    var connected: Bool { get }
    var overflowed: Bool { get }
    func status() async throws -> V4Wire.Status
    func subscribe() async throws
    func unsubscribe() async throws
    func writeControl(_ value: Data) async throws
    func nextPacket(wait: TimeInterval) async throws -> Data?
    func temperature() async throws -> Data?
    func reconnectForCapture() async throws
}
extension V4Link {
    func reconnectForCapture() async throws { throw V4Error.invalid("Link cannot reconnect automatically") }
}

struct V4Temperature: Encodable {
    let kind = "BMI270 die temperature"
    let version: UInt8
    let start_c, end_c: Double?
    let start_raw, end_raw: Int16?
    let timing = "start=recent idle sample (<=5s), end=first post-STOP read"
    let correction = "none"

    init(_ packet: Data, session: UInt64) throws {
        try requireV4(packet.count == 16, "Invalid temperature metadata length")
        let b = [UInt8](packet)
        version = b[0]
        let flags = b[1]
        try requireV4(version == 1 && flags & 0xfc == 0 && V4Wire.uint(b, 2, 2) == 0 &&
                      V4Wire.uint(b, 4, 8) == session, "Temperature session/version mismatch")
        let start = Int16(bitPattern: UInt16(V4Wire.uint(b, 12, 2)))
        let end = Int16(bitPattern: UInt16(V4Wire.uint(b, 14, 2)))
        try requireV4((flags & 1 == 0 || start != Int16.min) &&
                      (flags & 2 == 0 || end != Int16.min), "Invalid die temperature marked valid")
        start_raw = flags & 1 == 0 ? nil : start
        end_raw = flags & 2 == 0 ? nil : end
        start_c = start_raw.map { 23 + Double($0) / 512 }
        end_c = end_raw.map { 23 + Double($0) / 512 }
    }
}

@MainActor
final class V4CaptureEngine {
    private let directory: URL
    private let report: (String) -> Void
    private let clock: () -> TimeInterval
    private(set) var running = false
    private var stopRequested = false
    private var lastStatus: V4Wire.Status?
    private(set) var salvagedStatus: V4Wire.Status?
    private var packets = 0
    private var repeats = 0
    private var gaps = 0
    private var liveReconnects = 0
    private var timing: [String: UInt64] = [:]
    private var expectedRepetitions: Int?

    init(directory: URL, clock: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
         report: @escaping (String) -> Void) {
        self.directory = directory; self.clock = clock; self.report = report
    }
    func stop() { stopRequested = true }

    private var now: TimeInterval { clock() }
    private var nanos: UInt64 { UInt64(now * 1_000_000_000) }
    private func pause(_ seconds: Double = 0.1) async throws {
        try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
    }
    private func prefix() -> String { TrialAnnotation.newPrefix() }
    private func reset() throws {
        try requireV4(!running, "A recording operation is already active")
        running = true; stopRequested = false; lastStatus = nil; salvagedStatus = nil
        packets = 0; repeats = 0; gaps = 0; liveReconnects = 0; timing = [:]; expectedRepetitions = nil
    }
    private func observe(_ link: V4Link, session: UInt64? = nil) async throws -> V4Wire.Status {
        try requireV4(link.connected && !link.overflowed, "BLE disconnected or notification queue overflow")
        let status = try await link.status()
        lastStatus = status
        try status.checkSource(session: session)
        try requireV4(status.peer_mtu >= 46, "Negotiated MTU too small for v4 FIFO")
        return status
    }
    private func offset(_ command: UInt8, _ store: V4CaptureStore, _ link: V4Link) async throws {
        try await link.writeControl(V4Wire.offsetCommand(command, session: store.session,
                                                         offset: store.acknowledged))
    }
    private func ingest(_ packet: Data, _ store: V4CaptureStore) throws {
        packets += 1
        switch try store.accept(V4Wire.Fragment(packet)) {
        case .appended: break
        case .duplicate: repeats += 1
        case .gap: gaps += 1
        }
        if packets % 128 == 0 { report("Receiving · " + String(store.received) + " bytes") }
    }
    private func quiet(_ store: V4CaptureStore, _ link: V4Link) async throws {
        try await link.unsubscribe()
        while let packet = try await link.nextPacket(wait: 0) { try ingest(packet, store) }
        try requireV4(!link.overflowed, "Notification queue overflow")
        _ = try store.checkpoint()
    }
    private func retainedLowerBound(_ status: V4Wire.Status, offset: UInt64) throws {
        try requireV4(max(status.oldest, status.acknowledged) <= offset,
                      "Original FIFO no longer covers durable offset")
    }
    private func retained(_ status: V4Wire.Status, _ store: V4CaptureStore) throws {
        try retainedLowerBound(status, offset: store.acknowledged)
        try requireV4(store.acknowledged <= status.produced, "Durable offset exceeds stopped source")
    }

    // Only recovery needs advertised upper-bound coverage before using a
    // checkpoint. Live DATA may lead firmware's 200 ms STATUS snapshot.
    private func retainedAfterStatusRefresh(_ initial: V4Wire.Status, offset: UInt64,
                                            _ link: V4Link) async throws -> V4Wire.Status {
        var s = initial
        for attempt in 0...10 {
            try retainedLowerBound(s, offset: offset)
            if offset <= s.produced { return s }
            guard s.mode == 1 && attempt < 10 else {
                throw V4Error.invalid("Sensor STATUS did not reach durable offset; original files retained")
            }
            try await pause()
            s = try await observe(link, session: initial.session)
        }
        throw V4Error.invalid("Sensor STATUS did not reach durable offset; original files retained")
    }

    private func liveCheckpoint(_ store: V4CaptureStore, _ link: V4Link,
                                reconnecting: Bool = false) async throws {
        try await quiet(store, link)
        var s = try await observe(link, session: store.session)
        try retainedLowerBound(s, offset: store.acknowledged)
        if reconnecting {
            s = try await retainedAfterStatusRefresh(s, offset: store.acknowledged, link)
        }
        try requireV4(s.mode == 1, "Unexpected source mode during recording")
        // Like Android, ACK the durable contiguous DATA directly: firmware
        // validates the session and offset against its actual cache, not STATUS.
        // Confirm publication of that ACK before issuing RESUME.
        try await offset(65, store, link)
        let deadline = now + 3
        for attempt in 0...30 {
            s = try await observe(link, session: store.session)
            try requireV4(s.mode == 1 && max(s.oldest, s.acknowledged) <= store.acknowledged,
                          "Live ACK diverged")
            if s.acknowledged == store.acknowledged { break }
            if now >= deadline || attempt == 30 { break }
            try await pause()
        }
        try requireV4(s.acknowledged == store.acknowledged, "Live ACK did not settle; recover original")
        if !stopRequested {
            try await link.subscribe()
            try await offset(82, store, link)
        }
    }

    // Recover a delayed or interrupted live notification stream without
    // starting a new source. Only transport loss/overflow/stall enters here;
    // integrity failures from ingest/checkpoint remain terminal failures.
    private func resumeLive(_ store: V4CaptureStore, _ link: V4Link) async throws {
        report("Reconnecting · retaining original recording")
        _ = try store.checkpoint()
        try await link.reconnectForCapture()
        // Revalidate retained coverage on reattachment before ACK/replay.
        try await liveCheckpoint(store,link,reconnecting:true)
        liveReconnects += 1
        report("Receiving · " + String(store.received) + " bytes")
    }

    private struct Terminal: Encodable {
        let integrity: String
        let session: UInt64
        let last_status: V4Wire.Status?
        let error: String?
        let received_packets, duplicate_packets, gap_events, reconnections: Int
        let finished_utc: String
        let sensor_temperature: V4Temperature?
        let temperature_warning, recovered_from_prefix: String?
        let host_capture_timing: [String: UInt64]
        let expected_repetitions_at_capture: Int?
    }

    private func result(_ store: V4CaptureStore, error: String?, recoveredFrom: String?,
                        temperature: V4Temperature? = nil, warning: String? = nil) throws {
        let url = store.url(".result.json")
        try requireV4(!FileManager.default.fileExists(atPath: url.path), "Never overwrite terminal result")
        if error == nil {
            guard let status = lastStatus else { throw V4Error.invalid("Missing terminal status") }
            try store.validateFinal(status)
        }
        try writeDurableJSON(Terminal(integrity: error == nil ? "PASS" : "FAIL", session: store.session,
            last_status: lastStatus, error: error, received_packets: packets, duplicate_packets: repeats,
            gap_events: gaps, reconnections: liveReconnects + (recoveredFrom == nil ? 0 : 1),
            finished_utc: ISO8601DateFormatter().string(from: Date()), sensor_temperature: temperature,
            temperature_warning: warning, recovered_from_prefix: recoveredFrom, host_capture_timing: timing,
            expected_repetitions_at_capture: expectedRepetitions), to: url)
    }

    private func finalResult(_ store: V4CaptureStore, _ link: V4Link, recoveredFrom: String?) async throws {
        timing["terminal_ack_confirmed_ns"] = nanos
        var temperature: V4Temperature?
        var warning: String?
        do {
            if let raw = try await link.temperature() { temperature = try V4Temperature(raw, session: store.session) }
            else { warning = "Temperature unavailable" }
        } catch { warning = error.localizedDescription }
        try result(store, error: nil, recoveredFrom: recoveredFrom, temperature: temperature, warning: warning)
        report("Saved · CRC and ACK verified")
    }

    // Only release the final source cache after the entire stopped stream CRC
    // already matches. Do not ACK an incomplete stopped replay.
    private func stopAndReplay(_ store: V4CaptureStore, _ link: V4Link, status initial: V4Wire.Status) async throws {
        var s = initial
        try retainedLowerBound(s, offset: store.acknowledged)
        // Stop promptly; the frozen source, not a live upper bound, owns the tail.
        if s.mode == 1 {
            timing["stop_command_ns"] = nanos
            try await link.writeControl(Data([88]))
            let deadline = now + 4
            for attempt in 0...40 {
                s = try await observe(link, session: store.session)
                try retainedLowerBound(s, offset: store.acknowledged)
                if [2, 5].contains(s.mode) && s.produced >= store.acknowledged { break }
                if now >= deadline || attempt == 40 { break }
                try await pause()
            }
        }
        try requireV4(s.mode == 2 || s.mode == 5, "STOP not confirmed")
        try retained(s, store)
        let target = s.produced
        try requireV4(target > 0, "Empty source capture")
        for _ in 0..<5 {
            try retained(s, store)
            try requireV4(s.produced == target, "Stopped source changed")
            if store.received < target {
                try requireV4(s.mode == 2, "Already ACKed source is locally incomplete")
                report("Recovering stopped FIFO · " + String(store.received) + "/" + String(target))
                try await link.subscribe()
                try await offset(82, store, link)
                let deadline = now + 25
                while store.received < target && now < deadline {
                    guard let packet = try await link.nextPacket(wait: 1.5) else { break }
                    try ingest(packet, store)
                }
                try await quiet(store, link)
                s = try await observe(link, session: store.session)
                try requireV4(s.produced == target, "Stopped source changed")
            }
            if store.acknowledged == target {
                try requireV4(store.crc32 == s.crc32, "Whole-source CRC mismatch; final ACK withheld")
                if s.mode != 5 { try await offset(65, store, link) }
                let deadline = now + 3
                repeat {
                    s = try await observe(link, session: store.session)
                    if s.mode == 5 { try store.validateFinal(s); return }
                    try await pause(0.15)
                } while now < deadline
                throw V4Error.invalid("Final ACK did not settle")
            }
        }
        throw V4Error.invalid("Stopped FIFO replay incomplete")
    }

    // Never issue a new START while a recoverable source or unfinished local
    // checkpoint exists for the currently observed session.
    private func recoveryCandidate(_ status: V4Wire.Status, includeLiveAhead: Bool = false) throws -> (String, UInt64)? {
        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: true)
        var candidates: [(String, UInt64)] = []
        let files = try fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        for file in files where file.lastPathComponent.hasSuffix(".state.json") {
            let p = String(file.lastPathComponent.dropLast(".state.json".count))
            guard let cp = try? JSONDecoder().decode(V4CaptureStore.Checkpoint.self, from: Data(contentsOf: file)),
                  cp.session == status.session, cp.version == 4 else { continue }
            let resultURL = V4CaptureStore.url(directory, p, ".result.json")
            if fm.fileExists(atPath: resultURL.path) {
                let result = try JSONDecoder().decode(V4CaptureStore.Result.self, from: Data(contentsOf: resultURL))
                if result.integrity == "PASS" { return nil }
                try requireV4(result.integrity == "FAIL" || result.integrity == "PARTIAL", "Unknown result integrity")
            }
            if cp.acked_offset >= max(status.oldest, status.acknowledged) &&
               (cp.acked_offset <= status.produced || (includeLiveAhead && status.mode == 1)) {
                candidates.append((p, cp.acked_offset))
            }
        }
        return candidates.sorted { $0.1 > $1.1 }.first
    }

    private func recoverableCandidate(_ initial: V4Wire.Status, _ link: V4Link) async throws -> (String, UInt64)? {
        guard let candidate = try recoveryCandidate(initial, includeLiveAhead: true) else { return nil }
        if candidate.1 > initial.produced {
            _ = try await retainedAfterStatusRefresh(initial, offset: candidate.1, link)
        }
        return candidate
    }

    // Mode 4 means source loss is irreversible, not that all retained bytes
    // are unreadable. Preserve the original local prefix and collect any
    // frozen tail without ACK, START, or discard. Older firmware can refuse
    // R after overflow; still save a truthful partial record and status.
    private func salvageLost(_ link: V4Link, initial: V4Wire.Status) async throws {
        try requireV4(initial.mode == 4 && initial.session != 0 && initial.dropped_bytes > 0,
                      "Not a terminal-invalid source eligible for salvage")
        let p = prefix() + "-salvage"
        let store: V4CaptureStore
        var original: String?
        if let candidate = try? recoveryCandidate(initial) {
            let fm = FileManager.default
            do {
                for suffix in [".fifo.bin",".anchors.jsonl",".state.json"] {
                    try fm.copyItem(at:V4CaptureStore.url(directory,candidate.0,suffix),
                                    to:V4CaptureStore.url(directory,p,suffix))
                }
                store = try V4CaptureStore(directory:directory,prefix:p,session:initial.session,resume:true)
                original = candidate.0
            } catch {
                // Never overwrite or delete the source candidate. If its
                // checkpoint cannot be verified, recover the retained suffix.
                for suffix in [".fifo.bin",".anchors.jsonl",".state.json"] {
                    try? fm.removeItem(at:V4CaptureStore.url(directory,p,suffix))
                }
                store = try V4CaptureStore(directory:directory,prefix:p,session:initial.session,salvageStart:initial.oldest)
            }
        } else {
            store = try V4CaptureStore(directory:directory,prefix:p,session:initial.session,salvageStart:initial.oldest)
        }
        // Persist absolute origin before receiving any suffix bytes, so an
        // interrupted salvage remains interpretable after a process crash.
        try writeDurableJSON(LostOrigin(session:initial.session,raw_start_offset:store.baseOffset,
            retained_end_offset:initial.produced,last_status:initial,recovered_from_prefix:original),
            to:store.url(".salvage.json"))
        var warning: String?
        var final = initial
        do {
            if let original, let annotation = try TrialAnnotation.read(directory,original) {
                var draft = annotation.details.draft; draft.useRepOne = false
                try TrialAnnotation.write(directory,p,draft,kind:annotation.capture_kind)
            }
            report("Recovering retained partial source")
            // Never release terminal-invalid retained bytes. R alone requests
            // replay from the durable prefix or the first retained record.
            for _ in 0..<5 {
                if store.received >= initial.produced { break }
                try await link.subscribe()
                try await link.writeControl(V4Wire.offsetCommand(82,session:initial.session,offset:store.received))
                let before = store.received
                let deadline = now + 25
                while store.received < initial.produced && now < deadline {
                    guard let packet = try await link.nextPacket(wait:1.5) else { break }
                    let fragment = try V4Wire.Fragment(packet)
                    try requireV4(fragment.offset <= initial.produced &&
                                  UInt64(fragment.raw.count) <= initial.produced - fragment.offset,
                                  "Replay exceeds frozen source")
                    try ingest(packet,store)
                }
                try await link.unsubscribe()
                _ = try store.checkpoint()
                final = try await link.status()
                try requireV4(final.mode == 4 && final.session == initial.session &&
                              final.produced == initial.produced && final.oldest == initial.oldest &&
                              final.acknowledged == initial.acknowledged && final.crc32 == initial.crc32,
                              "Invalid source changed during salvage")
                if store.received == before { break }
            }
            if store.received != initial.produced {
                warning = "Retained replay incomplete or unsupported by installed firmware"
            }
        } catch { warning = error.localizedDescription }
        try? await link.unsubscribe()
        // Even if a read fails, preserve the bytes written so far and never
        // promote the recording or release the sensor's cache.
        _ = try store.checkpoint()
        let wholePrefixCRC = store.baseOffset == 0 && store.received == initial.produced &&
                            store.crc32 == initial.crc32 && warning == nil
        let result = LostEvidence(integrity:"PARTIAL",session:initial.session,last_status:initial,
            error:warning ?? "Source lost samples; recovered bytes are incomplete recording evidence",
            raw_start_offset:store.baseOffset,raw_end_offset:store.received,
            retained_end_offset:initial.produced,local_crc32:store.crc32,
            retained_prefix_crc_matches:wholePrefixCRC,recovered_from_prefix:original)
        try writeDurableJSON(result,to:store.url(".result.json"))
        lastStatus = initial
        salvagedStatus = initial
        throw V4Error.invalid("Partial evidence saved · " + String(store.received-store.baseOffset) +
                              " bytes. Source loss cannot be certified complete")
    }

    private struct LostOrigin: Encodable {
        let session, raw_start_offset, retained_end_offset: UInt64
        let last_status: V4Wire.Status
        let recovered_from_prefix: String?
    }

    private struct LostEvidence: Encodable {
        let integrity: String
        let session: UInt64
        let last_status: V4Wire.Status
        let error: String
        let raw_start_offset, raw_end_offset, retained_end_offset: UInt64
        let local_crc32: UInt32
        let retained_prefix_crc_matches: Bool
        let recovered_from_prefix: String?
    }

    func resetInvalid(_ link: V4Link, expected: V4Wire.Status) async throws {
        try requireV4(!running, "Capture operation already running")
        running = true
        defer { running = false }
        let current = try await link.status()
        try requireV4(salvagedStatus?.session == expected.session && salvagedStatus?.produced == expected.produced &&
                      expected.mode == 4 && current.mode == 4 && current.session == expected.session &&
                      current.produced == expected.produced && current.crc32 == expected.crc32 &&
                      current.oldest == expected.oldest && current.acknowledged == expected.acknowledged &&
                      current.dropped_bytes > 0 && current.dropped_bytes == expected.dropped_bytes,
                      "Invalid session changed; reset refused")
        try await link.unsubscribe()
        try await link.writeControl(V4Wire.offsetCommand(68,session:current.session,offset:current.produced))
        let deadline = now + 5
        repeat {
            let after = try await link.status()
            if after.mode == 0 && after.session == 0 { salvagedStatus = nil; return }
            try requireV4(after.mode == 4 && after.session == current.session,"Unexpected source after reset")
            try await pause()
        } while now < deadline
        throw V4Error.invalid("Sensor reset not confirmed")
    }

    func hasRecoverableCheckpoint(_ link: V4Link) async throws -> Bool {
        try requireV4(!running, "Capture operation already running")
        let status = try await link.status()
        if status.mode == 4 { return true }
        try status.checkSource()
        return try await recoverableCandidate(status, link) != nil
    }

    // Read-only reconciliation. A user can clear an interrupted UI state once
    // the source is idle/finalized and has no recoverable local checkpoint.
    func readyForNewCapture(_ link: V4Link) async throws -> Bool {
        try requireV4(!running, "Capture operation already running")
        let status = try await link.status()
        if status.mode == 4 { return false }
        try status.checkSource()
        guard status.mode == 0 || status.mode == 5 else { return false }
        return try recoveryCandidate(status) == nil
    }

    func record(_ link: V4Link, seconds: TimeInterval? = nil, prefix requestedPrefix: String? = nil,
                expectedRepetitions: Int? = nil) async throws {
        try reset()
        self.expectedRepetitions = expectedRepetitions
        defer { running = false }
        var writer: V4CaptureStore?
        do {
            let idle = try await observe(link)
            try requireV4(idle.mode == 0 || idle.mode == 5, "Existing sensor capture: use Recover, not Start")
            try requireV4(try recoveryCandidate(idle) == nil, "Original local checkpoint needs recovery")
            if let seconds { try requireV4(seconds.isFinite && seconds > 0, "Invalid recording duration") }
            try await link.subscribe()
            try requireV4(!stopRequested, "Recording cancelled before sensor START")
            timing["start_command_ns"] = nanos
            try await link.writeControl(Data([83]))
            let deadline = now + 7
            var started: V4Wire.Status?
            repeat {
                let current = try await observe(link)
                if current.mode == 1 && current.session != idle.session { started = current; break }
                try await pause(0.2)
            } while now < deadline
            guard let started else { throw V4Error.invalid("START not confirmed; do not issue another START") }
            timing["start_confirmed_ns"] = nanos
            let store = try V4CaptureStore(directory: directory, prefix: requestedPrefix ?? prefix(), session: started.session)
            writer = store
            try await offset(65, store, link)
            try await offset(82, store, link)
            let start = now
            var nextCheckpoint = start + 8
            var lastPacket = start
            var previousResumeOffset: UInt64?
            var stagnantResumes = 0
            func reconnect() async throws {
                if previousResumeOffset == store.received { stagnantResumes += 1 }
                else { stagnantResumes = 0 }
                previousResumeOffset = store.received
                try requireV4(stagnantResumes < 3, "Repeated reconnect without source progress; recover original")
                try await resumeLive(store,link)
                nextCheckpoint = now + 8; lastPacket = now
            }
            report("Recording")
            while !stopRequested && (seconds == nil || now - start < seconds!) {
                if !link.connected || link.overflowed {
                    try await reconnect()
                    continue
                }
                if now >= nextCheckpoint {
                    do { try await liveCheckpoint(store, link) }
                    catch {
                        guard !link.connected || link.overflowed else { throw error }
                        try await reconnect()
                    }
                    nextCheckpoint = now + 8; lastPacket = now
                }
                if stopRequested { break }
                let packet: Data?
                do { packet = try await link.nextPacket(wait: 1) }
                catch {
                    guard !link.connected || link.overflowed else { throw error }
                    try await reconnect()
                    continue
                }
                if let packet {
                    try ingest(packet, store); lastPacket = now
                } else if now - lastPacket > 12 {
                    try await reconnect()
                }
            }
            report("Stopping and verifying")
            try await quiet(store, link)
            let s = try await observe(link, session: store.session)
            try await stopAndReplay(store, link, status: s)
            try await finalResult(store, link, recoveredFrom: nil)
        } catch {
            if let store = writer {
                // Preserve the last successful durable checkpoint, not a possibly
                // corrupted in-flight write. No ACK after a capture failure.
                if link.connected && !link.overflowed,
                   let status = try? await link.status(), status.session == store.session, status.mode == 1 {
                    try? await link.writeControl(Data([88]))
                }
                try? result(store, error: error.localizedDescription, recoveredFrom: nil)
            }
            try? await link.unsubscribe()
            // If terminal loss was observed during this recording, salvage
            // before returning to the user; no automatic discard.
            if let store = writer, link.connected, !link.overflowed,
               let status = try? await link.status(), status.mode == 4,
               status.session == store.session {
                try await salvageLost(link,initial:status)
            }
            throw error
        }
    }

    // Explicit stop-and-recover, like Android. Clone the durable checkpoint
    // so the original failed/partial recording is never modified.
    func recover(_ link: V4Link) async throws {
        try reset()
        defer { running = false }
        var writer: V4CaptureStore?
        var original: String?
        do {
            let rawStatus = try await link.status()
            if rawStatus.mode == 4 { try await salvageLost(link,initial:rawStatus); return }
            let initial = try await observe(link)
            try requireV4([1, 2, 5].contains(initial.mode) && initial.session != 0, "No retained original session")
            let candidate = try await recoverableCandidate(initial, link)
            try requireV4(candidate != nil || (initial.mode == 2 && initial.oldest == 0 &&
                          initial.acknowledged == 0 && initial.produced > 0), "No matching durable checkpoint")
            let p = prefix() + "-recovery"
            let store: V4CaptureStore
            if let candidate {
                original = candidate.0
                for suffix in [".fifo.bin", ".anchors.jsonl", ".state.json"] {
                    try FileManager.default.copyItem(at: V4CaptureStore.url(directory, candidate.0, suffix),
                                                     to: V4CaptureStore.url(directory, p, suffix))
                }
                store = try V4CaptureStore(directory: directory, prefix: p, session: initial.session, resume: true)
                if let annotation = try TrialAnnotation.read(directory, candidate.0) {
                    var recoveredDraft = annotation.details.draft
                    recoveredDraft.useRepOne = false // Recovery is M5-only; never fabricate reference evidence.
                    try TrialAnnotation.write(directory, p, recoveredDraft, kind: annotation.capture_kind)
                    expectedRepetitions = annotation.details.repetitions
                }
            } else {
                store = try V4CaptureStore(directory: directory, prefix: p, session: initial.session)
            }
            writer = store
            let current = try await observe(link, session: store.session)
            try await stopAndReplay(store, link, status: current)
            try await finalResult(store, link, recoveredFrom: original)
        } catch {
            try? await link.unsubscribe()
            if let store = writer { try? result(store, error: error.localizedDescription, recoveredFrom: original) }
            throw error
        }
    }
}