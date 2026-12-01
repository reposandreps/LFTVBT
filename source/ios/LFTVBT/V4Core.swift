import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

// Same wire layout as Android WireProtocols.kt and desktop v4_recovery.py.
enum V4Error: Error, LocalizedError {
    case invalid(String)
    var errorDescription: String? { switch self { case .invalid(let message): return message } }

    // The result sidecar stores localizedDescription; retain native ATT/CB error
    // identity and the operation here without changing receiver retry policy.
    static func bluetooth(_ error: Error, operation: String) -> V4Error {
        let native = error as NSError
        return .invalid("Bluetooth \(operation): \(native.localizedDescription) [\(native.domain) \(native.code)]")
    }
}

// Advisory only: actual file writes remain authoritative. A full drive may
// prevent even a short recording; an open-ended recording has no fixed size.
enum CaptureStorage {
    static let warningThreshold = 512 * 1024 * 1024
    static func warning(availableBytes: Int?) -> String? {
        guard let availableBytes, availableBytes < warningThreshold else { return nil }
        return "Low device storage (less than 512 MiB free). Free space before recording, especially video."
    }
    static func warning(directory: URL) -> String? {
        let attributes = try? FileManager.default.attributesOfFileSystem(forPath: directory.path)
        return warning(availableBytes: (attributes?[.systemFreeSize] as? NSNumber)?.intValue)
    }
}

func requireV4(_ condition: Bool, _ message: String) throws {
    guard condition else { throw V4Error.invalid(message) }
}

enum V4Wire {
    static let service = "137a4b00-42a6-44d6-987e-b310174d0001"
    static let data = "137a4b00-42a6-44d6-987e-b310174d0002"
    static let control = "137a4b00-42a6-44d6-987e-b310174d0003"
    static let status = "137a4b00-42a6-44d6-987e-b310174d0004"
    static let temperature = "137a4b00-42a6-44d6-987e-b310174d0006"

    static func uint(_ bytes: [UInt8], _ start: Int, _ count: Int) -> UInt64 {
        (0..<count).reduce(0) { $0 | (UInt64(bytes[start + $1]) << (8 * $1)) }
    }

    struct Status: Codable, Equatable {
        let version: UInt8
        let mode: UInt8
        let odr_hz: UInt16
        let session, oldest, produced, acknowledged: UInt64
        let crc32, dropped_bytes, bus_errors, notify_errors, replay_bytes, command_errors: UInt32
        let peer_mtu, retained_records: UInt16

        init(_ packet: Data) throws {
            try requireV4(packet.count == 64, "Expected 64-byte v4 STATUS")
            let b = [UInt8](packet)
            version = b[0]; mode = b[1]; odr_hz = UInt16(uint(b, 2, 2))
            session = uint(b, 4, 8); oldest = uint(b, 12, 8)
            produced = uint(b, 20, 8); acknowledged = uint(b, 28, 8)
            crc32 = UInt32(uint(b, 36, 4)); dropped_bytes = UInt32(uint(b, 40, 4))
            bus_errors = UInt32(uint(b, 44, 4)); notify_errors = UInt32(uint(b, 48, 4))
            replay_bytes = UInt32(uint(b, 52, 4)); command_errors = UInt32(uint(b, 56, 4))
            peer_mtu = UInt16(uint(b, 60, 2)); retained_records = UInt16(uint(b, 62, 2))
            try requireV4(version == 4 && (session != 0 || mode == 0 || mode == 3), "Invalid v4 version/session")
            try requireV4(oldest <= produced && acknowledged <= produced, "Invalid source counters")
        }

        func checkSource(session expected: UInt64? = nil) throws {
            try requireV4(expected == nil || expected == session, "Original sensor session lost")
            try requireV4(mode != 3 && mode != 4 && dropped_bytes == 0 && bus_errors == 0,
                          "Sensor reported unrecoverable source loss")
        }
    }

    struct Anchor: Codable, Equatable {
        let start: UInt64
        let fifo_end_us, tick24, clock_start_us, clock_end_us: UInt32
    }

    struct Fragment {
        let session, offset: UInt64
        let anchor: Anchor
        let raw: Data
        init(_ packet: Data) throws {
            try requireV4(packet.count > 42, "Short v4 fragment")
            let b = [UInt8](packet)
            session = uint(b, 0, 8); offset = uint(b, 8, 8)
            anchor = Anchor(start: uint(b, 16, 8), fifo_end_us: UInt32(uint(b, 24, 4)),
                            tick24: UInt32(uint(b, 28, 4)), clock_start_us: UInt32(uint(b, 32, 4)),
                            clock_end_us: UInt32(uint(b, 36, 4)))
            let n = uint(b, 40, 2)
            try requireV4(session != 0 && n == UInt64(packet.count - 42) &&
                          anchor.start <= offset && offset - anchor.start <= 65535 &&
                          anchor.tick24 <= 0xffffff && offset <= UInt64.max - n, "Invalid v4 fragment")
            raw = Data(packet.dropFirst(42))
        }
    }

