import SwiftUI
import Combine
import AVFoundation
#if os(iOS)
import UIKit
import ActivityKit
#else
import AppKit
#endif
import AVKit

private let navy = Color(red: 0, green: 28/255, blue: 53/255)
private let canvasBackground = Color(red: 0, green: 24/255, blue: 45/255)
private let panel = Color(red: 6/255, green: 43/255, blue: 71/255)
private let panelBorder = Color(red: 32/255, green: 81/255, blue: 109/255)
private let cyan = Color(red: 0, green: 185/255, blue: 244/255)
private let yellow = Color(red: 1, green: 223/255, blue: 90/255)
private let green = Color(red: 94/255, green: 230/255, blue: 162/255)
private let red = Color(red: 1, green: 119/255, blue: 124/255)
private let light = Color(red: 240/255, green: 248/255, blue: 1)
private let subtle = Color(red: 181/255, green: 206/255, blue: 221/255)

private enum FieldKeyboard { case standard, decimalPad, numberPad }
private extension View {
    @ViewBuilder func fieldKeyboard(_ kind: FieldKeyboard) -> some View {
        #if os(iOS)
        self.keyboardType(kind == .decimalPad ? .decimalPad : kind == .numberPad ? .numberPad : .default)
        #else
        self
        #endif
    }
}
@MainActor private func keepDisplayAwake(_ value: Bool) {
    #if os(iOS)
    UIApplication.shared.isIdleTimerDisabled = value
    #endif
}
private func captureDirectory() -> URL {
    let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    #if os(iOS)
    return root.appendingPathComponent("LFTVBT/captures",isDirectory:true)
    #else
    return root.appendingPathComponent("LFTVBT/ios-preview/captures",isDirectory:true)
    #endif
}

struct ShareFile: Identifiable {
    let url: URL
    var id: URL { url }
}

@MainActor
final class CollectorModel: ObservableObject {
    let bluetooth = M5Bluetooth()
    let reference = RepOneBluetooth()
    let camera = VideoCamera()
    let gallery = GalleryVideos()
    let directory = captureDirectory()
    @Published var draft = TrialDraft.load()
    @Published private(set) var calibration = CalibrationRun()
    @Published var restSince: TimeInterval?
    @Published var phase = "Ready"
    @Published var detail = "Connect your M5StickS3 to begin"
    @Published private(set) var busy = false
    #if os(iOS)
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid
    private var recordingActivity: Activity<RecordingActivityAttributes>?
    private var activityStart: Date?
    private var lastActivityUpdate = Date.distantPast
    #endif
    private var restoreSubscription: AnyCancellable?

    private func startActivity(_ exercise: String) {
        #if os(iOS)
        guard ActivityAuthorizationInfo().areActivitiesEnabled,
              UIApplication.shared.applicationState == .active else { return }
        activityStart = nil; lastActivityUpdate = Date.distantPast
        let state = RecordingActivityAttributes.ContentState(phase:"Starting",startedAt:nil)
        recordingActivity = try? Activity.request(attributes:RecordingActivityAttributes(exercise:exercise),
            content:ActivityContent(state:state,staleDate:Date().addingTimeInterval(60)),pushType:nil)
        #endif
    }
    private func updateActivity(_ phase: String, heartbeat: Bool = false) {
        #if os(iOS)
        guard let activity = recordingActivity else { return }
        if heartbeat && Date().timeIntervalSince(lastActivityUpdate) < 30 { return }
        if phase == "Recording" && activityStart == nil { activityStart = Date() }
        lastActivityUpdate = Date()
        let state = RecordingActivityAttributes.ContentState(phase:phase,startedAt:activityStart)
        Task { [weak self] in
            guard self?.recordingActivity?.id == activity.id else { return }
            await activity.update(ActivityContent(state:state,staleDate:Date().addingTimeInterval(120)))
        }
        #endif
    }
    private func endActivity() {
        #if os(iOS)
        guard let activity = recordingActivity else { return }
        recordingActivity = nil
        let state = RecordingActivityAttributes.ContentState(phase:phase,startedAt:nil)
        Task { await activity.end(ActivityContent(state:state,staleDate:nil),dismissalPolicy:.immediate) }
        #endif
    }
    func backgrounded() {
        // BLE capture remains active. A normal iPhone camera cannot keep
        // recording in the background; finalize that clip independently.
        keepDisplayAwake(false)
        guard camera.activePrefix != nil else { camera.close(); return }
        #if os(iOS)
        if backgroundTask == .invalid {
            backgroundTask = UIApplication.shared.beginBackgroundTask(withName: "LFTVBT finalize video") { [weak self] in
                Task { @MainActor in self?.camera.close(); self?.endBackgroundGrace() }
            }
        }
        #endif
        Task {
            _ = await camera.stop(interrupted: true)
            camera.close()
            endBackgroundGrace()
            // Foregrounded() owns deferred add-only Photos publication.
        }
    }
    func foregrounded() {
        refreshStorage()
        if busy { keepDisplayAwake(true) }
        Task { await gallery.publishPending(directory) }
    }
    private func endBackgroundGrace() {
        #if os(iOS)
        if backgroundTask != .invalid {
            UIApplication.shared.endBackgroundTask(backgroundTask)
            backgroundTask = .invalid
        }
        #endif
    }
    @Published private(set) var recovering = false
    @Published private(set) var stopPending = false
    @Published private(set) var startedAt: TimeInterval?
    @Published private(set) var finishedElapsed: Int = 0
    var elapsed: Int { startedAt.map { max(0, Int(ProcessInfo.processInfo.systemUptime - $0)) } ?? finishedElapsed }
    private func freezeTimer() { finishedElapsed = elapsed; startedAt = nil }
    @Published private(set) var recordings: [SavedCapture] = []
    @Published private(set) var invalidSource: V4Wire.Status?
    @Published private var suggestedNumbers: [String:Int] = [:]
    private var annotationIndex: [String:TrialAnnotation] = [:]
    private var referenceIndex: [String:[String:Any]] = [:]
    @Published var selected = Set<String>()
    @Published var exporting = false
    @Published var shareFile: ShareFile?
    @Published var error: String?
    @Published private(set) var storageWarning: String?
    func refreshStorage() { storageWarning = CaptureStorage.warning(directory: directory) }
    var nextNumber: String { draft.setNumber.isEmpty ? String(suggestedNumbers[TrialAnnotation.exerciseKey(draft.exercise)] ?? 1) : draft.setNumber }
    var resting: Bool { restSince != nil && !busy }
    var restElapsed: Int { restSince.map { max(0, Int(ProcessInfo.processInfo.systemUptime - $0)) } ?? 0 }
    func toggleRest() { guard !busy else { return }; restSince = restSince == nil ? ProcessInfo.processInfo.systemUptime : nil }
    func saveDraft() { do { try draft.save() } catch { self.error = error.localizedDescription } }
    func annotation(_ prefix: String) -> TrialAnnotation? { annotationIndex[prefix] }
    func referenceReport(_ prefix: String) -> [String:Any]? { referenceIndex[prefix] }
    func saveAnnotation(_ prefix: String, _ value: TrialDraft) throws { try TrialAnnotation.write(directory, prefix, value); refresh() }
    func resultInfo(_ prefix: String) -> [String: Any] { (try? JSONSerialization.jsonObject(with: Data(contentsOf: V4CaptureStore.url(directory, prefix, ".result.json")))) as? [String: Any] ?? [:] }
    private lazy var engine = V4CaptureEngine(directory: directory) { [weak self] text in
        guard let self else { return }
        self.detail = text
        if text == "Recording" {
            self.startedAt = ProcessInfo.processInfo.systemUptime; self.phase = "Recording"
            self.updateActivity("Recording")
        } else if text.hasPrefix("Stopping") || text.hasPrefix("Recovering") {
            self.freezeTimer(); self.phase = "Verifying"
            self.updateActivity("Verifying")
            self.camera.requestStop()
        } else if text.hasPrefix("Reconnecting") {
            self.updateActivity("Reconnecting")
        } else if text.hasPrefix("Receiving") && self.phase == "Recording" {
            self.updateActivity("Recording",heartbeat:true)
        }
    }

