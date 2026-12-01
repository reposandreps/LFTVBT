import Foundation
import AVFoundation
import CoreVideo
import CoreMedia

// Synthetic frames only: exercise the real MP4 writer and sidecar without
// opening any camera, accessing Photos, or involving a physical M5.
@main struct VideoWriterTests {
    static func frame(_ index: Int) throws -> CMSampleBuffer {
        var pixel: CVPixelBuffer?
        let rc = CVPixelBufferCreate(kCFAllocatorDefault,128,96,kCVPixelFormatType_32BGRA,
            [kCVPixelBufferIOSurfacePropertiesKey:[:]] as CFDictionary,&pixel)
        guard rc == kCVReturnSuccess, let pixel else { throw V4Error.invalid("Fixture pixel buffer") }
        CVPixelBufferLockBaseAddress(pixel,[])
        if let base = CVPixelBufferGetBaseAddress(pixel) {
            memset(base,Int32(index),CVPixelBufferGetDataSize(pixel))
        }
        CVPixelBufferUnlockBaseAddress(pixel,[])
        var format: CMVideoFormatDescription?
        let fr = CMVideoFormatDescriptionCreateForImageBuffer(allocator:kCFAllocatorDefault,imageBuffer:pixel,formatDescriptionOut:&format)
        guard fr == noErr, let format else { throw V4Error.invalid("Fixture video format") }
        var timing = CMSampleTimingInfo(duration:CMTime(value:1,timescale:60),
            presentationTimeStamp:CMTime(value:Int64(index),timescale:60),decodeTimeStamp:.invalid)
        var sample: CMSampleBuffer?
        let sr = CMSampleBufferCreateReadyWithImageBuffer(allocator:kCFAllocatorDefault,imageBuffer:pixel,
            formatDescription:format,sampleTiming:&timing,sampleBufferOut:&sample)
        guard sr == noErr, let sample else { throw V4Error.invalid("Fixture sample") }
        return sample
    }
    static func finish(_ writer:VideoWriter, interrupted:Bool = false) async -> (Bool,String) {
        await withCheckedContinuation { c in writer.finish(interrupted:interrupted) { ok,msg in c.resume(returning:(ok,msg)) } }
    }
    static func main() async throws {
        let directory = URL(fileURLWithPath:CommandLine.arguments[1])
        let writer = try VideoWriter(directory:directory,prefix:"video-fixture",front:false,target:60,autoGallery:false)
        for i in 0..<60 {
            if let input = writer.input {
                let until = Date().addingTimeInterval(2)
                while !input.isReadyForMoreMediaData && writer.writer.status == .writing && Date() < until {
                    try await Task.sleep(nanoseconds:1_000_000)
                }
            }
            writer.append(try frame(i))
        }
        let (ok,message) = await finish(writer)
        try requireV4(ok,"Writer failed: " + message + " · " + (writer.error ?? writer.writer.error?.localizedDescription ?? "unknown"))
        let report = try JSONSerialization.jsonObject(with:Data(contentsOf:writer.reportURL)) as! [String:Any]
        let fps = report["measured_fps"] as? Double ?? 0
        try requireV4(report["integrity"] as? String == "SAVED" && report["frame_count"] as? Int == 60 &&
            (58...62).contains(fps) && report["audio"] as? Bool == false,"Saved video report")
        try requireV4((report["bytes"] as? Int ?? 0) > 0,"MP4 source file empty")
        let asset = AVURLAsset(url:writer.url)
        try requireV4(asset.tracks(withMediaType:.video).count == 1 && asset.tracks(withMediaType:.audio).isEmpty,"Unexpected video track inventory")
        let shortened = try VideoWriter(directory:directory,prefix:"shortened-fixture",front:false,target:60,autoGallery:false)
        for i in 0..<10 {
            if let input = shortened.input {
                let until = Date().addingTimeInterval(2)
                while !input.isReadyForMoreMediaData && shortened.writer.status == .writing && Date() < until {
                    try await Task.sleep(nanoseconds:1_000_000)
                }
            }
            shortened.append(try frame(i))
        }
        let (shortOK,_) = await finish(shortened,interrupted:true)
        let shortReport = try JSONSerialization.jsonObject(with:Data(contentsOf:shortened.reportURL)) as! [String:Any]
        try requireV4(shortOK && shortReport["integrity"] as? String == "SAVED" &&
            shortReport["interrupted"] as? Bool == true,"Usable shortened video must retain original and interruption marker")
        let empty = try VideoWriter(directory:directory,prefix:"empty-fixture",front:true,target:60,autoGallery:false)
        let (saved,_) = await finish(empty,interrupted:true)
        let failure = try JSONSerialization.jsonObject(with:Data(contentsOf:empty.reportURL)) as! [String:Any]
        try requireV4(!saved && failure["integrity"] as? String == "ERROR","Empty/interrupted video must not report SAVED")
        print("Real native MP4 writer: 60 synthetic frames, \(fps) FPS, silent H.264; interrupted empty writer ERROR")
    }
}