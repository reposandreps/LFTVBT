import Foundation
import AVFoundation
import Combine
import CoreMedia
import CoreVideo
#if os(iOS)
import UIKit
#endif

// Lock the encoded orientation at START; rotating the UI later must not
// change the MP4 track dimensions mid-recording.
enum CaptureOrientation: String {
    case portrait, portraitUpsideDown, landscapeLeft, landscapeRight
    var isPortrait: Bool { self == .portrait || self == .portraitUpsideDown }
    #if os(iOS)
    @MainActor static func current(in scene: UIWindowScene? = nil) -> Self {
        let active = scene ?? UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            .first { $0.activationState == .foregroundActive }
        switch active?.interfaceOrientation {
        case .landscapeLeft: return .landscapeLeft
        case .landscapeRight: return .landscapeRight
        case .portraitUpsideDown: return .portraitUpsideDown
        default: return .portrait
        }
    }
    var avOrientation: AVCaptureVideoOrientation {
        switch self {
        case .portrait: return .portrait
        case .portraitUpsideDown: return .portraitUpsideDown
        case .landscapeLeft: return .landscapeLeft
        case .landscapeRight: return .landscapeRight
        }
    }
    #endif
}

// One serial camera/writer queue. The preview never owns the raw M5 engine;
// closing the camera releases the session, and video failures cannot change M5 PASS.
final class VideoWriter {
    let prefix: String, url: URL, reportURL: URL
    let writer: AVAssetWriter
    let requested: (UInt64, UInt64)
    let front: Bool, target: Int, autoGallery: Bool
    let orientation: CaptureOrientation?
    var input: AVAssetWriterInput?
    var firstPTS: CMTime?, lastPTS: CMTime?
    var firstHost: (UInt64, UInt64)?
    var frames = 0, dropped = 0
    var stop: UInt64?
    var error: String?
    var width: Int?, height: Int?
    init(directory: URL, prefix: String, front: Bool, target: Int, autoGallery: Bool,
         orientation: CaptureOrientation? = nil) throws {
        self.prefix = prefix; self.front = front; self.target = target; self.autoGallery = autoGallery
        self.orientation = orientation
        self.url = V4CaptureStore.url(directory,prefix,".mp4")
        self.reportURL = V4CaptureStore.url(directory,prefix,".video.json")
        requested = hostClocks()
        try requireV4(!FileManager.default.fileExists(atPath:url.path) && !FileManager.default.fileExists(atPath:reportURL.path), "Video evidence already exists")
        writer = try AVAssetWriter(outputURL: url, fileType: .mp4)
        try durableDictionary(report(integrity:"PENDING"), to: reportURL)
    }
    func report(integrity: String) -> [String:Any] {
        let date = Date(timeIntervalSince1970:Double(requested.0)/1e9), zone = TimeZone.current
        let seconds = zone.secondsFromGMT(for:date), sign = seconds < 0 ? "-" : "+"
        let offset = sign + String(format:"%02d:%02d",abs(seconds)/3600,(abs(seconds)%3600)/60)
        return ["schema_version":1,"capture_prefix":prefix,"clock":"host monotonic system uptime",
            "video_start_requested_ns":requested.1,"video_start_requested_epoch_ms":requested.0/1_000_000,
            "video_start_requested_utc":ISO8601DateFormatter().string(from:date),"recording_timezone":zone.identifier,
            "recording_utc_offset":offset,"auto_gallery_requested":autoGallery,"requested_fps":60,"configured_target_fps":target,
            "lens":front ? "front":"rear","audio":false,"integrity":integrity,
            "capture_orientation":orientation?.rawValue as Any? ?? NSNull(),
            "synchronization":"Host event bounds only; exact frame-to-IMU alignment unqualified"]
    }
    func append(_ sample: CMSampleBuffer) {
        guard error == nil, CMSampleBufferDataIsReady(sample) else { return }
        let pts = CMSampleBufferGetPresentationTimeStamp(sample)
        guard pts.isValid && pts.isNumeric else { dropped += 1; return }
        if input == nil {
            guard let format = CMSampleBufferGetFormatDescription(sample) else { error = "Missing video format"; return }
            let dimensions = CMVideoFormatDescriptionGetDimensions(format)
            // A callback queued just before an orientation change can still
            // carry the old buffer dimensions. Wait for the intended shape.
            if let orientation, (dimensions.height >= dimensions.width) != orientation.isPortrait { dropped += 1; return }
            width = Int(dimensions.width); height = Int(dimensions.height)
            let settings: [String: Any] = [AVVideoCodecKey: AVVideoCodecType.h264,
                AVVideoWidthKey: Int(dimensions.width), AVVideoHeightKey: Int(dimensions.height),
                AVVideoCompressionPropertiesKey:[AVVideoExpectedSourceFrameRateKey:target,
                    AVVideoAverageBitRateKey:8_000_000]]
            let track = AVAssetWriterInput(mediaType:.video,outputSettings:settings,sourceFormatHint:format)
            track.expectsMediaDataInRealTime = true
            guard writer.canAdd(track) else { error = "Cannot configure MP4 video writer"; return }
            writer.add(track); input = track
            guard writer.startWriting() else { error = writer.error?.localizedDescription ?? "MP4 writer could not start"; return }
            writer.startSession(atSourceTime:pts)
            firstPTS = pts; firstHost = hostClocks()
        }
        guard writer.status == .writing, let input else { error = writer.error?.localizedDescription ?? "MP4 writer stopped"; return }
        guard lastPTS == nil || CMTimeCompare(pts,lastPTS!) > 0 else { dropped += 1; return }
        if input.isReadyForMoreMediaData {
            if input.append(sample) { frames += 1; lastPTS = pts }
            else { error = writer.error?.localizedDescription ?? "MP4 frame append failed" }
        } else { dropped += 1 }
    }
    func finish(interrupted: Bool, completion: @escaping (Bool,String) -> Void) {
        stop = hostClocks().1
        let finishReport = {
            let finalized = hostClocks()
            var good = self.writer.status == .completed && self.error == nil && self.frames > 0
            var report = self.report(integrity:good ? "SAVED":"ERROR")
            report["video_start_event_ns"] = self.firstHost?.1 as Any? ?? NSNull()
            report["video_start_event_epoch_ms"] = self.firstHost.map { $0.0/1_000_000 } as Any? ?? NSNull()
            report["video_stop_requested_ns"] = self.stop as Any? ?? NSNull()
            report["video_finalize_event_ns"] = finalized.1
            report["video_finalize_epoch_ms"] = finalized.0/1_000_000
            report["interrupted"] = interrupted
            report["frame_count"] = self.frames
            report["dropped_frames"] = self.dropped
            report["width"] = self.width as Any? ?? NSNull()
            report["height"] = self.height as Any? ?? NSNull()
            report["rotation"] = 0
            report["bytes"] = (try? self.url.resourceValues(forKeys:[.fileSizeKey]).fileSize) ?? 0
            let asset = AVURLAsset(url:self.url)
            let duration = asset.duration.seconds
            if duration.isFinite && duration > 0 && self.frames > 0 {
                report["duration_ms"] = Int64((duration*1000).rounded())
                report["recorded_duration_ns"] = UInt64((duration*1e9).rounded())
                report["measured_fps"] = Double(self.frames)/duration
            } else {
                good = false
                report["integrity"] = "ERROR"
                report["inspection_error"] = "Video duration unavailable"
            }
            report["mp4_creation_metadata"] = (asset.creationDate?.dateValue).map { ISO8601DateFormatter().string(from:$0) } as Any? ?? NSNull()
            report["error"] = (self.error ?? self.writer.error?.localizedDescription) as Any? ?? NSNull()
            do {
                if good { try syncPath(self.url) }
                try durableDictionary(report,to:self.reportURL,replace:true)
                completion(good,good ? (interrupted ? "Shortened original video saved" : "Original video saved") : "Video incomplete · original retained")
            } catch { completion(false,"Video evidence: " + error.localizedDescription) }
        }
        if writer.status == .writing, frames > 0 {
            input?.markAsFinished()
            writer.finishWriting(completionHandler:finishReport)
        } else {
            if writer.status == .writing || writer.status == .unknown { writer.cancelWriting() }
            finishReport()
        }
    }
}