    static func offsetCommand(_ command: UInt8, session: UInt64, offset: UInt64) throws -> Data {
        try requireV4((command == 65 || command == 82 || command == 68) && session != 0, "Invalid ACK/RESUME/DISCARD")
        var bytes = Data([command])
        for value in [session, offset] {
            for i in 0..<8 { bytes.append(UInt8(truncatingIfNeeded: value >> (i * 8))) }
        }
        return bytes
    }
}

struct SourceCRC32 {
    private static let table: [UInt32] = (0..<256).map { index in
        var c = UInt32(index)
        for _ in 0..<8 { c = (c >> 1) ^ ((c & 1) == 1 ? 0xedb88320 : 0) }
        return c
    }
    private var state: UInt32 = 0xffffffff
    var value: UInt32 { state ^ 0xffffffff }
    mutating func update(_ data: Data) {
        for byte in data { state = (state >> 8) ^ Self.table[Int((state ^ UInt32(byte)) & 255)] }
    }
}

func syncPath(_ url: URL) throws {
    let fd = open(url.path, O_RDONLY)
    guard fd >= 0 else { throw V4Error.invalid("Cannot open for durable sync: " + url.lastPathComponent) }
    defer { _ = close(fd) }
    try requireV4(fsync(fd) == 0, "Durable sync failed: " + url.lastPathComponent)
}

func writeDurableJSON<T: Encodable>(_ object: T, to url: URL) throws {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    #if os(iOS)
    try encoder.encode(object).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    #else
    try encoder.encode(object).write(to: url, options: .atomic)
    #endif
    try syncPath(url)
    try syncPath(url.deletingLastPathComponent())
}

// One serialized owner. Raw and anchors are source evidence; never ACK beyond
// the fsynced checkpoint, and never silently replace an existing sensor session.
final class V4CaptureStore {
    struct Checkpoint: Codable {
        let version: Int
        let session, acked_offset: UInt64
        let crc32: UInt32
    }
    struct Result: Codable {
        let integrity: String
        let session: UInt64
        let last_status: V4Wire.Status?
        let error: String?
    }
    enum Ingest { case appended, duplicate, gap }
    let directory: URL
    let prefix: String
    let session: UInt64
    // Nonzero only for isolated terminal-loss evidence. No normal checkpoint
    // or firmware ACK is written for an offset-only suffix.
    let baseOffset: UInt64
    private let salvageOnly: Bool
    private let raw: FileHandle
    private let anchorOut: FileHandle
    private var anchors: [UInt64: V4Wire.Anchor] = [:]
    private var checksum = SourceCRC32()
    private(set) var received: UInt64 = 0
    private(set) var acknowledged: UInt64 = 0
    private(set) var gapAt: UInt64?
    var crc32: UInt32 { checksum.value }

    static func url(_ directory: URL, _ prefix: String, _ suffix: String) -> URL {
        directory.appendingPathComponent(prefix + suffix)
    }
    func url(_ suffix: String) -> URL { Self.url(directory, prefix, suffix) }