    init() {
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            #if os(iOS)
            // Match Android's private/no-backup raw evidence policy. The
            // explicitly requested Photos copy follows the user's Photos settings.
            var local = directory
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try local.setResourceValues(values)
            // Retain normal encryption; evidence must remain writable while
            // locked after the first device unlock.
            try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
                                                  ofItemAtPath: directory.path)
            #endif
        } catch { self.error = error.localizedDescription }
        refresh()
        #if os(iOS)
        // A cold process cannot honestly claim that the old activity is live.
        // Reattach via CoreBluetooth and recover durable data separately.
        for old in Activity<RecordingActivityAttributes>.activities {
            Task { await old.end(nil,dismissalPolicy:.immediate) }
        }
        #endif
        restoreSubscription = bluetooth.$ready.dropFirst().sink { [weak self] ready in
            guard ready else { return }
            Task { @MainActor in
                guard let self, self.bluetooth.restoredConnection, !self.busy else { return }
                self.busy = true
                self.phase = "Restoring"; self.detail = "Checking durable source"
                do {
                    let recoverable = try await self.engine.hasRecoverableCheckpoint(self.bluetooth)
                    self.busy = false
                    if recoverable {
                        self.phase = "Interrupted"; self.detail = "Restored original session · recovering durable source"
                        self.recover()
                    } else {
                        self.phase = "Ready"; self.detail = "Restored Bluetooth connection"
                    }
                } catch {
                    self.busy = false; self.phase = "Interrupted"
                    self.detail = "Restored Bluetooth · open Session to recover original"
                }
            }
        }
    }

    func refresh() {
        refreshStorage()
        let captures = SavedCapture.list(in:directory)
        annotationIndex = TrialAnnotation.index(directory)
        referenceIndex = [:]
        for capture in captures {
            let url = V4CaptureStore.url(directory,capture.prefix,".repone.report.json")
            if let data = try? Data(contentsOf:url),
               let report = (try? JSONSerialization.jsonObject(with:data)) as? [String:Any] {
                // Retain just the presentation fields, not all reference samples.
                referenceIndex[capture.prefix] = report.filter { ["summary_count","integrity"].contains($0.key) }
            }
        }
        suggestedNumbers = TrialAnnotation.suggestions(directory,annotations:annotationIndex)
        recordings = captures
        selected.formIntersection(Set(recordings.filter { $0.integrity == "PASS" }.map { $0.prefix }))
    }

    func start(seconds: Double?, video: Bool = false) {
        begin(recover: false, seconds: seconds, video: video)
    }

    func recover() {
        begin(recover: true, seconds: nil)
    }

    private func begin(recover: Bool, seconds: Double?, video: Bool = false) {
        guard bluetooth.ready, !busy, !exporting, !calibration.active else { return }
        let prefix = TrialAnnotation.newPrefix()
        var expected: Int?
        if !recover {
            do {
                var snapshot = draft
                snapshot.setNumber = nextNumber
                expected = try snapshot.details().repetitions
                snapshot.useRepOne = snapshot.useRepOne && reference.ready
                try TrialAnnotation.write(directory, prefix, snapshot)
                if snapshot.useRepOne { try reference.begin(directory: directory, prefix: prefix, expected: expected) }
                draft.setNumber = ""
                try draft.save()
                // Incrementally reflect the newly reserved number; refresh
                // rebuilds the derived history index after the capture.
                let key = TrialAnnotation.exerciseKey(snapshot.exercise)
                if let n = Int(snapshot.setNumber), !key.isEmpty {
                    suggestedNumbers[key] = max(suggestedNumbers[key] ?? 1,min(9999,n+1))
                }
            } catch { self.error = error.localizedDescription; refresh(); return }
        }
        invalidSource = nil
        restSince = nil
        busy = true; recovering = recover; stopPending = false; startedAt = nil; finishedElapsed = 0
        phase = recover ? "Recovering" : "Starting"
        detail = recover ? "Stopping and replaying the retained source" : "Waiting for sensor START confirmation"
        bluetooth.resetPackets()
        keepDisplayAwake(true)
        if !recover { startActivity(draft.exercise) }
        Task {
            var videoStarted = false
            defer {
                self.freezeTimer(); self.busy = false; self.recovering = false; self.stopPending = false
                keepDisplayAwake(false)
                do { try self.reference.finish() } catch { self.error = "Reference evidence: " + error.localizedDescription }
                self.refresh()
                self.endBackgroundGrace()
                self.endActivity()
            }
            do {
                if video && !recover {
                    videoStarted = await camera.begin(directory: directory, prefix: prefix)
                    if !videoStarted { self.detail = "Camera error · M5 recording remains independent" }
                }
                // A stop while camera startup is awaiting must never initiate a new sensor session.
                if stopPending && !recover {
                    phase = "Ready"; detail = "Recording cancelled before sensor START"
                } else {
                    if recover {
                        if try await engine.readyForNewCapture(bluetooth) {
                            phase = "Ready"; detail = "No retained unfinished source · previous local evidence retained"
                            return
                        }
                        try await engine.recover(bluetooth)
                    } else { try await engine.record(bluetooth, seconds: seconds, prefix: prefix, expectedRepetitions: expected) }
                    phase = "Saved"
                    detail = "Original FIFO, timing anchors, CRC and ACK verified"
                    if !recover {
                        draft = draft.afterVerifiedSet()
                        saveDraft()
                    }
                }
            } catch {
                invalidSource = engine.salvagedStatus
                phase = "Interrupted"
                detail = error.localizedDescription + (invalidSource == nil
                    ? ". Original files retained. Reconnect and recover if the sensor still holds the session."
                    : ". Local partial evidence retained. Retry salvage or reset the failed sensor.")
            }
            if video {
                if videoStarted {
                    let saved = await camera.stop(interrupted: phase != "Saved")
                    let auto = camera.autoGallery
                    camera.close()
                    if saved && auto { Task { await gallery.publish(directory,prefix) } }
                } else { camera.close() }
            }
        }
    }

    func resetLostSensor() {
        guard !busy,!exporting,bluetooth.ready,let expected = invalidSource else { return }
        busy = true; recovering = true; phase = "Resetting"
        Task {
            defer { busy = false; recovering = false; refresh() }
            do {
                try await engine.resetInvalid(bluetooth,expected:expected)
                invalidSource = nil; phase = "Ready"
                detail = "Failed sensor session cleared · local partial evidence retained"
            } catch {
                phase = "Interrupted"; self.error = error.localizedDescription
            }
        }
    }

    func beginCalibration(_ mode: String) {
        guard bluetooth.ready, !busy, !exporting, !calibration.active, !reference.connecting,
              let device = bluetooth.rememberedID, CalibrationQuality.modes.contains(mode) else { return }
        calibration = CalibrationRun(mode: mode, device: device, active: true, message: "Position the device and hold it still")
        restSince = nil
    }
    func cancelCalibration() {
        guard calibration.active && !busy else { return }
        calibration.active = false; calibration.message = "Calibration cancelled; recorded raw poses retained"
    }
    func recordCalibration() {
        guard calibration.active, !busy, !exporting, bluetooth.ready,
              calibration.device == bluetooth.rememberedID, let pose = calibration.next else { return }
        let prefix = TrialAnnotation.newPrefix()
        var metadata = TrialDraft()
        metadata.exercise = "Calibration"; metadata.orientation = pose
        metadata.calibrationProfile = calibration.group
        metadata.notes = "Mode: " + calibration.mode + "; pose: " + pose
        do { try TrialAnnotation.write(directory, prefix, metadata, kind: "calibration") }
        catch { self.error = error.localizedDescription; return }
        busy = true; stopPending = false; startedAt = nil; finishedElapsed = 0
        calibration.message = "Hold still for five seconds"
        phase = "Starting"; detail = calibration.message
        bluetooth.resetPackets()
        keepDisplayAwake(true)
        startActivity("Calibration")
        Task {
            defer { self.freezeTimer(); self.busy = false; self.stopPending = false; keepDisplayAwake(false); self.refresh(); self.endBackgroundGrace(); self.endActivity() }
            do {
                if stopPending { throw V4Error.invalid("Calibration cancelled before sensor START") }
                try await engine.record(bluetooth, seconds: 5, prefix: prefix)
                let reading = try CalibrationQuality.analyze(directory, prefix)
                let orientationWarning = CalibrationQuality.poseWarning(mode: calibration.mode, pose: pose, direction: reading.direction, previous: calibration.directions)
                let warning = stopPending ? "Recording stopped early" : reading.warnings.isEmpty ? orientationWarning : reading.warnings.joined(separator: "; ")
                var report = reading.report, next = calibration
                report["calibration_group"] = calibration.group
                report["calibration_mode"] = calibration.mode.lowercased()
                report["calibration_pose"] = pose
                report["pose_attempt_accepted"] = warning == nil
                if let warning { next.message = "Raw saved; repeat pose: " + warning; report["pose_warning"] = warning }
                else {
                    try next.accept(pose, prefix: prefix, direction: reading.direction)
                    report["accepted_pose_prefixes"] = next.captures
                    report["guided_sequence_complete"] = next.complete
                }
                try durableDictionary(report, to: V4CaptureStore.url(directory, prefix, ".calibration.json"))
                calibration = next
                phase = "Saved"; detail = "Raw CRC and ACK verified; calibration QC separate"
            } catch {
                calibration.message = "Repeat pose: " + error.localizedDescription
                phase = "Interrupted"; detail = calibration.message
            }
        }
    }

    func stop(background: Bool = false) {
        guard busy, !recovering, !stopPending else { return }
        stopPending = true; phase = "Stopping"; detail = "Stop requested"
        updateActivity("Stopping")
        camera.requestStop(interrupted: background)
        engine.stop()
    }

    func exportPartial(_ prefix: String) {
        guard !busy && !exporting else { return }
        let source = directory, destination = FileManager.default.temporaryDirectory
            .appendingPathComponent("lftvbt-" + prefix + "-" + UUID().uuidString.prefix(8) + "-PARTIAL.zip")
        exporting = true
        Task {
            defer { exporting = false }
            do {
                try await Task.detached(priority:.userInitiated) {
                    try V4Bundle.exportPartial(directory:source,prefix:prefix,to:destination)
                }.value
                shareFile = ShareFile(url:destination)
            } catch { self.error = error.localizedDescription }
        }
    }
    func exportVideo(_ prefix: String) {
        guard !busy && !exporting else { return }
        let source = directory, destination = FileManager.default.temporaryDirectory
            .appendingPathComponent("lftvbt-" + prefix + "-" + UUID().uuidString.prefix(8) + "-video.zip")
        exporting = true
        Task {
            defer { exporting = false }
            do {
                try await Task.detached(priority:.userInitiated) { try V4Bundle.exportVideo(directory:source,prefix:prefix,to:destination) }.value
                shareFile = ShareFile(url:destination)
            } catch { self.error = error.localizedDescription }
        }
    }
    func exportSelected() {
        guard !busy, !exporting, !selected.isEmpty else { return }
        let prefixes = selected.sorted()
        let source = directory
        let paired = prefixes.contains { FileManager.default.fileExists(atPath: V4CaptureStore.url(source, $0, ".repone.report.json").path) }
        let destination = FileManager.default.temporaryDirectory
            .appendingPathComponent("LFTVBT-" + UUID().uuidString.lowercased() + (paired ? "-v2.zip" : "-v1.zip"))
        exporting = true
        Task {
            defer { exporting = false }
            do {
                try await Task.detached(priority: .userInitiated) {
                    try V4Bundle.export(directory: source, prefixes: prefixes, to: destination)
                }.value
                shareFile = ShareFile(url: destination)
            } catch { self.error = error.localizedDescription }
        }
    }
}

