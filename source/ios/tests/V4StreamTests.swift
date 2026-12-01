import Foundation

// Virtual clock, 800 Hz x 13-byte frames, immutable 32-frame FIFO records,
// 185-byte ATT MTU and a separately published 200 ms STATUS. No BLE hardware.
@MainActor final class StreamLink: V4Link {
    let sid: UInt64 = 0xfedcba9876500001
    let block = 416, capacity = 2 * 1024 * 1024, payload = 140
    let directory: URL
    let injectLoss: Bool
    var connected = true, overflowed = false, subscribed = false
    var mode: UInt8 = 0
    var session: UInt64 = 0
    var ms = 0, nextBlock = 40, nextPublish = 190
    var produced = Data(), crc = SourceCRC32()
    var acknowledged = 0, cursor = 0, sending = false
    var published: V4Wire.Status?
    var startCount = 0, stopCount = 0, finalAcks = 0
    var liveAcks = 0, aheadAcks = 0, maxUnacked = 0, reconnects = 0
    var omitted = false, interrupted = false
    var stopAt: Int?
    init(_ directory: URL, injectLoss: Bool = false) {
        self.directory = directory; self.injectLoss = injectLoss
    }
    func le(_ n: UInt64,_ count: Int) -> [UInt8] {
        (0..<count).map { UInt8(truncatingIfNeeded: n >> ($0*8)) }
    }
    var oldest: Int { acknowledged == produced.count ? acknowledged : acknowledged / block * block }
    func snapshot() throws -> V4Wire.Status {
        var b: [UInt8] = [4,mode] + le(800,2)
        for n in [session, UInt64(oldest), UInt64(produced.count), UInt64(acknowledged)] { b += le(n,8) }
        b += le(UInt64(crc.value),4)
        b += le(mode == 4 ? UInt64(block) : 0,4)
        for _ in 0..<4 { b += le(0,4) }
        b += le(185,2) + le(UInt64((produced.count-oldest+block-1)/block),2)
        return try V4Wire.Status(Data(b))
    }
    func advance(_ dt: Int) throws {
        for _ in 0..<dt {
            ms += 1
            if mode == 1 && ms >= nextBlock {
                nextBlock += 40
                if produced.count - oldest + block > capacity { mode = 4 }
                else {
                    let first = produced.count/13
                    var bytes = Data()
                    for frame in first..<(first+32) {
                        bytes.append(0x8c)
                        for i in 0..<12 { bytes.append(UInt8(truncatingIfNeeded: frame*17+i*31)) }
                    }
                    produced.append(bytes); crc.update(bytes)
                    maxUnacked = max(maxUnacked, produced.count-oldest)
                }
            }
            if mode == 1, let stopAt, ms >= stopAt { mode = 2 }
            if ms >= nextPublish {
                published = try snapshot(); nextPublish += 200
            }
        }
    }
    func status() async throws -> V4Wire.Status {
        try advance(20)
        if let published { return published }
        return try snapshot()
    }
    func subscribe() async throws { subscribed = true }
    func unsubscribe() async throws { subscribed = false; sending = false }
    func temperature() async throws -> Data? { nil }
    func reconnectForCapture() async throws {
        reconnects += 1
        try advance(5000)
        connected = true; subscribed = false; sending = false
    }
    func writeControl(_ data: Data) async throws {
        let b = Array(data)
        switch b[0] {
        case 83:
            try requireV4(mode == 0, "START outside idle")
            session = sid; mode = 1; startCount += 1; nextBlock = ms+40
        case 88:
            stopCount += 1; if mode == 1 { stopAt = nextBlock }
        case 65:
            let offset = Int(V4Wire.uint(b,9,8))
            try requireV4(V4Wire.uint(b,1,8) == session && mode != 4 && offset >= acknowledged &&
                          offset <= produced.count, "ACK outside actual cache")
            // Confirm the real on-disk checkpoint and exact byte prefix at every ACK.
            let stateURL = V4CaptureStore.url(directory,"stream",".state.json")
            let cp = try JSONDecoder().decode(V4CaptureStore.Checkpoint.self,from:Data(contentsOf:stateURL))
            let raw = try Data(contentsOf:V4CaptureStore.url(directory,"stream",".fifo.bin"))
            try requireV4(cp.session == session && cp.acked_offset == offset &&
                          raw == produced.prefix(offset), "ACK without exact durable prefix")
            if mode == 1 && offset > acknowledged {
                liveAcks += 1
                if offset > Int(published?.produced ?? 0) { aheadAcks += 1 }
            }
            acknowledged = offset
            if mode == 2 && offset == produced.count { mode = 5; finalAcks += 1 }
        case 82:
            let offset = Int(V4Wire.uint(b,9,8))
            try requireV4(subscribed && V4Wire.uint(b,1,8) == session &&
                          offset >= oldest && offset <= produced.count && mode != 4, "Bad RESUME")
            cursor = offset; sending = true
        default: throw V4Error.invalid("Unexpected control")
        }
    }
    func nextPacket(wait: TimeInterval) async throws -> Data? {
        guard connected && subscribed && sending else {
            if wait > 0 { try advance(Int(wait*1000)) }
            return nil
        }
        if injectLoss && !interrupted && ms >= 110_000 && mode == 1 {
            interrupted = true; connected = false; sending = false; subscribed = false
            return nil
        }
        if cursor == produced.count && wait > 0 {
            try advance(mode == 1 ? min(Int(wait*1000),max(1,nextBlock-ms)) : Int(wait*1000))
        }
        guard cursor < produced.count else { return nil }
        let start = cursor / block * block
        let end = min(start+block,cursor+payload,produced.count)
        // Omit one notification; replay must recover it from the original offset.
        if injectLoss && !omitted && cursor >= 28_000 * 104 / 10 {
            omitted = true; cursor = end
            return try await nextPacket(wait:wait)
        }
        let time = UInt64(start/block*40_000+40_000)
        var header = le(session,8) + le(UInt64(cursor),8) + le(UInt64(start),8)
        header += le(time,4) + le((time/39)&0xffffff,4) + le(time-200,4) + le(time,4)
        header += le(UInt64(end-cursor),2)
        let packet = Data(header) + produced.subdata(in:cursor..<end)
        cursor = end
        try advance(1)
        return packet
    }
}