    init(directory: URL, prefix: String, session: UInt64, resume: Bool = false,
         salvageStart: UInt64? = nil) throws {
        try requireV4(session != 0 && prefix.range(of: "^[A-Za-z0-9_-]{1,100}$", options: .regularExpression) != nil, "Invalid capture identity")
        try requireV4(!resume || salvageStart == nil, "Cannot resume a standalone salvage suffix")
        self.directory = directory; self.prefix = prefix; self.session = session
        baseOffset = salvageStart ?? 0; salvageOnly = salvageStart != nil
        received = baseOffset; acknowledged = baseOffset
        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: true)
        let rawURL = Self.url(directory, prefix, ".fifo.bin")
        let anchorURL = Self.url(directory, prefix, ".anchors.jsonl")
        let stateURL = Self.url(directory, prefix, ".state.json")
        let resultURL = Self.url(directory, prefix, ".result.json")
        try requireV4(!fm.fileExists(atPath: resultURL.path), "Terminal recording is immutable")
        if !resume {
            try requireV4([rawURL, anchorURL, stateURL].allSatisfy { !fm.fileExists(atPath: $0.path) }, "Capture prefix already exists")
            #if os(iOS)
            let attributes: [FileAttributeKey: Any]? = [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication]
            #else
            let attributes: [FileAttributeKey: Any]? = nil
            #endif
            try requireV4(fm.createFile(atPath: rawURL.path, contents: nil, attributes:attributes), "Cannot create FIFO")
            try requireV4(fm.createFile(atPath: anchorURL.path, contents: nil, attributes:attributes), "Cannot create anchors")
        }
        raw = try FileHandle(forUpdating: rawURL)
        anchorOut = try FileHandle(forUpdating: anchorURL)
        if resume {
            let cp = try JSONDecoder().decode(Checkpoint.self, from: Data(contentsOf: stateURL))
            try requireV4(cp.version == 4 && cp.session == session, "Checkpoint source mismatch")
            try requireV4(try raw.seekToEnd() >= cp.acked_offset, "Raw shorter than checkpoint")
            try raw.seek(toOffset: 0)
            var remaining = cp.acked_offset
            while remaining > 0 {
                let block = try raw.read(upToCount: Int(min(remaining, 65536))) ?? Data()
                try requireV4(!block.isEmpty, "Truncated durable prefix")
                checksum.update(block); remaining -= UInt64(block.count)
            }
            try requireV4(checksum.value == cp.crc32, "Checkpoint CRC mismatch")
            let lines = try Data(contentsOf: anchorURL).split(separator: 10)
            for line in lines {
                let a = try JSONDecoder().decode(V4Wire.Anchor.self, from: Data(line))
                if a.start < cp.acked_offset {
                    try requireV4(anchors[a.start] == nil, "Duplicate durable anchor")
                    anchors[a.start] = a
                }
            }
            try requireV4(cp.acked_offset == 0 || anchors[0] != nil, "Missing first durable anchor")
            // Verify the committed prefix before truncating an unacknowledged tail.
            try raw.truncate(atOffset: cp.acked_offset)
            try raw.seek(toOffset: cp.acked_offset)
            try anchorOut.truncate(atOffset: 0)
            try anchorOut.seek(toOffset: 0)
            for key in anchors.keys.sorted() {
                guard let a = anchors[key] else { throw V4Error.invalid("Missing anchor") }
                try appendAnchor(a)
            }
            received = cp.acked_offset; acknowledged = received
        }
        _ = try checkpoint()
    }

    private func appendAnchor(_ anchor: V4Wire.Anchor) throws {
        var line = try JSONEncoder().encode(anchor)
        line.append(10)
        try anchorOut.write(contentsOf: line)
    }

    func accept(_ fragment: V4Wire.Fragment) throws -> Ingest {
        try requireV4(fragment.session == session, "Wrong-session FIFO fragment")
        // A suffix begins at the firmware's oldest retained record boundary.
        try requireV4(fragment.offset >= baseOffset, "Fragment precedes retained suffix")
        if fragment.offset > received { gapAt = received; return .gap }
        let end = fragment.offset + UInt64(fragment.raw.count)
        let overlap = Int(min(end, received) - fragment.offset)
        if overlap > 0 {
            try raw.seek(toOffset: fragment.offset - baseOffset)
            let prior = try raw.read(upToCount: overlap)
            try requireV4(prior == Data(fragment.raw.prefix(overlap)), "Conflicting replay bytes")
        }
        if let old = anchors[fragment.anchor.start] {
            try requireV4(old == fragment.anchor, "Conflicting timing anchor")
        } else {
            try requireV4(fragment.anchor.start == received && overlap == 0, "Missing original block anchor")
        }
        if end <= received { try raw.seek(toOffset: received - baseOffset); return .duplicate }
        let tail = Data(fragment.raw.dropFirst(overlap))
        try raw.seek(toOffset: received - baseOffset)
        try raw.write(contentsOf: tail)
        checksum.update(tail)
        if anchors[fragment.anchor.start] == nil {
            try appendAnchor(fragment.anchor)
            anchors[fragment.anchor.start] = fragment.anchor
        }
        received = end
        if let gap = gapAt, received > gap { gapAt = nil }
        return .appended
    }

    @discardableResult func checkpoint() throws -> UInt64 {
        try raw.synchronize()
        try anchorOut.synchronize()
        if !salvageOnly {
            try writeDurableJSON(Checkpoint(version: 4, session: session, acked_offset: received,
                                            crc32: crc32), to: url(".state.json"))
        }
        acknowledged = received
        return acknowledged
    }

    func validateFinal(_ status: V4Wire.Status) throws {
        try requireV4(!salvageOnly, "Partial suffix can never be certified PASS")
        try status.checkSource(session: session)
        try requireV4(status.mode == 5 && received == acknowledged &&
                      status.produced == acknowledged && status.acknowledged == acknowledged &&
                      status.crc32 == crc32 && received > 0 && received % 13 == 0 &&
                      anchors[0] != nil, "Terminal CRC/ACK/source mismatch")
    }

    func finish(_ status: V4Wire.Status) throws {
        try validateFinal(status)
        try writeDurableJSON(Result(integrity: "PASS", session: session, last_status: status,
                                    error: nil), to: url(".result.json"))
    }

    deinit { try? raw.close(); try? anchorOut.close() }
}