@MainActor
struct CollectorView: View {
    @ObservedObject var model: CollectorModel
    @ObservedObject var bluetooth: M5Bluetooth
    @ObservedObject var reference: RepOneBluetooth
    @ObservedObject var camera: VideoCamera
    @ObservedObject var gallery: GalleryVideos
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var splashStarted = Date()
    @State private var confirmLostReset = false
    @State private var tab = 0
    @State private var timed = false
    @State private var seconds = "60"
    @State private var editing: String?
    @State private var editDraft = TrialDraft()
    @State private var editError = ""
    @State private var showSplash = true
    @State private var customExercise = false
    @State private var choosingExercise = false
    @State private var calibrationMode = "Basic"

    private var duration: Double? {
        let n = Int(seconds).map { Double($0) }
        return n.flatMap { $0.isFinite && $0 > 0 ? $0 : nil }
    }
    private var stateColor: Color {
        if model.resting { return cyan }
        switch model.phase {
        case "Recording": return red
        case "Saved": return green
        case "Interrupted", "Starting", "Stopping", "Verifying", "Recovering": return yellow
        default: return cyan
        }
    }

    var body: some View {
        ZStack {
        VStack(spacing: 0) {
            header
            ScrollView {
                VStack(spacing: 12) {
                    if tab == 0 { session }
                    else if tab == 1 { calibrationScreen }
                    else { recordingList }
                }
                .padding(12)
            }
            HStack(spacing: 5) {
                navButton("Session", value: 0)
                navButton("Calibration", value: 1)
                navButton("Recordings", value: 2)
            }
            .padding(6)
            .background(navy)
        }
        .background(canvasBackground.ignoresSafeArea())
        if camera.open { cameraScreen.zIndex(5) }
        if showSplash { splash.transition(.opacity).zIndex(10) }
        }
        .preferredColorScheme(.dark)
        .toggleStyle(LFTCheckboxStyle())
        .disclosureGroupStyle(LFTDisclosureStyle())
        .sheet(isPresented:$choosingExercise) { exerciseChooser }
        .task {
            model.foregrounded()
            splashStarted = Date()
            try? await Task.sleep(nanoseconds: reduceMotion ? 400_000_000 : 1_800_000_000)
            if !Task.isCancelled { withAnimation(.easeOut(duration: reduceMotion ? 0 : 0.2)) { showSplash = false } }
        }
        .onChange(of: scenePhase) { newPhase in
            if newPhase == .background { model.backgrounded() }
            else if newPhase == .active { model.foregrounded() }
        }
        .sheet(item: $model.shareFile) { item in
            ShareSheet(url: item.url)
        }
        .confirmationDialog("Reset failed sensor session?",isPresented:$confirmLostReset,titleVisibility:.visible) {
            Button("Discard remaining sensor cache",role:.destructive) { model.resetLostSensor() }
            Button("Cancel",role:.cancel) {}
        } message: {
            Text("Only the terminal-invalid sensor cache will be cleared. All local partial evidence remains. Any unread sensor bytes will be lost.")
        }
        .alert("LFTVBT", isPresented: Binding(get: { model.error != nil }, set: { if !$0 { model.error = nil } })) {
            Button("OK", role: .cancel) { model.error = nil }
        } message: { Text(model.error ?? "") }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .center) {
                VStack(alignment: .leading, spacing: 3) {
                    (Text("LFT").foregroundColor(cyan) + Text("VBT").foregroundColor(yellow))
                        .font(.system(size: 30, weight: .black)).tracking(-1)
                        .accessibilityLabel("LFTVBT")
                    Text("BY LIFTALYTICS").font(.system(size:11,weight:.bold)).tracking(1).foregroundStyle(cyan)
                }
                Spacer()
                Text("Experimental").font(.system(size:12)).foregroundStyle(subtle)
            }
            HStack(alignment:.top,spacing:7) {
                connectionMarker("M5",ready:bluetooth.ready,connecting:bluetooth.connecting,battery:bluetooth.battery)
                if model.draft.useRepOne || reference.ready || reference.connecting {
                    connectionMarker("RepOne",ready:reference.ready,connecting:reference.connecting,battery:reference.battery)
                }
            }
            if model.busy || model.phase == "Interrupted" {
                let accent = model.phase == "Recording" ? red : yellow
                HStack(spacing:7) {
                    TimelineView(.periodic(from:Date(),by:1)) { _ in
                        let message = model.phase == "Recording" ?
                            (model.calibration.active ? "● Calibration recording" :
                                "● RECORDING · " + String(format:"%02d:%02d",model.elapsed/60,model.elapsed%60)) :
                            model.phase == "Interrupted" ? "Original M5 session pending" : model.phase + "…"
                        Text(message).font(.system(size:16,weight:.bold))
                            .foregroundStyle(accent).frame(maxWidth:.infinity,alignment:.leading)
                    }
                    if tab != (model.calibration.active ? 1 : 0) {
                        Button("View") { tab = model.calibration.active ? 1 : 0 }
                            .font(.system(size:14,weight:.semibold)).foregroundStyle(accent)
                            .buttonStyle(.plain).padding(.horizontal,8).frame(minHeight:44)
                    }
                }.padding(8).background(panel,in:RoundedRectangle(cornerRadius:9))
            }
        }.padding(.horizontal,12).padding(.vertical,9).background(navy)
    }

    private func connectionMarker(_ name:String,ready:Bool,connecting:Bool,battery:Int?) -> some View {
        let color = ready ? green : connecting ? yellow : red
        let status = ready ? "Connected" : connecting ? "Connecting" : "Disconnected"
        return HStack(spacing:7) {
            Circle().fill(color).frame(width:11,height:11).accessibilityHidden(true)
            Text(name + " · " + status).font(.system(size:13,weight:.bold)).foregroundStyle(color)
                .fixedSize(horizontal:false,vertical:true).frame(maxWidth:.infinity,alignment:.leading)
            Text(ready ? battery.map { String($0) + "%" } ?? "—" : "—")
                .font(.system(size:13,weight:.bold)).monospacedDigit()
                .foregroundStyle(ready && (battery ?? 100) <= 20 ? yellow : light).fixedSize()
        }.padding(9).frame(minHeight:44).background(canvasBackground,in:RoundedRectangle(cornerRadius:9))
    }

    private var splash: some View {
        ZStack {
            navy.ignoresSafeArea()
            VStack(spacing: 12) {
                TimelineView(.animation(paused: reduceMotion)) { context in
                    let age = reduceMotion ? 680.0 : max(0, context.date.timeIntervalSince(splashStarted) * 1000)
                    HStack(alignment: .bottom, spacing: 8.4) {
                        ForEach(0..<6) { i in
                            let phase = age - Double(i * 65)
                            let wave = phase > 0 && phase < 355 ? 8 * sin(.pi * phase / 355) : 0
                            RoundedRectangle(cornerRadius: 3).fill(i == 5 ? yellow : cyan)
                                .frame(width: 28, height: ([15.0, 23, 30, 35, 28, 20][i] + wave) * 80 / 43)
                        }
                    }.frame(height: 80, alignment: .bottom)
                }.accessibilityHidden(true)
                (Text("LFT").foregroundColor(cyan) + Text("VBT").foregroundColor(yellow))
                    .font(.system(size: 64, weight: .black)).tracking(-3)
                Text("BY LIFTALYTICS").font(.system(size: 15, weight: .bold)).tracking(2).foregroundStyle(subtle)
            }
        }
    }

    private var session: some View {
        VStack(spacing: 12) {
            HStack {
                Text("Session").font(.system(size: 26, weight: .bold)).foregroundStyle(light)
                Spacer()
                Text("Next · set " + model.nextNumber).font(.system(size: 14)).foregroundStyle(subtle)
                outline("Camera",pill:true) { model.refreshStorage(); camera.show() }.frame(width: 96).disabled(model.busy || model.calibration.active || camera.preparing || model.phase == "Interrupted")
            }
            HStack(alignment: .top, spacing: 9) {
                recordingCard.frame(maxWidth: .infinity)
                deviceCard.frame(maxWidth: .infinity)
            }
            if !model.busy, let warning = model.storageWarning {
                Text(warning).font(.caption).foregroundStyle(yellow).frame(maxWidth:.infinity,alignment:.leading)
            }
            if camera.status.hasPrefix("Camera permission") { Text(camera.status).font(.caption).foregroundStyle(yellow) }
            if !bluetooth.ready && !model.busy && !model.calibration.active { discovery }
            if model.draft.useRepOne && !reference.ready && !model.busy && !model.calibration.active { referenceDiscovery }
            nextSet
            DisclosureGroup("Device & capture details") {
                Text("M5: " + bluetooth.connectionText + " · " + model.detail)
                    .font(.system(size: 14)).foregroundStyle(subtle).frame(maxWidth: .infinity, alignment: .leading)
                if let name = bluetooth.deviceName { Text(name).font(.caption).foregroundStyle(subtle) }
                if model.draft.useRepOne {
                    Text(reference.connectionText + " · Stock 0273 summaries only; no precise synchronization.").font(.caption).foregroundStyle(subtle)
                }
            }.tint(cyan).card()
        }
    }

    private var recordingCard: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text(model.resting ? "Resting" : model.phase == "Saved" ? "✓ Saved" :
                 model.phase == "Ready" && !bluetooth.ready ? "Connect M5" : model.phase)
                .font(.system(size:23,weight:.bold)).foregroundStyle(stateColor)
            TimelineView(.periodic(from: Date(), by: 1)) { _ in
                let elapsed = model.resting ? model.restElapsed : model.elapsed
                Text(String(format: "%02d:%02d", elapsed / 60, elapsed % 60))
                    .font(.system(size: 35, weight: .bold)).monospacedDigit().foregroundStyle(model.resting ? cyan : light)
                    .lineLimit(1).minimumScaleFactor(0.6)
                    .accessibilityLabel("Elapsed " + String(elapsed) + " seconds")
            }
            Text(model.resting ? "Time since rest started" : model.phase == "Recording" && model.draft.useRepOne && !reference.ready ? "M5 recording · reference offline" : model.phase == "Ready" && bluetooth.ready ? (model.draft.useRepOne && !reference.ready ? "Reference offline · M5 only" : "Ready for next set") : model.detail)
                .font(.system(size: 14)).foregroundStyle(subtle).fixedSize(horizontal: false, vertical: true)
            if model.calibration.active {
                outline("Finish or cancel calibration") { tab = 1 }
            } else if model.busy {
                action(model.recovering ? "Recovering…" : model.stopPending ? "Verifying…" : "Stop & verify",
                       color: red, disabled: model.recovering || model.stopPending) { model.stop() }
            } else if model.phase == "Interrupted" && bluetooth.ready {
                action(model.invalidSource == nil ? "Stop & recover original" : "Retry partial recovery", color: yellow, disabled: model.exporting) { model.recover() }
                if model.invalidSource != nil {
                    outline("Reset failed sensor") { confirmLostReset = true }.disabled(model.exporting)
                }
            } else {
                action("Start recording", color: yellow,
                       disabled: !bluetooth.ready || reference.connecting || model.exporting || (timed && duration == nil)) {
                    model.start(seconds: timed ? duration : nil)
                }
            }
            if !model.busy && !model.calibration.active && model.phase != "Interrupted" {
                outline(model.resting ? "End rest" : "Start rest",pill:true) { model.toggleRest() }
            }
        }.card(accent: stateColor, inset: 12)
    }

    private var deviceCard: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Devices").font(.system(size: 20, weight: .bold)).foregroundStyle(light)
            Text("M5StickS3").font(.system(size: 16, weight: .bold)).foregroundStyle(light)
            if bluetooth.ready {
                action("Disconnect", color: cyan, disabled: model.busy || model.exporting || model.calibration.active) { bluetooth.disconnect() }
            } else {
                action(bluetooth.connecting ? "Connecting…" : bluetooth.scanning ? "Scanning…" :
                        bluetooth.rememberedID == nil ? "Connect" : "Reconnect", color: cyan,
                       disabled: bluetooth.connecting || bluetooth.scanning || model.busy) { bluetooth.reconnect() }
            }
            Divider().overlay(panelBorder)
            Toggle("RepOne reference", isOn: $model.draft.useRepOne).font(.system(size: 14)).tint(cyan)
                .disabled(model.busy || model.exporting || model.calibration.active)
                .onChange(of: model.draft.useRepOne) { enabled in if !enabled { reference.disconnect() } }
            if model.draft.useRepOne {
                Text("RepOne Tether").font(.system(size: 16, weight: .bold)).foregroundStyle(light)
                action(reference.ready ? "Disconnect" : reference.connecting ? "Connecting…" : reference.scanning ? "Scanning…" : reference.rememberedID == nil ? "Connect" : "Reconnect",
                       color: cyan, disabled: model.busy || model.exporting || model.calibration.active || reference.connecting || reference.scanning || bluetooth.connecting) {
                    if reference.ready { reference.disconnect() } else { reference.reconnect() }
                }
            }
            if bluetooth.ready && !model.busy && !model.calibration.active && model.phase != "Interrupted" {
                outline("Recover original") { model.recover() }.disabled(model.exporting)
            }
        }.card(inset: 12)
    }

    private var discovery: some View {
        DisclosureGroup("Choose M5 device") {
            action(bluetooth.scanning ? "Scanning…" : "Scan for M5", color: cyan,
                   disabled: bluetooth.connecting || bluetooth.scanning || model.busy) { bluetooth.scan() }
            ForEach(bluetooth.devices) { device in
                outline(device.name + " · " + String(device.rssi) + " dBm") { bluetooth.connectTo(device.id) }
                    .disabled(bluetooth.connecting || model.busy)
            }
            Text("Choose the ID shown on your sensor screen.").font(.caption).foregroundStyle(subtle)
        }.tint(cyan).card()
    }

    private var referenceDiscovery: some View {
        DisclosureGroup("Choose reference device") {
            Text(reference.connectionText).font(.caption).foregroundStyle(subtle)
            action("Scan for RepOne", color: cyan, disabled: reference.connecting || reference.scanning || model.busy) { reference.scan() }
            ForEach(reference.devices) { device in
                outline(device.name + " · " + String(device.id.uuidString.suffix(5))) { reference.connectTo(device.id) }
                    .disabled(reference.connecting || model.busy)
            }
        }.tint(cyan).card()
    }

    private var nextSet: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Next set").font(.system(size: 20, weight: .bold)).foregroundStyle(light)
            Button { choosingExercise = true } label: {
                HStack(spacing:12) {
                    Text(model.draft.exercise.isEmpty ? "Exercise" : model.draft.exercise)
                        .font(.system(size:18)).foregroundStyle(light)
                    Spacer()
                    Image(systemName:"chevron.down").font(.system(size:16,weight:.semibold)).foregroundStyle(cyan)
                }.padding(.horizontal,12).frame(maxWidth:.infinity,minHeight:56)
                    .background(canvasBackground,in:RoundedRectangle(cornerRadius:9))
                    .overlay(RoundedRectangle(cornerRadius:9).stroke(panelBorder))
                    .contentShape(Rectangle())
            }.buttonStyle(.plain)
                .accessibilityLabel("Choose exercise")
                .accessibilityValue(model.draft.exercise.isEmpty ? "Not selected" : model.draft.exercise)
            if customExercise || (!model.draft.exercise.isEmpty && !["Squat", "Bench press", "Deadlift", "OHP", "Pendlay row"].contains(model.draft.exercise)) {
                field("Exercise name", $model.draft.exercise).onChange(of: model.draft.exercise) { _ in model.draft.setNumber = "" }
            }
            HStack(alignment: .top, spacing: 9) {
                field("Weight (kg)", $model.draft.loadKg, keyboard: .decimalPad, paired:true)
                field("Expected reps (optional)", $model.draft.repetitions, keyboard: .numberPad, paired:true)
            }
            HStack(alignment: .top, spacing: 9) {
                field("Set number", Binding(get: { model.nextNumber }, set: { model.draft.setNumber = $0 }), keyboard: .numberPad, paired:true)
                field("RPE (optional)", $model.draft.rpe, keyboard: .decimalPad, paired:true)
            }
            DisclosureGroup("Recording options") {
                VStack(alignment: .leading, spacing: 9) {
                    Toggle("Automatically save videos to Photos", isOn: $camera.autoGallery).tint(cyan)
                    Text("Camera roll · Add Photos Only. Private original retained.").font(.caption).foregroundStyle(subtle)
                    HStack(spacing:8) {
                        durationChoice("Open-ended",value:false)
                        durationChoice("Timed",value:true)
                    }.accessibilityElement(children:.contain).accessibilityLabel("Recording duration")
                    if timed { field("Duration (seconds)", $seconds, keyboard: .numberPad) }
                    if timed && duration == nil { Text("Enter a positive number of seconds").font(.caption).foregroundStyle(yellow) }
                    field("Mount position", $model.draft.mountPosition)
                    field("Device orientation", $model.draft.orientation)
                    field("Calibration profile", $model.draft.calibrationProfile)
                    field("Notes", $model.draft.notes, multiline: true)
                    action("Save details draft", color: cyan, disabled: model.busy) { model.saveDraft() }
                }.padding(.top, 9)
            }.font(.system(size:16,weight:.semibold)).tint(cyan)
            Text(timed ? "Timed · " + seconds + " s" : "Open-ended").font(.system(size: 14)).foregroundStyle(subtle)
        }.disabled(model.busy || model.calibration.active).card(inset: 12)
    }

    private var cameraScreen: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            CameraPreview(session:camera.session).ignoresSafeArea()
            VStack {
                cameraStatusBar
                cameraTopControls
                Spacer()
                if !camera.ready && !model.busy {
                    Text(camera.status).font(.subheadline.bold()).padding(10)
                        .background(navy.opacity(0.9),in:RoundedRectangle(cornerRadius:9))
                }
                Spacer()
                cameraBottomControls
            }.padding(12)
        }
    }

    private func cameraBattery(_ name:String,ready:Bool,battery:Int?) -> String {
        name + " " + (ready ? battery.map { String($0) + "%" } ?? "connected" : "—")
    }

    private var cameraStatusBar: some View {
        HStack(spacing:7) {
            Text(cameraBattery("M5",ready:bluetooth.ready,battery:bluetooth.battery))
                .foregroundStyle(bluetooth.ready ? green : red)
            Spacer(minLength:4)
            if model.draft.useRepOne {
                Text(cameraBattery("RepOne",ready:reference.ready,battery:reference.battery))
                    .foregroundStyle(reference.ready ? green : red)
                Spacer(minLength:4)
            }
            Text(camera.fps > 0 ? String(format:"≈%.0f FPS",camera.fps) : String(camera.target) + " FPS target")
                .foregroundStyle(cyan)
        }.font(.system(size:14,weight:.semibold)).padding(10)
            .background(navy.opacity(0.87),in:RoundedRectangle(cornerRadius:9))
    }

    @ViewBuilder private var cameraTopControls: some View {
        if !model.busy {
            HStack {
                outline("‹ Session",pill:true) { camera.close() }
                outline(camera.front ? "Rear camera" : "Front camera",pill:true) { camera.flip() }.disabled(camera.preparing)
            }.padding(8).background(navy.opacity(0.8),in:RoundedRectangle(cornerRadius:10))
        } else if camera.activePrefix != nil && !model.stopPending && model.phase == "Recording" {
            HStack {
                Text("● VIDEO REC").font(.system(size:16,weight:.bold)).foregroundStyle(red)
                    .padding(9).background(navy.opacity(0.9),in:RoundedRectangle(cornerRadius:9))
                Spacer()
            }
        }
    }

    private var cameraBottomControls: some View {
        VStack(alignment:.leading,spacing:9) {
            HStack(alignment:.center,spacing:9) {
                VStack(alignment:.leading,spacing:5) {
                    Text(model.busy ? model.phase : "Ready").font(.system(size:23,weight:.bold)).foregroundStyle(stateColor)
                    TimelineView(.periodic(from:Date(),by:1)) { _ in
                        Text(String(format:"%02d:%02d",model.elapsed/60,model.elapsed%60))
                            .font(.system(size:35,weight:.bold)).monospacedDigit().foregroundStyle(light)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
                cameraRecordAction
            }
            if !model.busy, let warning = model.storageWarning {
                Text(warning).font(.caption).foregroundStyle(yellow)
            }
            Text("Raw M5 and original video recorded independently").font(.system(size:14)).foregroundStyle(subtle)
        }.padding(12).background(navy.opacity(0.9),in:RoundedRectangle(cornerRadius:14))
    }

    @ViewBuilder private var cameraRecordAction: some View {
        if model.busy {
            action(model.stopPending ? "Verifying…" : "Stop & verify",color:red,disabled:model.stopPending,pill:true) { model.stop() }
        } else {
            action("Start recording",color:yellow,disabled:!camera.ready || !bluetooth.ready || reference.connecting || model.exporting || (timed && duration == nil),pill:true) {
                model.start(seconds:timed ? duration : nil,video:true)
            }
        }
    }

    private var calibrationScreen: some View {
        let run = model.calibration
        let mode = run.active ? run.mode : calibrationMode
        let poses = CalibrationQuality.poses(mode)
        let completed = run.mode == mode && run.complete
        let accepted = run.mode == mode ? run.captures.count : 0
        let pose = completed ? nil : run.active ? run.next : poses.first
        let progress = completed ? "\(accepted) / \(poses.count) complete" : "Pose \((run.active ? accepted : 0) + 1) of \(poses.count)"
        let status = completed ? "Complete" : model.busy && run.active ? "Recording" : "Hold still"
        let buttonTitle = model.busy && run.active ? "Recording · hold still" : !bluetooth.ready ? "Connect M5 in Session" : completed ? "Restart " + mode : "Record pose · 5 s"
        let buttonDisabled = !bluetooth.ready || model.busy || model.exporting || reference.connecting || (run.active && run.device != bluetooth.rememberedID)
        return VStack(alignment: .leading, spacing: 16) {
            Text("Calibration").font(.system(size: 26, weight: .bold)).foregroundStyle(light)
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 6) {
                    ForEach(CalibrationQuality.modes, id: \.self) { choice in
                        Button {
                            calibrationMode = choice
                        } label: {
                            VStack(spacing: 5) {
                                Text(choice).font(.system(size: 15, weight: .bold)).foregroundStyle(mode == choice ? cyan : light)
                                Text(choice == "Basic" ? "1 pose" : String(CalibrationQuality.poses(choice).count) + " poses").font(.caption).foregroundStyle(subtle)
                            }.frame(maxWidth: .infinity, minHeight: 55)
                                .overlay(RoundedRectangle(cornerRadius: 9).stroke(mode == choice ? cyan : panelBorder, lineWidth: mode == choice ? 2 : 1))
                        }.buttonStyle(.plain).disabled(run.active || model.busy)
                    }
                }
                HStack {
                    Text(progress).bold()
                    Spacer()
                    Text(status).foregroundStyle(completed ? green : yellow)
                }
                HStack(spacing: 6) {
                    ForEach(poses.indices, id: \.self) { index in
                        let accepted = run.mode == mode && run.captures[poses[index]] != nil
                        Text(accepted ? "✓" : String(index+1))
                            .font(.headline.bold()).foregroundStyle(accepted ? green : cyan)
                            .frame(width: 35, height: 35).background(canvasBackground, in: RoundedRectangle(cornerRadius: 8))
                    }
                }
                if let pose {
                    poseIllustration(pose)
                    Text(CalibrationQuality.labels[pose] ?? pose).font(.system(size: 21, weight: .bold))
                    Text(CalibrationQuality.instructions[pose] ?? "").font(.system(size: 16))
                } else { Text("Calibration complete").font(.title2.bold()).foregroundStyle(green) }
                action(buttonTitle, color: yellow, disabled: buttonDisabled) {
                    if !run.active { model.beginCalibration(mode); if !completed { model.recordCalibration() } }
                    else { model.recordCalibration() }
                }
                if run.active { outline("Cancel sequence") { model.cancelCalibration() }.disabled(model.busy) }
                Text(run.displayMessage(connected: bluetooth.ready)).font(.system(size: 14)).foregroundStyle(subtle)
            }.card(inset:12)
            VStack(alignment: .leading, spacing: 9) {
                Text("Completed poses").font(.system(size: 20, weight: .bold))
                if accepted == 0 { Text("No completed poses yet").font(.subheadline).foregroundStyle(subtle) }
                ForEach(poses.filter { run.mode == mode && run.captures[$0] != nil }, id: \.self) { id in
                    Label(CalibrationQuality.labels[id] ?? id, systemImage: "checkmark").foregroundStyle(green)
                }
            }.card()
            DisclosureGroup("Calibration details") {
                Text("Verified raw five-second captures; rejected poses can be repeated. No coefficients are applied. Export raw captures for desktop profile fitting.")
                    .font(.system(size: 14)).foregroundStyle(subtle)
            }.tint(cyan).card()
        }
    }

    private func poseIllustration(_ pose:String) -> some View {
        let angle:Double = pose == "short_edge" ? -90 : pose == "opposite_short_edge" ? 90 : pose == "opposite_long_edge" ? 180 : 0
        let flat = pose == "back" || pose == "opposite_back"
        return GeometryReader { geometry in
            let width = min(geometry.size.width*0.72,geometry.size.height*0.86)
            let height = width*232/466
            let base = geometry.size.height*0.91
            let y = flat ? geometry.size.height/2 : base-(abs(angle)==90 ? width : height)/2
            ZStack {
                if flat {
                    RoundedRectangle(cornerRadius:7).stroke(panelBorder,lineWidth:1)
                        .frame(width:width*1.36,height:height*1.7)
                        .position(x:geometry.size.width/2,y:y)
                } else {
                    Rectangle().fill(cyan).frame(width:geometry.size.width*0.76,height:2)
                        .position(x:geometry.size.width/2,y:base)
                }
                Canvas { context,size in
                    let scale = size.width/466
                    func rect(_ color:Color,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ h:CGFloat,_ r:CGFloat) {
                        context.fill(Path(roundedRect:CGRect(x:x*scale,y:y*scale,width:w*scale,height:h*scale),
                                          cornerRadius:r*scale),with:.color(color))
                    }
                    rect(Color(red:86/255,green:97/255,blue:106/255),0,0,466,232,31)
                    rect(Color(red:48/255,green:54/255,blue:61/255),4,4,458,224,28)
                    if pose == "opposite_back" {
                        rect(Color(red:37/255,green:43/255,blue:50/255),39,34,388,164,20)
                    } else {
                        rect(Color(red:16/255,green:26/255,blue:35/255),36,34,264,159,10)
                        rect(navy,42,40,252,147,9)
                        for (index,barHeight) in [15,23,30,35,28,20].enumerated() {
                            rect(index == 5 ? yellow : cyan,CGFloat(75+index*27),CGFloat(111-barHeight),21,CGFloat(barHeight),2)
                        }
                        rect(Color(red:20/255,green:127/255,blue:233/255),353,62,22,108,11)
                    }
                    rect(Color(red:16/255,green:22/255,blue:30/255),205,0,74,3,2)
                }.frame(width:width,height:height).rotationEffect(.degrees(angle))
                    .position(x:geometry.size.width/2,y:y)
                    .animation(.easeInOut(duration:0.35),value:angle)
            }
        }.frame(height:155).accessibilityLabel(CalibrationQuality.labels[pose] ?? pose)
    }

    private var recordingList: some View {
        let sets = model.recordings.filter { model.annotation($0.prefix)?.capture_kind != "calibration" }
        let calibrations = model.recordings.filter { model.annotation($0.prefix)?.capture_kind == "calibration" }
        let summary = "\(sets.count) sets · \(sets.filter { $0.integrity == "PASS" }.count) verified"
        return VStack(alignment: .leading, spacing: 12) {
            if let prefix = editing {
                outline("‹ Recordings") { editing = nil }
                setEditor(prefix)
            } else {
                HStack {
                    Text("Recordings").font(.system(size:26,weight:.bold)).foregroundStyle(light)
                    Spacer()
                    Text(summary).font(.system(size:14)).foregroundStyle(subtle)
                }
                HStack(spacing:6) {
                    action("Select verified",color:cyan,disabled:model.busy || model.exporting || !sets.contains { $0.integrity == "PASS" }) {
                        selectVerified(sets)
                    }
                    outline("Clear") { model.selected.removeAll() }
                        .disabled(model.selected.isEmpty || model.exporting)
                    action(model.exporting ? "Preparing…" : "Export (" + String(model.selected.count) + ")",
                           color:cyan,disabled:model.selected.isEmpty || model.busy || model.exporting) { model.exportSelected() }
                }
                DisclosureGroup("Calibration captures (" + String(calibrations.count) + ")") {
                    action("Select verified calibration",color:cyan,disabled:model.busy || model.exporting || !calibrations.contains { $0.integrity == "PASS" }) {
                        selectVerified(calibrations)
                    }
                    ForEach(calibrations) { capture in setCard(capture) }
                }.font(.system(size:16,weight:.semibold)).tint(cyan).card(inset:12)
                if sets.isEmpty { Text("No sets yet").foregroundStyle(subtle).padding(.vertical,16) }
                ForEach(sets) { capture in setCard(capture) }
                outline("Refresh recordings") { model.refresh() }.disabled(model.busy || model.exporting)
            }
        }
    }

    private func selectVerified(_ captures:[SavedCapture]) {
        for capture in captures where capture.integrity == "PASS" && model.selected.count < 1000 {
            model.selected.insert(capture.prefix)
        }
    }

    private func referenceReport(_ prefix: String) -> [String: Any]? {
        model.referenceReport(prefix)
    }

    private func setEditor(_ prefix: String) -> some View {
        let result = model.resultInfo(prefix)
        let expected = (result["expected_repetitions_at_capture"] as? Int).map { String($0) } ?? "Not specified / unavailable"
        return VStack(alignment: .leading, spacing: 9) {
            Text(editDraft.exercise.isEmpty ? "Edit set" : editDraft.exercise).font(.title2.bold())
            field("Exercise", $editDraft.exercise)
            HStack(alignment: .top, spacing: 9) {
                field("Weight (kg)", $editDraft.loadKg, keyboard: .decimalPad, paired:true)
                field("Actual reps", $editDraft.repetitions, keyboard: .numberPad, paired:true)
            }
            HStack(alignment: .top, spacing: 9) {
                field("Set number", $editDraft.setNumber, keyboard: .numberPad, paired:true)
                field("RPE", $editDraft.rpe, keyboard: .decimalPad, paired:true)
            }
            field("Notes", $editDraft.notes, multiline: true)
            captureDetails(prefix, expected: expected, result: result)
            videoDetails(prefix)
            DisclosureGroup("Technical details") {
                field("Mount position", $editDraft.mountPosition)
                field("Device orientation", $editDraft.orientation)
                field("Calibration profile", $editDraft.calibrationProfile)
                Text(prefix).font(.caption).foregroundStyle(subtle)
            }.tint(cyan)
            if !editError.isEmpty { Text(editError).font(.caption).foregroundStyle(yellow) }
            action("Save set", color: yellow, disabled: model.busy || model.exporting) {
                do { try model.saveAnnotation(prefix, editDraft); editing = nil }
                catch { editError = error.localizedDescription }
            }
        }.card()
    }

    private func captureDetails(_ prefix: String, expected: String, result: [String: Any]) -> some View {
        let ref = referenceReport(prefix)
        let count = ref?["summary_count"] as? Int
        let integrity = ref?["integrity"] as? String ?? "Unknown"
        let temp = result["sensor_temperature"] as? [String: Any]
        let start = (temp?["start_c"] as? Double).map { String(format: "%.1f °C", $0) } ?? "Unavailable"
        let end = (temp?["end_c"] as? Double).map { String(format: "%.1f °C", $0) } ?? "Unavailable"
        return VStack(alignment: .leading, spacing: 5) {
            Text("Expected at capture: " + expected).font(.caption).foregroundStyle(subtle)
            if let count {
                Text("RepOne detected: \(count) · \(integrity)").font(.caption).foregroundStyle(cyan)
            }
            Text("IMU die temperature: Start \(start) · End \(end)").font(.caption).foregroundStyle(subtle)
        }
    }

    @ViewBuilder private func videoDetails(_ prefix: String) -> some View {
        let clip = V4CaptureStore.url(model.directory,prefix,".mp4")
        let reportURL = V4CaptureStore.url(model.directory,prefix,".video.json")
        let report = (try? JSONSerialization.jsonObject(with:Data(contentsOf:reportURL))) as? [String:Any]
        let integrity = report?["integrity"] as? String ?? "Unverified"
        let fps = (report?["measured_fps"] as? Double).map { String(format: " · %.1f FPS", $0) } ?? ""
        let truncated = report?["interrupted"] as? Bool == true
        let clipExists = FileManager.default.fileExists(atPath:clip.path)
        if report != nil || clipExists {
            Text("Set video").font(.system(size:20,weight:.bold))
            Text("Video: \(integrity)\(fps)")
                .font(.caption).foregroundStyle(subtle)
            if truncated { Text("Video ended early · sensor recording is independent").font(.caption).foregroundStyle(yellow) }
            if clipExists {
                SavedVideoPlayer(url:clip).frame(height:230).clipShape(RoundedRectangle(cornerRadius:9))
                Text(gallery.status(model.directory,prefix)).font(.caption).foregroundStyle(subtle)
                if integrity == "SAVED" && gallery.canPublish(model.directory,prefix) {
                    action("Save to Photos",color:cyan,disabled:model.exporting || gallery.publishing.contains(prefix)) {
                        Task { await gallery.publish(model.directory,prefix) }
                    }
                }
                action("Export original video + timing",color:cyan,disabled:model.exporting || report == nil) { model.exportVideo(prefix) }
            }
            Text("Original clip; exact sensor/video synchronization not yet qualified.").font(.caption).foregroundStyle(subtle)
        }
    }

    private func setCard(_ capture:SavedCapture) -> some View {
        let d = model.annotation(capture.prefix)?.details.draft ?? TrialDraft()
        return VStack(alignment:.leading,spacing:8) {
            Button {
                editDraft = d; editError = ""; editing = capture.prefix
            } label: {
                setCardLabel(capture,draft:d)
            }.buttonStyle(.plain).disabled(model.busy || model.exporting)
            if capture.integrity == "PASS" {
                Button {
                    if model.selected.contains(capture.prefix) { model.selected.remove(capture.prefix) }
                    else if model.selected.count < 1000 { model.selected.insert(capture.prefix) }
                } label: {
                    Label("Select for export",systemImage:model.selected.contains(capture.prefix) ? "checkmark.square.fill" : "square")
                        .font(.system(size:16)).foregroundStyle(model.selected.contains(capture.prefix) ? cyan : light).frame(minHeight:44)
                }.buttonStyle(.plain).disabled(model.busy || model.exporting)
            } else {
                Text("Partial evidence retained · not a verified recording").font(.caption).foregroundStyle(subtle)
                outline("Export partial evidence") { model.exportPartial(capture.prefix) }.disabled(model.busy || model.exporting)
            }
        }.card(inset:12)
    }

    private func setCardLabel(_ capture:SavedCapture,draft d:TrialDraft) -> some View {
        let parts = [d.loadKg.isEmpty ? nil : d.loadKg + " kg",
                     d.repetitions.isEmpty ? nil : "× " + d.repetitions,
                     d.rpe.isEmpty ? nil : "· RPE " + d.rpe].compactMap { $0 }
        let summary = parts.isEmpty ? "Set details not entered" : parts.joined(separator:" ")
        let date = capture.finishedDate?.formatted(.dateTime.day().month().hour().minute()) ?? "Unknown time"
        let title = "Set " + (d.setNumber.isEmpty ? "—" : d.setNumber) + " · " + date
        return VStack(alignment:.leading,spacing:8) {
            HStack {
                Text(title).font(.system(size:14)).foregroundStyle(subtle)
                Spacer(); Image(systemName:"chevron.right").foregroundStyle(cyan)
            }
            Text(d.exercise.isEmpty ? "Unlabelled set" : d.exercise).font(.system(size:23,weight:.bold)).foregroundStyle(light)
            Text(summary).font(.system(size:20,weight:.bold)).foregroundStyle(light)
            setCardBadges(capture)
            if capture.hasVideo { Text("Video").font(.system(size:16,weight:.bold)).foregroundStyle(cyan) }
            if let seconds = capture.approximateSeconds {
                Text(String(format:"~%02llu:%02llu source duration",seconds/60,seconds%60))
                    .font(.system(size:14)).foregroundStyle(subtle)
            } else {
                Text(ByteCountFormatter.string(fromByteCount:Int64(clamping:capture.bytes),countStyle:.file))
                    .font(.caption).foregroundStyle(subtle)
            }
        }.frame(maxWidth:.infinity,alignment:.leading)
    }

    private func setCardBadges(_ capture:SavedCapture) -> some View {
        let ref = referenceReport(capture.prefix)
        let count = ref?["summary_count"] as? Int ?? 0
        let status = ref?["integrity"] as? String ?? "Unknown"
        return VStack(alignment:.leading,spacing:5) {
            HStack {
                Text(count > 0 ? "M5 + RepOne" : "M5 only").foregroundStyle(cyan)
                Spacer()
                Text(capture.integrity == "PASS" ? "M5 verified" : "M5 " + capture.integrity.lowercased())
                    .foregroundStyle(capture.integrity == "PASS" ? green : red)
            }
            if ref != nil {
                Text("Reference " + (status == "PASS" ? "summaries" : status.lowercased()) + " · " + String(count))
                    .foregroundStyle(status == "ERROR" || status == "UNREADABLE" ? red : yellow)
            }
        }.font(.system(size:14,weight:.bold))
    }

    private var exerciseChooser: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("Choose exercise").font(.system(size:23,weight:.bold)).foregroundStyle(light)
                Spacer()
                Button("Cancel") { choosingExercise = false }
                    .font(.system(size:16,weight:.semibold)).foregroundStyle(cyan)
                    .buttonStyle(.plain).frame(minWidth:64,minHeight:44)
            }
            ScrollView {
                VStack(spacing:7) {
                    ForEach(["Squat","Bench press","Deadlift","OHP","Pendlay row","Other"],id:\.self) { name in
                        exerciseOption(name)
                    }
                }
            }.frame(maxHeight:370)
        }.padding(16)
            .frame(maxWidth:.infinity,alignment:.leading)
            .background(canvasBackground.ignoresSafeArea())
            .preferredColorScheme(.dark)
            #if os(macOS)
            .frame(maxWidth:350)
            #endif
    }

    private func exerciseOption(_ name:String) -> some View {
        let presets = ["Squat","Bench press","Deadlift","OHP","Pendlay row"]
        let isCustom = customExercise || (!model.draft.exercise.isEmpty && !presets.contains(model.draft.exercise))
        let selected = isCustom ? name == "Other" : name == model.draft.exercise
        return Button {
            model.draft.exercise = name == "Other" ? "" : name
            model.draft.setNumber = ""
            customExercise = name == "Other"
            choosingExercise = false
        } label: {
            HStack {
                Text(name).font(.system(size:18,weight:selected ? .semibold : .regular))
                Spacer()
                if selected { Image(systemName:"checkmark").font(.system(size:16,weight:.bold)) }
            }.foregroundStyle(selected ? cyan : light).padding(.horizontal,14)
                .frame(maxWidth:.infinity,minHeight:52)
                .background(panel,in:RoundedRectangle(cornerRadius:9))
                .overlay(RoundedRectangle(cornerRadius:9).stroke(selected ? cyan : panelBorder))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func durationChoice(_ title:String,value:Bool) -> some View {
        let selected = timed == value
        return Button { timed = value } label: {
            Text((selected ? "✓ " : "") + title)
                .font(.system(size:15,weight:.semibold))
                .foregroundStyle(selected ? cyan : light)
                .frame(maxWidth:.infinity,minHeight:52)
                .padding(.horizontal,5)
                .background(canvasBackground,in:RoundedRectangle(cornerRadius:9))
                .overlay(RoundedRectangle(cornerRadius:9).stroke(selected ? cyan : panelBorder))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func field(_ label:String,_ value:Binding<String>,keyboard:FieldKeyboard = .standard,
                       multiline:Bool = false,paired:Bool = false) -> some View {
        LFTDetailField(label:label,value:value,keyboard:keyboard,multiline:multiline,paired:paired)
    }

    private func outline(_ title:String,pill:Bool = false,perform: @escaping () -> Void) -> some View {
        Button(action: perform) {
            Text(title).font(.system(size: 15, weight: .bold)).foregroundStyle(light)
                .multilineTextAlignment(.center).frame(maxWidth: .infinity, minHeight: 48)
                .padding(.horizontal, 5)
                .overlay(RoundedRectangle(cornerRadius:pill ? 28 : 9).stroke(panelBorder))
        }.buttonStyle(.plain)
    }

    private func action(_ title:String,color:Color,disabled:Bool,pill:Bool = false,perform: @escaping () -> Void) -> some View {
        Button(action: perform) {
            Text(title).font(.system(size: color == cyan ? 15 : 18, weight: .bold)).foregroundStyle(disabled ? subtle : navy)
                .multilineTextAlignment(.center).padding(.horizontal, 5)
                .frame(maxWidth: .infinity, minHeight: color == cyan ? 50 : 64)
                .background(disabled ? Color(red:18/255,green:51/255,blue:74/255) : color,in:RoundedRectangle(cornerRadius:pill ? 32 : 10))
        }.buttonStyle(.plain).disabled(disabled)
    }

    private func navButton(_ title:String,value:Int) -> some View {
        Button {
            camera.close()
            tab = value
            if value == 2 { editing = nil; model.refresh() }
        } label: {
            Text(title).font(.system(size:14,weight:.bold))
                .frame(maxWidth:.infinity,minHeight:60)
                .foregroundStyle(tab == value ? cyan : subtle)
                .background(tab == value ? panel : navy,in:RoundedRectangle(cornerRadius:9))
        }.buttonStyle(.plain).disabled(model.exporting && tab != value)
    }
}

// Shared native controls: one LFTVBT outline rather than a nested system bezel.
private struct LFTDetailField:View {
    let label:String
    @Binding var value:String
    let keyboard:FieldKeyboard
    let multiline:Bool
    let paired:Bool
    @FocusState private var focused:Bool
    @Environment(\.isEnabled) private var enabled
    var body:some View {
        VStack(alignment:.leading,spacing:6) {
            Text(label).font(.system(size:13,weight:.semibold)).foregroundStyle(focused ? cyan : subtle)
                .fixedSize(horizontal:false,vertical:true)
                .frame(minHeight:paired ? 32 : 17,alignment:.topLeading)
                .onTapGesture { if enabled { focused = true } }
            input
                .textFieldStyle(.plain)
                .fieldKeyboard(keyboard).font(.system(size:19)).foregroundStyle(light)
                .tint(cyan).focused($focused)
                .accessibilityLabel(label)
        }
        .padding(10)
        .frame(maxWidth:.infinity,alignment:.leading)
        // Do not let a scroll container compress the label into the editor.
        .fixedSize(horizontal:false,vertical:true)
        .background(canvasBackground,in:RoundedRectangle(cornerRadius:9))
        .overlay(RoundedRectangle(cornerRadius:9).stroke(focused ? cyan : panelBorder,lineWidth:focused ? 1.5 : 1))
        .opacity(enabled ? 1 : 0.85)
    }

    @ViewBuilder private var input:some View {
        // The persistent label already identifies an empty field. Avoid
        // repeating it as a prompt, and use the ordinary single-line
        // initializer rather than the axis-based multiline editor.
        if multiline {
            TextField("",text:$value,prompt:Text(""),axis:.vertical)
                .lineLimit(3...5)
                .fixedSize(horizontal:false,vertical:true)
                .frame(minHeight:80,alignment:.topLeading)
        } else {
            TextField("",text:$value,prompt:Text(""))
                .frame(height:30,alignment:.center)
        }
    }
}

private struct LFTCheckboxStyle:ToggleStyle {
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration:Configuration) -> some View {
        Button { configuration.isOn.toggle() } label: {
            HStack(spacing:9) {
                ZStack {
                    RoundedRectangle(cornerRadius:4)
                        .fill(configuration.isOn ? cyan : canvasBackground)
                    RoundedRectangle(cornerRadius:4)
                        .stroke(configuration.isOn ? cyan : panelBorder,lineWidth:1.5)
                    if configuration.isOn {
                        Image(systemName:"checkmark").font(.system(size:14,weight:.bold)).foregroundStyle(navy)
                    }
                }.frame(width:22,height:22).accessibilityHidden(true)
                configuration.label.foregroundStyle(light).fixedSize(horizontal:false,vertical:true)
                Spacer(minLength:0)
            }.frame(maxWidth:.infinity,minHeight:44,alignment:.leading)
                .contentShape(Rectangle()).opacity(enabled ? 1 : 0.5)
        }.buttonStyle(.plain)
            .accessibilityValue(configuration.isOn ? "On" : "Off")
    }
}

private struct LFTDisclosureStyle:DisclosureGroupStyle {
    func makeBody(configuration:Configuration) -> some View {
        VStack(alignment:.leading,spacing:9) {
            Button { configuration.isExpanded.toggle() } label: {
                HStack(spacing:8) {
                    configuration.label.font(.system(size:16,weight:.semibold)).foregroundStyle(light)
                    Spacer(minLength:5)
                    Image(systemName:configuration.isExpanded ? "chevron.up" : "chevron.down")
                        .font(.system(size:15,weight:.semibold)).foregroundStyle(cyan)
                }.padding(.horizontal,12).frame(maxWidth:.infinity,minHeight:54,alignment:.leading)
                    .background(canvasBackground,in:RoundedRectangle(cornerRadius:9))
                    .overlay(RoundedRectangle(cornerRadius:9).stroke(panelBorder))
                    .contentShape(Rectangle())
            }.buttonStyle(.plain)
                .accessibilityValue(configuration.isExpanded ? "Expanded" : "Collapsed")
            if configuration.isExpanded { configuration.content }
        }
    }
}

private extension View {
    func card(accent: Color = panelBorder, inset: CGFloat = 16) -> some View {
        padding(inset).frame(maxWidth: .infinity, alignment: .leading)
            .background(panel, in: RoundedRectangle(cornerRadius: 13))
            .overlay(RoundedRectangle(cornerRadius: 13).stroke(accent, lineWidth: 1))
    }
}

#if os(iOS)
private final class CameraPreviewUIView: UIView {
    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    var previewLayer: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    override func layoutSubviews() {
        super.layoutSubviews()
        updateOrientation()
    }
    func updateOrientation() {
        if let connection = previewLayer.connection, connection.isVideoOrientationSupported {
            connection.videoOrientation = CaptureOrientation.current(in: window?.windowScene).avOrientation
        }
    }
}
private struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession
    func makeUIView(context:Context) -> CameraPreviewUIView {
        let view = CameraPreviewUIView()
        view.previewLayer.session = session
        view.previewLayer.videoGravity = .resizeAspectFill
        view.updateOrientation()
        return view
    }
    func updateUIView(_ view: CameraPreviewUIView,context:Context) {
        view.updateOrientation()
    }
}
#else
private struct CameraPreview: NSViewRepresentable {
    let session: AVCaptureSession
    func makeNSView(context:Context) -> NSView {
        let view = NSView(); view.wantsLayer = true
        let layer = AVCaptureVideoPreviewLayer(session:session); layer.videoGravity = .resizeAspectFill
        view.layer = layer
        return view
    }
    func updateNSView(_ view:NSView,context:Context) { view.layer?.frame = view.bounds }
}
#endif
private struct SavedVideoPlayer: View {
    @State private var player: AVPlayer
    init(url:URL) { _player = State(initialValue:AVPlayer(url:url)) }
    var body: some View { VideoPlayer(player:player).onDisappear { player.pause() } }
}

#if os(iOS)
struct ShareSheet: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

#else
struct ShareSheet: View {
    let url: URL
    var body: some View {
        VStack(spacing:16) {
            Text(url.lastPathComponent)
            ShareLink(item:url)
        }.padding(30)
    }
}
#endif

@main
@MainActor
struct LFTVBTApp: App {
    @StateObject private var model = CollectorModel()
    var body: some Scene {
        WindowGroup {
            CollectorView(model: model, bluetooth: model.bluetooth, reference: model.reference, camera: model.camera, gallery: model.gallery)
                #if os(macOS)
                .frame(width:390,height:795)
                #endif
        }
    }
}