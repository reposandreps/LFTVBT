package org.lftvbt.collector

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothAdapter
import android.content.BroadcastReceiver
import android.content.IntentFilter
import android.os.SystemClock
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.flow.update
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Binder
import android.os.Build
import android.os.IBinder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.async
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import java.io.File

internal data class CaptureUiState(
    val stage: String = "Disconnected",
    val device: String = "",
    val detail: String = "Find your M5StickS3 to begin",
    val lastResult: String = "",
    val connection: String = "Disconnected",
    val working: Boolean = false,
    val recordingSince: Long = 0L,
    val elapsedMs: Long = 0L,
    val battery: Int? = null,
    val batteryAtMs: Long = 0L
)

/** In-process view of a service-owned capture. It is NOT the authoritative
 * recording state; only durable source files + terminal CRC validation are.
 */
internal object CaptureBus {
    val state = MutableStateFlow(CaptureUiState())
}

internal data class ReferenceUiState(val stage: String = "Disconnected", val device: String = "", val detail: String = "No reference selected", val lastReport: String = "", val connection: String = "Disconnected", val battery: Int? = null, val batteryAtMs: Long = 0L)
internal object ReferenceBus { val state = MutableStateFlow(ReferenceUiState()) }
internal object CalibrationBus { val state = MutableStateFlow(CalibrationRun()) }

/**
 * Foreground connectedDevice service prevents ordinary Activity backgrounding
 * from stopping the recording coroutine. A process kill is NOT recoverable as
 * PASS by UI state; original FIFO/checkpoint files remain for later inspection.
 */
class CaptureService : Service() {
    companion object {
        const val CONNECT = "org.lftvbt.collector.CONNECT"
        const val REFERENCE_CONNECT = "org.lftvbt.collector.REFERENCE_CONNECT"
        const val REFERENCE_DISCONNECT = "org.lftvbt.collector.REFERENCE_DISCONNECT"
        const val START = "org.lftvbt.collector.START"
        const val RECOVER = "org.lftvbt.collector.RECOVER"
        const val CALIBRATION_BEGIN = "org.lftvbt.collector.CALIBRATION_BEGIN"
        const val CALIBRATION_POSE = "org.lftvbt.collector.CALIBRATION_POSE"
        const val CALIBRATION_CANCEL = "org.lftvbt.collector.CALIBRATION_CANCEL"
        const val EXTRA_MODE = "calibration_mode"
        const val EXTRA_RECORD_FIRST = "record_first_pose"
        const val STOP = "org.lftvbt.collector.STOP"
        const val DISCONNECT = "org.lftvbt.collector.DISCONNECT"
        const val EXTRA_ADDRESS = "address"
        const val EXTRA_SECONDS = "seconds"
        const val EXTRA_PREFIX = "trial_prefix"
        private const val CHANNEL_ID = "vbt-capture-v1"
        private const val NOTIFICATION_ID = 2401

        fun command(context: Context, action: String, address: String? = null, seconds: Int? = null,
                    mode: String? = null, recordFirst: Boolean = false, prefix: String? = null) {
            val intent = Intent(context, CaptureService::class.java).setAction(action)
            if (seconds != null) intent.putExtra(EXTRA_SECONDS, seconds)
            if (prefix != null) intent.putExtra(EXTRA_PREFIX, prefix)
            if (mode != null) intent.putExtra(EXTRA_MODE, mode)
            if (recordFirst) intent.putExtra(EXTRA_RECORD_FIRST, true)
            if (address != null) intent.putExtra(EXTRA_ADDRESS, address)
            if (action == CONNECT || action == REFERENCE_CONNECT) context.startForegroundService(intent)
            else context.startService(intent)
        }
    }

    private val worker = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    @Volatile private var device: AndroidV4Ble? = null
    private var engine: V4CaptureEngine? = null
    @Volatile private var captureJob: Job? = null
    @Volatile private var connectJob: Job? = null
    @Volatile private var referenceConnectJob: Job? = null
    @Volatile private var referenceLink: AndroidRepOneBle? = null

