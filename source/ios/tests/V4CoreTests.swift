import Foundation

@main
struct V4CoreTests {
    static func main() throws {
        func le(_ value: UInt64, _ width: Int) -> [UInt8] {
            (0..<width).map { UInt8(truncatingIfNeeded: value >> (8 * $0)) }
        }
        func fragment(_ sid: UInt64, _ offset: UInt64, _ start: UInt64, _ raw: Data) throws -> V4Wire.Fragment {
            var p = le(sid, 8) + le(offset, 8) + le(start, 8)
            for v: UInt64 in [1, 2, 3, 4] { p += le(v, 4) }
            p += le(UInt64(raw.count), 2) + [UInt8](raw)
            return try V4Wire.Fragment(Data(p))
        }
        func expectFailure(_ f: () throws -> Void) throws {
            do { try f() } catch { return }
            throw V4Error.invalid("Expected rejection")
        }
        let threshold = CaptureStorage.warningThreshold
        precondition(CaptureStorage.warning(availableBytes: nil) == nil)
        precondition(CaptureStorage.warning(availableBytes: threshold) == nil)
        precondition(CaptureStorage.warning(availableBytes: threshold - 1) != nil)
        precondition(CaptureStorage.warning(availableBytes: 0) != nil)
        let native = NSError(domain:"CBATTErrorDomain",code:17,userInfo:[NSLocalizedDescriptionKey:"Resources are insufficient."])
        let diagnostic = V4Error.bluetooth(native,operation:"notify DATA").localizedDescription
        precondition(diagnostic.contains("notify DATA") && diagnostic.contains("Resources are insufficient.") && diagnostic.contains("CBATTErrorDomain 17"))
        var crc = SourceCRC32()
        crc.update(Data("123456789".utf8))
        precondition(crc.value == 0xcbf43926)
        let sid: UInt64 = 0xfedcba9876543210
        let frame = Data([0x8c] + Array(repeating: 0, count: 12))
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: dir) }
        var writer: V4CaptureStore? = try V4CaptureStore(directory: dir, prefix: "trial", session: sid)
        let first = try fragment(sid, 0, 0, frame)
        let gap = try fragment(sid, 26, 26, frame)
        try requireV4(try writer!.accept(first) == .appended, "Expected append")
        try requireV4(try writer!.accept(first) == .duplicate, "Expected duplicate")
        try requireV4(try writer!.accept(gap) == .gap, "Expected gap")
        try requireV4(try writer!.checkpoint() == 13, "Expected durable offset")
        try expectFailure { _ = try writer!.accept(fragment(sid, 0, 0, Data(repeating: 1, count: 13))) }
        writer = nil
        writer = try V4CaptureStore(directory: dir, prefix: "trial", session: sid, resume: true)
        precondition(writer!.acknowledged == 13)
        try requireV4(try writer!.accept(fragment(sid, 13, 13, frame)) == .appended, "Expected append")
        try requireV4(try writer!.checkpoint() == 26, "Expected durable offset")
        let command = try V4Wire.offsetCommand(65, session: sid, offset: 26)
        precondition(command == Data([65] + le(sid, 8) + le(26, 8)))
        let cp = try JSONDecoder().decode(V4CaptureStore.Checkpoint.self, from: Data(contentsOf: writer!.url(".state.json")))
        precondition(cp.session == sid)
        try expectFailure { _ = try V4Wire.Fragment(Data(repeating: 0, count: 42)) }
        print("v4 wire, replay, CRC, durable recovery tests PASS")
    }
}