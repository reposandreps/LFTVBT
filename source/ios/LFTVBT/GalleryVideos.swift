import Foundation
import Combine
import Photos
import CryptoKit
#if os(iOS)
import UIKit
#endif

// Local transaction receipt. Add-only Photos cannot inspect the library;
// an uncertain transaction is never blindly repeated. No personal library reads.
struct GalleryReceipt: Codable {
    enum Status: String, Codable { case pending = "PENDING", published = "PUBLISHED", error = "ERROR" }
    let status: Status
    let uncertain: Bool
    let sha256: String?
    let requested_date_taken_epoch_ms: UInt64?
    let error: String?
    var maySubmit: Bool { status == .error && !uncertain }
    static func pending(hash: String, date: UInt64) -> Self {
        .init(status:.pending,uncertain:true,sha256:hash,requested_date_taken_epoch_ms:date,error:nil)
    }
    func committed() -> Self {
        .init(status:.published,uncertain:false,sha256:sha256,requested_date_taken_epoch_ms:requested_date_taken_epoch_ms,error:nil)
    }
    func failed(_ message: String, uncertain: Bool) -> Self {
        .init(status:.error,uncertain:uncertain,sha256:sha256,requested_date_taken_epoch_ms:requested_date_taken_epoch_ms,error:message)
    }
    static func read(_ url: URL) throws -> Self? {
        guard FileManager.default.fileExists(atPath:url.path) else { return nil }
        return try JSONDecoder().decode(Self.self,from:Data(contentsOf:url))
    }
}

@MainActor
final class GalleryVideos: ObservableObject {
    @Published private(set) var publishing = Set<String>()
    @Published private(set) var revision = 0
    private func receiptURL(_ directory: URL,_ prefix: String) -> URL { V4CaptureStore.url(directory,prefix,".gallery.json") }
    private func read(_ url: URL) -> [String:Any] {
        (try? JSONSerialization.jsonObject(with:Data(contentsOf:url))) as? [String:Any] ?? [:]
    }
    func canPublish(_ directory: URL,_ prefix: String) -> Bool {
        do { return try GalleryReceipt.read(receiptURL(directory,prefix))?.maySubmit ?? true }
        catch { return false }
    }
    func status(_ directory: URL,_ prefix: String) -> String {
        if publishing.contains(prefix) { return "Saving to Photos…" }
        do {
            guard let r = try GalleryReceipt.read(receiptURL(directory,prefix)) else { return "Not saved to Photos" }
            if r.status == .published { return "Saved to Photos" }
            if r.status == .pending || r.uncertain { return "Save outcome uncertain · check Photos manually; original retained" }
            return "Photos save: " + (r.error ?? "Try again")
        } catch { return "Photos receipt unreadable · check Photos manually; original retained" }
    }
    nonisolated private static func sha256(_ file: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom:file)
        defer { try? handle.close() }
        var sha = SHA256()
        while let block = try handle.read(upToCount:1024*1024), !block.isEmpty { sha.update(data:block) }
        return sha.finalize().map { String(format:"%02x",$0) }.joined()
    }
    func publishPending(_ directory: URL) async {
        let files = (try? FileManager.default.contentsOfDirectory(at:directory,includingPropertiesForKeys:nil)) ?? []
        for url in files where url.lastPathComponent.hasSuffix(".video.json") {
            let prefix = String(url.lastPathComponent.dropLast(".video.json".count))
            let report = read(url)
            if report["integrity"] as? String == "SAVED" && report["auto_gallery_requested"] as? Bool == true &&
                !FileManager.default.fileExists(atPath:receiptURL(directory,prefix).path) {
                await publish(directory,prefix)
            }
        }
    }
    func publish(_ directory:URL,_ prefix:String) async {
        guard !publishing.contains(prefix), canPublish(directory,prefix) else { return }
        #if os(iOS)
        // Do not show a permission alert while locked/backgrounded. The saved
        // original remains eligible for publication when the app next opens.
        guard UIApplication.shared.applicationState == .active else { return }
        #endif
        publishing.insert(prefix)
        defer { publishing.remove(prefix); revision += 1 }
        let receipt = receiptURL(directory,prefix)
        var attempt: GalleryReceipt?
        var submitted = false
        var confirmedFailure = false
        do {
            let source = V4CaptureStore.url(directory,prefix,".mp4"), report = read(V4CaptureStore.url(directory,prefix,".video.json"))
            try requireV4(report["integrity"] as? String == "SAVED" && report["capture_prefix"] as? String == prefix &&
                FileManager.default.fileExists(atPath:source.path),"No verified original video")
            let status = PHPhotoLibrary.authorizationStatus(for:.addOnly)
            let access = status == .notDetermined ? await PHPhotoLibrary.requestAuthorization(for:.addOnly) : status
            try requireV4(access == .authorized,"Allow Add Photos Only in Settings to save videos. The private original remains available.")
            let hash = try await Task.detached(priority:.utility) { try Self.sha256(source) }.value
            guard let dateMs = (report["video_start_event_epoch_ms"] ?? report["video_start_requested_epoch_ms"]) as? UInt64 else {
                throw V4Error.invalid("Missing original video capture date")
            }
            let captureDate = Date(timeIntervalSince1970:Double(dateMs)/1000)
            let pending = GalleryReceipt.pending(hash:hash,date:dateMs)
            attempt = pending
            try writeDurableJSON(pending,to:receipt)
            // Persist PENDING before submitting. A crash between Photos commit
            // and writing PUBLISHED leaves an uncertain receipt, not a duplicate.
            submitted = true
            do {
                try await PHPhotoLibrary.shared().performChanges {
                    let create = PHAssetCreationRequest.forAsset()
                    let opts = PHAssetResourceCreationOptions()
                    opts.originalFilename = source.lastPathComponent; opts.shouldMoveFile = false
                    create.creationDate = captureDate
                    create.addResource(with:.video,fileURL:source,options:opts)
                }
            } catch {
                confirmedFailure = true
                throw error
            }
            try writeDurableJSON(pending.committed(),to:receipt)
        } catch {
            let baseline = attempt ?? GalleryReceipt(status:.error,uncertain:false,sha256:nil,requested_date_taken_epoch_ms:nil,error:nil)
            // Explicit PhotoKit failure is retryable; post-submit receipt write
            // failure is ambiguous and must not produce another automatic copy.
            try? writeDurableJSON(baseline.failed(error.localizedDescription,uncertain:submitted && !confirmedFailure),to:receipt)
        }
    }
}