    // Adapter broadcasts close both links immediately; the watchdog also detects
    // missing GATT callbacks without waiting for an acquisition timeout.
    private var receiverRegistered = false
    private val adapterReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val state = intent?.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR)
            if (state == BluetoothAdapter.STATE_OFF || state == BluetoothAdapter.STATE_TURNING_OFF) {
                connectJob?.cancel()
                referenceConnectJob?.cancel()
                device?.close()
                referenceLink?.close()
                observeLinks()
            }
        }
    }

    private fun observeLinks() {
        val m5 = device
        if (m5 != null && !m5.refreshPlatformLink()) m5.close()
        val reference = referenceLink
        if (reference != null && !reference.refreshPlatformLink()) reference.close()
        val m5State = if (m5?.connected == true) "Connected"
            else if (connectJob?.isActive == true) "Connecting" else "Disconnected"
        val refState = if (reference?.connected == true) "Connected"
            else if (referenceConnectJob?.isActive == true) "Connecting" else "Disconnected"
        CaptureBus.state.update { old ->
            val lost = old.connection == "Connected" && m5State == "Disconnected"
            old.copy(connection = m5State, working = captureJob?.isActive == true,
                battery = if (m5State == "Connected") old.battery else null,
                stage = if (lost && old.stage in setOf("Preparing", "Recording", "Stopping", "Verifying", "Recovering")) "Interrupted"
                    else if (lost && old.stage in setOf("Connected", "Pending capture")) "Disconnected" else old.stage,
                detail = if (lost) "M5 link lost; reconnect to check retained original session" else old.detail,
                elapsedMs = if (lost && old.recordingSince > 0) SystemClock.elapsedRealtime() - old.recordingSince else old.elapsedMs,
                recordingSince = if (lost) 0L else old.recordingSince)
        }
        ReferenceBus.state.update { old ->
            val lost = old.connection == "Connected" && refState == "Disconnected"
            old.copy(connection = refState,
                battery = if (refState == "Connected") old.battery else null,
                stage = if (lost && old.stage == "Connected") "Disconnected" else old.stage,
                detail = if (lost) "RepOne link lost; M5 is independent" else old.detail)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "LFTVBT recording", NotificationManager.IMPORTANCE_LOW)
        )
        val filter = IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(adapterReceiver, filter, Context.RECEIVER_EXPORTED)
        else {
            @Suppress("DEPRECATION")
            registerReceiver(adapterReceiver, filter)
        }
        receiverRegistered = true
        worker.launch { while (isActive) { observeLinks(); delay(500) } }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            CONNECT -> {
                if (checkSelfPermission(if (Build.VERSION.SDK_INT >= 31)
                    Manifest.permission.BLUETOOTH_CONNECT else Manifest.permission.BLUETOOTH) !=
                    PackageManager.PERMISSION_GRANTED) {
                    publish("Error", "Bluetooth permission not granted")
                    stopSelf()
                    return START_NOT_STICKY
                }
                foreground("Connecting to M5StickS3")
                val address = intent.getStringExtra(EXTRA_ADDRESS)
                val calibration = CalibrationBus.state.value
                val previous = CaptureBus.state.value
                if (previous.stage in setOf("Interrupted", "Pending capture") && previous.device.isNotBlank() && address != previous.device) {
                    publish(previous.stage, "Reconnect the original M5 before selecting another device")
                    foreground("Original M5 session pending")
                    return START_NOT_STICKY
                }
                if (calibration.active && address != calibration.device) {
                    CalibrationBus.state.value = calibration.copy(message = "Reconnect the same M5StickS3 or cancel calibration")
                    return START_NOT_STICKY
                }
                if (address.isNullOrEmpty()) {
                    publish("Error", "No M5 device selected")
                    stopSelf()
                } else if (captureJob?.isActive != true && connectJob?.isActive != true) {
                    connectJob = worker.launch {
                        try {
                            device?.close()
                            device = null
                            publish("Connecting", "Opening M5StickS3 BLE link", address)
                            val adapter = getSystemService(BluetoothManager::class.java).adapter
                            require(adapter?.isEnabled == true) { "Bluetooth is turned off" }
                            val chosen = adapter.getRemoteDevice(address)
                            val link = AndroidV4Ble.open(this@CaptureService, chosen)
                            device = link
                            val status = link.status()
                            require(status.mode != 3 && status.mode != 4 &&
                                status.droppedBytes == 0L && status.busErrors == 0L) {
                                "Device source error: mode ${status.mode}, dropped ${status.droppedBytes}, bus ${status.busErrors}, notify ${status.notifyErrors}, command ${status.commandErrors}, produced ${status.produced}, ACKed ${status.acknowledged}"
                            }
                            val pendingFinal = status.mode == 5 &&
                                V4CaptureStore.recoveryCheckpoint(File(filesDir, "captures"), status) != null
                            if (status.mode == 1 || status.mode == 2 || pendingFinal) {
                                val source = when (status.mode) {
                                    1 -> "Interrupted session still recording"
                                    2 -> "STOPPED session retained"
                                    else -> "ACKed session needs local finalization"
                                }
                                publish("Pending capture", "$source • " +
                                    status.produced + " bytes; " + status.acknowledged + " ACKed", address)
                            } else {
                                val battery = runCatching { withTimeoutOrNull(2_000) { link.batteryLevel() } }.getOrNull()
                                CaptureBus.state.update { it.copy(battery = battery, batteryAtMs = SystemClock.elapsedRealtime()) }
                                publish("Connected", "M5 v4 • mode " + status.mode, address)
                            }
                            foreground("M5StickS3 connected")
                        } catch (ex: Exception) {
                            publish("Error", ex.message ?: "Connection failed", address)
                            foreground("M5 connection failed")
                        }
                    }
                }
            }

            REFERENCE_CONNECT -> {
                if (CalibrationBus.state.value.active) return START_NOT_STICKY
                if (checkSelfPermission(if (Build.VERSION.SDK_INT >= 31)
                    Manifest.permission.BLUETOOTH_CONNECT else Manifest.permission.BLUETOOTH) !=
                    PackageManager.PERMISSION_GRANTED) {
                    publishReference("Error", "Bluetooth permission not granted")
                    return START_NOT_STICKY
                }
                val address = intent.getStringExtra(EXTRA_ADDRESS)
                if (captureJob?.isActive == true || referenceConnectJob?.isActive == true ||
                    connectJob?.isActive == true) return START_NOT_STICKY
                if (address.isNullOrEmpty()) {
                    publishReference("Error", "No RepOne device selected")
                    return START_NOT_STICKY
                }
                foreground("Connecting to RepOne Tether")
                referenceConnectJob = worker.launch {
                    try {
                        referenceLink?.close()
                        referenceLink = null
                        publishReference("Connecting", "Opening RepOne BLE link", address)
                        val adapter = getSystemService(BluetoothManager::class.java).adapter
                        require(adapter?.isEnabled == true) { "Bluetooth is turned off" }
                        referenceLink = AndroidRepOneBle.open(
                            this@CaptureService, adapter.getRemoteDevice(address))
                        val battery = runCatching { referenceLink?.batteryLevel() }.getOrNull()
                        ReferenceBus.state.update { it.copy(battery = battery, batteryAtMs = SystemClock.elapsedRealtime()) }
                        publishReference("Connected",
                            "0273 summaries only • trajectory unavailable", address)
                        foreground("RepOne reference connected")
                    } catch (ex: Exception) {
                        publishReference("Error", ex.message ?: "RepOne connection failed", address)
                        foreground("RepOne connection failed")
                    }
                }
            }

            REFERENCE_DISCONNECT -> {
                if (CalibrationBus.state.value.active) return START_NOT_STICKY
                if (captureJob?.isActive == true || referenceConnectJob?.isActive == true) {
                    publishReference("Recording", "Finish this set before disconnect")
                } else {
                    referenceLink?.close()
                    referenceLink = null
                    publishReference("Disconnected", "RepOne reference disconnected")
                    if (device?.connected != true) {
                        stopForeground(STOP_FOREGROUND_REMOVE)
                        stopSelf()
                    }
                }
            }

            START -> {
                if (CalibrationBus.state.value.active) return START_NOT_STICKY
                if (captureJob?.isActive == true || connectJob?.isActive == true ||
                    referenceConnectJob?.isActive == true) return START_NOT_STICKY
                val link = device
                if (link?.connected != true) {
                    publish("Error", "Connect M5StickS3 before recording")
                    return START_NOT_STICKY
                }
                if (CaptureBus.state.value.stage !in setOf("Connected", "Verified")) {
                    publish(CaptureBus.state.value.stage, "Reconnect/check the original session before START")
                    return START_NOT_STICKY
                }
                val seconds = if (intent.hasExtra(EXTRA_SECONDS))
                    intent.getIntExtra(EXTRA_SECONDS, 0) else null
                if (seconds != null && seconds <= 0) {
                    publish("Error", "Timed recording requires a positive duration")
                    return START_NOT_STICKY
                }
                // Snapshot one set's annotations BEFORE starting acquisition.
                // Later edits to the reusable form must never rewrite a set.
                val trialDraft = SessionDraft.load(
                    getSharedPreferences("trial-draft-v1", Context.MODE_PRIVATE)
                )
                val validationError = trialDraft.validationError()
                if (validationError != null) {
                    publish("Error", validationError)
                    return START_NOT_STICKY
                }
                val requestedPrefix = intent.getStringExtra(EXTRA_PREFIX)
                if (requestedPrefix != null && (!requestedPrefix.matches(Regex("[A-Za-z0-9_-]{1,100}")) ||
                    File(filesDir, "captures/$requestedPrefix.result.json").exists())) return START_NOT_STICKY
                val selectedReference = if (trialDraft.useRepOne) referenceLink?.takeIf { it.connected } else null
                val recordedDraft = trialDraft.copy(useRepOne = selectedReference != null)
                publish("Preparing", "Starting raw session")
                captureJob = worker.launch {
                    val runner = V4CaptureEngine(File(filesDir, "captures")) { progress ->
                        val stage = when {
                            progress.startsWith("Recording") -> "Recording"
                            progress.startsWith("PASS") -> "Verifying"
                            progress.startsWith("FAIL") -> "Error"
                            else -> "Stopping"
                        }
                        publish(stage, progress)
                        foreground(progress)
                    }
                    engine = runner
                    publish("Preparing", "Starting raw session")
                    foreground("Preparing M5StickS3 recording")
                    val trialPrefix = requestedPrefix ?: V4CaptureStore.newPrefix()
                    val refRecorder = if (selectedReference != null)
                        RepOneSummaryRecorder(File(filesDir, "captures"), trialPrefix,
                            ReferenceBus.state.value.device, trialDraft.repetitions.toIntOrNull())
                        else null
                    var refJob: Deferred<File>? = null
                    try {
                        if (refRecorder != null && selectedReference != null) {
                            publishReference("Preparing", "Enabling RepOne summary notifications")
                            refJob = worker.async { refRecorder.capture(selectedReference, seconds) }
                            try {
                                withTimeout(12_000) { refRecorder.ready.await() }
                                publishReference("Recording", "Receiving RepOne 0273 summaries")
                            } catch (ex: Exception) {
                                publishReference("Error", "Reference unavailable: " + ex.message + "; M5 independent")
                                refRecorder.stop()
                            }
                        }
                        val result = runner.record(link, seconds, trialPrefix, trialDraft.repetitions.toIntOrNull())
                        val warning = try {
                            TrialAnnotations.write(
                                File(filesDir, "captures"),
                                result.name.removeSuffix(".result.json"),
                                recordedDraft.copy(repetitions = "")
                            )
                            null
                        } catch (ex: Exception) {
                            "Raw capture verified; trial notes not saved: " + ex.message
                        }
                        // Refresh only after the raw capture is terminal and ACKed.
                        val battery = runCatching { withTimeoutOrNull(2_000) { link.batteryLevel() } }.getOrNull()
                        CaptureBus.state.update { it.copy(battery = battery, batteryAtMs = SystemClock.elapsedRealtime()) }
                        publish("Verified", warning ?: "CRC, ACK and trial details saved",
                            resultName = result.name)
                        foreground("M5 recording verified")
                    } catch (ex: Exception) {
                        val resultFile = File(filesDir, "captures/$trialPrefix.result.json")
                        if (resultFile.isFile) runCatching { TrialAnnotations.write(File(filesDir, "captures"), trialPrefix, recordedDraft.copy(repetitions = "")) }
                        val observed = if (link.connected) runCatching { withTimeoutOrNull(2_000) { link.status() } }.getOrNull() else null
                        if (observed == null && link.connected) link.close()
                        val retained = observed != null && observed.droppedBytes == 0L && observed.busErrors == 0L &&
                            (observed.mode in setOf(1, 2) || (observed.mode == 5 && runCatching {
                                V4CaptureStore.recoveryCheckpoint(File(filesDir, "captures"), observed) != null
                            }.getOrDefault(false)))
                        publish(if (!link.connected) "Interrupted" else if (retained) "Pending capture" else "Error",
                            ex.message ?: "Recording failed", resultName = resultFile.name.takeIf { resultFile.isFile })
                        foreground("M5 capture incomplete")
                    } finally {
                        refRecorder?.stop()
                        val pending = refJob
                        if (pending != null) {
                            val outcome = try {
                                withTimeoutOrNull(5_000) { pending.await() }
                            } catch (ex: Exception) {
                                publishReference("Error", "RepOne report failed: " + ex.message)
                                null
                            }
                            if (outcome != null) {
                                val report = runCatching {
                                    JSONObject(outcome.readText(Charsets.UTF_8))
                                }.getOrNull()
                                publishReference(if (report?.optString("integrity") == "ERROR") "Error" else "Saved",
                                    (report?.optInt("summary_count") ?: 0).toString() +
                                    " summaries • " + (report?.optString("integrity") ?: "UNREADABLE"),
                                    resultName = outcome.name)
                            } else {
                                pending.cancel()
                                publishReference("Error", "Reference not finalized; M5 is independent")
                            }
                        }
                        if (selectedReference?.connected == true) {
                            val battery = runCatching { selectedReference.batteryLevel() }.getOrNull()
                            ReferenceBus.state.update { it.copy(battery = battery, batteryAtMs = SystemClock.elapsedRealtime()) }
                        }
                        engine = null
                    }
                }
            }

            RECOVER -> {
                if (CalibrationBus.state.value.active) return START_NOT_STICKY
                if (captureJob?.isActive == true || connectJob?.isActive == true) return START_NOT_STICKY
                val link = device
                if (link?.connected != true) {
                    publish("Error", "Connect to the original M5StickS3 first")
                    return START_NOT_STICKY
                }
                if (CaptureBus.state.value.stage != "Pending capture") return START_NOT_STICKY
                publish("Recovering", "Checking original session")
                captureJob = worker.launch {
                    val runner = V4CaptureEngine(File(filesDir, "captures")) { progress ->
                        publish(if (progress.startsWith("FAIL")) "Error" else "Recovering", progress)
                        foreground(progress)
                    }
                    engine = runner
                    publish("Recovering", "Stopping/replaying original session, not starting new data")
                    foreground("Recovering original M5 capture")
                    try {
                        val result = runner.recoverStopped(link)
                        val recovered = runCatching { JSONObject(result.readText()).optString("recovered_from_prefix") }.getOrDefault("")
                        if (recovered.isNotBlank()) {
                            val directory = File(filesDir, "captures")
                            TrialAnnotations.read(directory, recovered)?.let { original ->
                                runCatching { TrialAnnotations.write(directory, result.name.removeSuffix(".result.json"),
                                    original.copy(useRepOne = false), kind = if (original.exercise == "Calibration") "calibration" else "trial") }
                            }
                        }
                        publish("Verified", "Original session fully recovered • CRC and ACK verified",
                            resultName = result.name)
                        foreground("M5 stopped-session recovery verified")
                    } catch (ex: Exception) {
                        val status = runCatching { withTimeoutOrNull(2_000) { link.status() } }.getOrNull()
                        val retry = status != null && status.mode in setOf(1, 2, 5) &&
                            status.droppedBytes == 0L && status.busErrors == 0L
                        publish(if (!link.connected) "Interrupted" else if (retry) "Pending capture" else "Error",
                            ex.message ?: "Session recovery failed")
                        foreground("M5 capture recovery incomplete")
                    } finally {
                        engine = null
                    }
                }
            }

            CALIBRATION_BEGIN -> {
                if (CalibrationBus.state.value.active || captureJob?.isActive == true ||
                    connectJob?.isActive == true || referenceConnectJob?.isActive == true)
                    return START_NOT_STICKY
                val mode = intent.getStringExtra(EXTRA_MODE)
                val current = CaptureBus.state.value
                if (mode !in CalibrationQuality.poses.keys || device?.connected != true ||
                    current.stage !in setOf("Connected", "Verified") || current.device.isBlank()) {
                    CalibrationBus.state.value = CalibrationRun(message = "Connect a ready M5StickS3 first")
                    return START_NOT_STICKY
                }
                CalibrationBus.state.value = CalibrationRun(mode = requireNotNull(mode),
                    device = current.device, active = true, message = "Position the device and hold it still")
                if (intent.getBooleanExtra(EXTRA_RECORD_FIRST, false))
                    command(this, CALIBRATION_POSE)
            }

            CALIBRATION_POSE -> {
                val run = CalibrationBus.state.value
                if (!run.active || run.busy || captureJob?.isActive == true ||
                    connectJob?.isActive == true || referenceConnectJob?.isActive == true)
                    return START_NOT_STICKY
                val link = device
                val pose = run.nextPose ?: return START_NOT_STICKY
                if (link?.connected != true || CaptureBus.state.value.device != run.device ||
                    CaptureBus.state.value.stage == "Pending capture") {
                    CalibrationBus.state.value = run.copy(message =
                        "Reconnect the same M5; cancel and recover any pending source first")
                    return START_NOT_STICKY
                }
                CalibrationBus.state.value = run.copy(busy = true, message = "Hold still for five seconds")
                captureJob = worker.launch {
                    val directory = File(filesDir, "captures")
                    val prefix = V4CaptureStore.newPrefix()
                    val runner = V4CaptureEngine(directory) { progress ->
                        publish(if (progress.startsWith("Recording")) "Recording" else "Stopping", progress)
                        foreground("Calibration: $progress")
                    }
                    engine = runner
                    val resultFile = File(directory, "$prefix.result.json")
                    val draft = SessionDraft(exercise = "Calibration", orientation = pose,
                        calibrationProfile = run.group, notes = "Mode: ${run.mode}; pose: $pose")
                    var next = run.copy(busy = false)
                    try {
                        publish("Preparing", "Starting calibration pose")
                        val result = runner.record(link, 5, prefix)
                        TrialAnnotations.write(directory, prefix, draft, kind = "calibration")
                        val reading = CalibrationQuality.analyze(result)
                        val orientationWarning = if (reading.warnings.isEmpty())
                            CalibrationQuality.poseWarning(run.mode, pose, reading.direction, run.directions) else null
                        val warning = reading.warnings.joinToString("; ").ifBlank { orientationWarning.orEmpty() }
                        val accepted = warning.isBlank()
                        val report = reading.report.put("calibration_group", run.group)
                            .put("calibration_mode", run.mode.lowercase())
                            .put("calibration_pose", pose).put("pose_attempt_accepted", accepted)
                        if (accepted) {
                            next = run.accept(pose, prefix, reading.direction)
                            report.put("accepted_pose_prefixes", JSONObject(next.captures))
                                .put("guided_sequence_complete", !next.active)
                        } else {
                            next = run.copy(busy = false, message = "Raw saved; repeat pose: $warning")
                            report.put("pose_warning", warning)
                        }
                        CalibrationQuality.save(result, report)
                        publish("Verified", "Raw CRC and ACK verified; calibration QC separate",
                            resultName = result.name)
                        foreground("Calibration pose saved")
                    } catch (ex: Exception) {
                        next = run.copy(busy = false, message = "Repeat pose: " + (ex.message ?: "Capture failed"))
                        // Preserve and label any terminal evidence, including failed attempts.
                        if (resultFile.isFile && !File(directory, "$prefix.trial.json").exists())
                            runCatching { TrialAnnotations.write(directory, prefix, draft, kind = "calibration") }
                        publish(if (!link.connected) "Interrupted" else "Error", next.message,
                            resultName = resultFile.name.takeIf { resultFile.isFile })
                        foreground("Calibration pose incomplete")
                    } finally {
                        engine = null
                        CalibrationBus.state.value = next
                    }
                }
            }

            CALIBRATION_CANCEL -> {
                val run = CalibrationBus.state.value
                if (run.active && !run.busy && captureJob?.isActive != true)
                    CalibrationBus.state.value = run.copy(active = false, message = "Calibration cancelled; recorded raw poses retained")
            }

            STOP -> {
                if (CalibrationBus.state.value.active) return START_NOT_STICKY
                engine?.stop()
                if (captureJob?.isActive == true) publish("Stopping", "STOP requested; verifying raw data")
            }

            DISCONNECT -> {
                if (CalibrationBus.state.value.active) {
                    CalibrationBus.state.value = CalibrationBus.state.value.copy(message = "Cancel calibration before disconnecting")
                    return START_NOT_STICKY
                }
                if (captureJob?.isActive == true) {
                    publish(CaptureBus.state.value.stage, "Finish the active operation before disconnecting")
                } else {
                    device?.close()
                    device = null
                    publish("Disconnected", "M5StickS3 disconnected")
                    if (referenceLink?.connected != true) {
                        stopForeground(STOP_FOREGROUND_REMOVE)
                        stopSelf()
                    } else foreground("RepOne reference connected")
                }
            }
        }
        return START_NOT_STICKY
    }

    private fun publish(
        stage: String, detail: String,
        deviceName: String = CaptureBus.state.value.device,
        resultName: String? = null
    ) {
        CaptureBus.state.update { old ->
            val now = SystemClock.elapsedRealtime()
            val recording = stage == "Recording"
            val since = if (recording) old.recordingSince.takeIf { it > 0 } ?: now else 0L
            val elapsed = if (stage == "Preparing") 0L else if (old.recordingSince > 0) now - old.recordingSince else old.elapsedMs
            old.copy(stage = stage, device = deviceName, detail = detail,
                lastResult = resultName ?: old.lastResult,
                connection = if (stage == "Connecting") "Connecting" else if (device?.connected == true) "Connected" else "Disconnected",
                working = captureJob?.isActive == true || stage in setOf("Preparing", "Recording", "Stopping", "Verifying", "Recovering"),
                recordingSince = since, elapsedMs = elapsed)
        }
    }

    private fun publishReference(
        stage: String, detail: String,
        address: String = ReferenceBus.state.value.device,
        resultName: String? = null
    ) {
        ReferenceBus.state.update { old -> old.copy(stage = stage, device = address, detail = detail,
            lastReport = resultName ?: old.lastReport,
            connection = if (stage == "Connecting") "Connecting" else if (referenceLink?.connected == true) "Connected" else "Disconnected") }
    }

    private fun notification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("LFTVBT Collector")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(captureJob?.isActive == true)
            .build()
    }

    private fun foreground(text: String) {
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(
                NOTIFICATION_ID, notification(text), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
            )
        } else {
            startForeground(NOTIFICATION_ID, notification(text))
        }
    }

    override fun onDestroy() {
        engine?.stop()
        if (receiverRegistered) { unregisterReceiver(adapterReceiver); receiverRegistered = false }
        worker.cancel()
        val calibration = CalibrationBus.state.value
        if (calibration.active) CalibrationBus.state.value = calibration.copy(active = false, busy = false,
            message = "Calibration interrupted; saved raw poses retained")
        device?.close()
        device = null
        referenceLink?.close()
        referenceLink = null
        val ref = ReferenceBus.state.value
        ReferenceBus.state.value = ref.copy(stage = "Disconnected", detail = "BLE service closed", connection = "Disconnected")
        val previous = CaptureBus.state.value
        CaptureBus.state.value = previous.copy(connection = "Disconnected", working = false, recordingSince = 0L,
            stage = if (previous.stage in setOf("Connecting", "Connected", "Recording", "Stopping", "Pending capture", "Recovering", "Preparing")) "Disconnected" else previous.stage,
            detail = if (previous.working) "BLE service closed; capture not verified" else previous.detail)
        super.onDestroy()
    }
}