@main struct StreamTests {
    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath:CommandLine.arguments[1])
        for (name,seconds,faults) in [("clean",240.0,false),("interrupted",240.0,true)] {
            let directory = root.appendingPathComponent(name)
            let link = StreamLink(directory,injectLoss:faults)
            let engine = V4CaptureEngine(directory:directory,clock:{ Double(link.ms)/1000 }) { _ in }
            try await engine.record(link,seconds:seconds,prefix:"stream")
            let raw = try Data(contentsOf:V4CaptureStore.url(directory,"stream",".fifo.bin"))
            let result = try JSONDecoder().decode(V4CaptureStore.Result.self,
                          from:Data(contentsOf:V4CaptureStore.url(directory,"stream",".result.json")))
            try requireV4(raw == link.produced && raw.count > link.capacity &&
                          link.maxUnacked < link.capacity && result.integrity == "PASS" &&
                          link.startCount == 1 && link.stopCount == 1 && link.finalAcks == 1 &&
                          link.liveAcks >= 20 && link.aheadAcks > 0 && link.mode == 5,
                          "Synthetic stream acceptance failed")
            try requireV4(!faults || (link.omitted && link.interrupted && link.reconnects == 1),
                          "Fault injection did not occur")
            try link.produced.write(to:directory.appendingPathComponent("expected.bin"))
            print("\(name): PASS bytes=\(raw.count) frames=\(raw.count/13) live_ACKs=\(link.liveAcks) ahead_of_STATUS=\(link.aheadAcks) max_retained=\(link.maxUnacked) reconnects=\(link.reconnects) CRC=\(link.crc.value)")
        }
    }
}