private final class CameraPipeline: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    let queue = DispatchQueue(label:"org.lftvbt.camera",qos:.userInitiated)
    private var writer: VideoWriter?
    private var pendingFinish = false
    private var waiters: [(Bool,String)->Void] = []
    private var front = false
    private var target = 30
    private var samples = 0
    private var sampleWindow = ProcessInfo.processInfo.systemUptime
    var telemetry: ((Double)->Void)?
    var finished: ((String,Bool,String)->Void)?
    func configure(front: Bool, completion: @escaping (Bool,Int,String)->Void) {
        queue.async {
            guard self.writer == nil && !self.pendingFinish else { completion(false,self.target,"Finish the active video first"); return }
            do {
                if self.session.isRunning { self.session.stopRunning() }
                self.session.beginConfiguration()
                var committed = false
                defer { if !committed { self.session.commitConfiguration() } }
                self.session.inputs.forEach { self.session.removeInput($0) }
                self.session.outputs.forEach { self.session.removeOutput($0) }
                #if os(iOS)
                self.session.sessionPreset = .inputPriority
                #else
                self.session.sessionPreset = .high
                #endif
                #if os(iOS)
                guard let device = AVCaptureDevice.default(.builtInWideAngleCamera,for:.video,position:front ? .front:.back) else {
                    throw V4Error.invalid("Camera unavailable")
                }
                #else
                guard let device = AVCaptureDevice.default(for:.video) else { throw V4Error.invalid("Camera unavailable") }
                #endif
                let choices = device.formats.compactMap { format -> (AVCaptureDevice.Format,Int,Int)? in
                    let dim = CMVideoFormatDescriptionGetDimensions(format.formatDescription)
                    guard dim.width >= 640 && dim.height >= 480 && dim.width <= 1920 && dim.height <= 1080 else { return nil }
                    let fps = [60,30,24].first { rate in format.videoSupportedFrameRateRanges.contains { $0.minFrameRate <= Double(rate) && $0.maxFrameRate >= Double(rate) } }
                    guard let fps else { return nil }
                    let penalty = abs(Int(dim.width)-1280) + abs(Int(dim.height)-720)
                    return (format,fps,penalty)
                }.sorted { $0.1 == $1.1 ? $0.2 < $1.2 : $0.1 > $1.1 }
                guard let best = choices.first else { throw V4Error.invalid("No supported camera format") }
                let input = try AVCaptureDeviceInput(device:device)
                try requireV4(self.session.canAddInput(input),"Cannot add camera input")
                self.session.addInput(input)
                try device.lockForConfiguration()
                device.activeFormat = best.0
                let frame = CMTime(value:1,timescale:CMTimeScale(best.1))
                device.activeVideoMinFrameDuration = frame; device.activeVideoMaxFrameDuration = frame
                device.unlockForConfiguration()
                let output = AVCaptureVideoDataOutput()
                output.alwaysDiscardsLateVideoFrames = true
                output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange]
                output.setSampleBufferDelegate(self,queue:self.queue)
                try requireV4(self.session.canAddOutput(output),"Cannot add video output")
                self.session.addOutput(output)
                #if os(iOS)
                if let connection = output.connection(with:.video) {
                    if connection.isVideoOrientationSupported { connection.videoOrientation = .portrait }
                    if connection.isVideoMirroringSupported { connection.automaticallyAdjustsVideoMirroring = false; connection.isVideoMirrored = false }
                }
                #endif
                self.front = front; self.target = best.1
                self.samples = 0; self.sampleWindow = ProcessInfo.processInfo.systemUptime
                self.session.commitConfiguration(); committed = true
                self.session.startRunning()
                completion(self.session.isRunning,best.1,self.session.isRunning ? "Camera ready" : "Camera failed to start")
            } catch { completion(false,self.target,error.localizedDescription) }
        }
    }
    func captureOutput(_ output: AVCaptureOutput,didOutput sampleBuffer: CMSampleBuffer,from connection: AVCaptureConnection) {
        samples += 1
        let now = ProcessInfo.processInfo.systemUptime, dt = now-sampleWindow
        if dt >= 1 { telemetry?(Double(samples)/dt); samples = 0; sampleWindow = now }
        writer?.append(sampleBuffer)
    }
    func captureOutput(_ output: AVCaptureOutput,didDrop sampleBuffer: CMSampleBuffer,from connection: AVCaptureConnection) {
        writer?.dropped += 1
    }
    func begin(directory:URL,prefix:String,autoGallery:Bool,orientation:CaptureOrientation?,completion:@escaping (String?)->Void) {
        queue.async {
            do {
                try requireV4(self.session.isRunning && self.writer == nil && !self.pendingFinish,"Camera not ready")
                #if os(iOS)
                if let orientation, let output = self.session.outputs.compactMap({ $0 as? AVCaptureVideoDataOutput }).first,
                   let connection = output.connection(with:.video), connection.isVideoOrientationSupported {
                    connection.videoOrientation = orientation.avOrientation
                } else if orientation != nil { throw V4Error.invalid("Camera capture orientation unavailable") }
                #endif
                self.writer = try VideoWriter(directory:directory,prefix:prefix,front:self.front,target:self.target,autoGallery:autoGallery,orientation:orientation)
                completion(nil)
            } catch { completion(error.localizedDescription) }
        }
    }
    func finish(interrupted:Bool,completion:@escaping (Bool,String)->Void) {
        queue.async {
            if self.pendingFinish { self.waiters.append(completion); return }
            guard let writer = self.writer else { completion(false,"No active video"); return }
            self.writer = nil; self.pendingFinish = true; self.waiters.append(completion)
            writer.finish(interrupted:interrupted) { good,message in
                self.queue.async {
                    self.pendingFinish = false
                    let callbacks = self.waiters; self.waiters = []
                    self.finished?(writer.prefix,good,message)
                    callbacks.forEach { $0(good,message) }
                }
            }
        }
    }
    func close() {
        queue.async {
            if self.session.isRunning { self.session.stopRunning() }
            self.session.beginConfiguration()
            self.session.inputs.forEach { self.session.removeInput($0) }
            self.session.outputs.forEach { self.session.removeOutput($0) }
            self.session.commitConfiguration()
        }
    }
}

@MainActor
final class VideoCamera: ObservableObject {
    @Published private(set) var open = false
    @Published private(set) var ready = false
    @Published private(set) var preparing = false
    @Published private(set) var front = false
    @Published private(set) var fps = 0.0
    @Published private(set) var target = 60
    @Published private(set) var status = "Camera closed"
    @Published private(set) var activePrefix: String?
    @Published var autoGallery = UserDefaults.standard.object(forKey:"auto-gallery-v1") as? Bool ?? true {
        didSet { UserDefaults.standard.set(autoGallery,forKey:"auto-gallery-v1") }
    }
    private let pipeline = CameraPipeline()
    private var generation = UUID()
    private var finishTask: Task<Bool,Never>?
    private var completedPrefix: String?
    private var completedGood = false
    var session: AVCaptureSession { pipeline.session }
    init() {
        pipeline.telemetry = { [weak self] value in Task { @MainActor in self?.fps = value } }
    }
    func show() {
        guard !open && !preparing else { return }
        preparing = true
        let token = UUID(); generation = token
        Task {
            let permitted:Bool
            switch AVCaptureDevice.authorizationStatus(for:.video) {
            case .authorized: permitted = true
            case .notDetermined: permitted = await AVCaptureDevice.requestAccess(for:.video)
            default: permitted = false
            }
            guard generation == token else { return }
            if !permitted { preparing = false; status = "Camera permission denied · sensor-only recording available"; return }
            open = true; configure()
        }
    }
    private func configure() {
        ready = false; preparing = true; fps = 0; status = "Opening camera"
        let token = UUID(); generation = token
        pipeline.configure(front:front) { [weak self] good,target,message in
            Task { @MainActor in
                guard let self, self.generation == token, self.open else { return }
                self.ready = good; self.preparing = false; self.target = target; self.status = message
            }
        }
    }
    func flip() { guard open && !preparing && activePrefix == nil else { return }; front.toggle(); configure() }
    func close() {
        generation = UUID(); open = false; ready = false; preparing = false; fps = 0
        pipeline.close()
        status = "Camera closed"
    }
    func begin(directory: URL,prefix:String) async -> Bool {
        guard open && ready && activePrefix == nil else { return false }
        activePrefix = prefix; completedPrefix = nil; completedGood = false; finishTask = nil
        #if os(iOS)
        let orientation: CaptureOrientation? = .current()
        #else
        let orientation: CaptureOrientation? = nil
        #endif
        let problem = await withCheckedContinuation { (c:CheckedContinuation<String?,Never>) in
            pipeline.begin(directory:directory,prefix:prefix,autoGallery:autoGallery,orientation:orientation) { c.resume(returning:$0) }
        }
        if let problem { status = problem; activePrefix = nil; return false }
        if finishTask == nil && activePrefix == prefix { status = "Video recording" }
        return true
    }
    // STOP requests are idempotent. A second call waits for the same writer.
    func stop(interrupted: Bool = false) async -> Bool {
        if let task = finishTask { return await task.value }
        guard let prefix = activePrefix else { return completedGood }
        let task = Task { @MainActor in
            let result = await withCheckedContinuation { (c:CheckedContinuation<(Bool,String),Never>) in
                pipeline.finish(interrupted:interrupted) { good,message in c.resume(returning:(good,message)) }
            }
            activePrefix = nil; completedPrefix = prefix; completedGood = result.0; status = result.1
            return result.0
        }
        finishTask = task
        return await task.value
    }
    func requestStop(interrupted:Bool = false) {
        guard activePrefix != nil && finishTask == nil else { return }
        Task { _ = await stop(interrupted:interrupted) }
    }
}