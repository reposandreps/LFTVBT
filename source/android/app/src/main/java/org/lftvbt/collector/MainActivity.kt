package org.lftvbt.collector

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

import android.content.SharedPreferences
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.withFrameNanos
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.produceState
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.style.TextAlign
import android.os.SystemClock
import kotlinx.coroutines.delay
import kotlin.math.PI
import kotlin.math.sin
import kotlin.math.roundToInt

private val Navy = Color(0xFF001C35)
private val Panel = Color(0xFF062B47)
private val Cyan = Color(0xFF00B9F4)
private val Yellow = Color(0xFFFFDF5A)
private val Light = Color(0xFFF0F8FF)
private val Subtle = Color(0xFFB5CEDD)
private val Green = Color(0xFF5EE6A2)
private val Red = Color(0xFFFF777C)
private val Border = Color(0xFF20516D)
private val Background = Color(0xFF00182D)

private val palette = darkColorScheme(
    primary = Cyan, onPrimary = Navy, secondary = Yellow, onSecondary = Navy,
    background = Background, onBackground = Light, surface = Navy, onSurface = Light,
    surfaceVariant = Panel, onSurfaceVariant = Subtle, outline = Border, error = Red
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.rgb(0, 28, 53)
        window.navigationBarColor = android.graphics.Color.rgb(0, 28, 53)
        setContent { MaterialTheme(colorScheme = palette) { LaunchScreen() } }
    }
}

internal data class SessionDraft(
    val exercise: String = "",
    val loadKg: String = "",
    val repetitions: String = "",
    val mountPosition: String = "",
    val orientation: String = "Screen up",
    val calibrationProfile: String = "",
    val notes: String = "",
    val useRepOne: Boolean = false,
    val setNumber: String = "",
    val rpe: String = ""
) {
    /** Match the desktop annotation validator's field limits and numeric bounds. */
    fun validationError(): String? {
        val limits = listOf(
            "Exercise" to (exercise to 100),
            "Mount" to (mountPosition to 100),
            "Orientation" to (orientation to 100),
            "Calibration profile" to (calibrationProfile to 500),
            "Notes" to (notes to 1500)
        )
        for ((name, pair) in limits) {
            val (value, maximum) = pair
            if (value.length > maximum || '\u0000' in value) {
                return "$name exceeds the supported text limit"
            }
        }
        if (loadKg.isNotBlank()) {
            val value = loadKg.trim().replace(',', '.').toDoubleOrNull()
            if (value == null || !value.isFinite() || value < 0.0 || value > 1000.0) {
                return "Load must be between 0 and 1000 kg"
            }
        }
        if (repetitions.isNotBlank()) {
            val value = repetitions.trim().toIntOrNull()
            if (value == null || value !in 0..200) {
                return "Repetitions must be a whole number between 0 and 200"
            }
        }
        if (setNumber.isNotBlank() && (setNumber.toIntOrNull() ?: 0) !in 1..9999)
            return "Set number must be a whole number between 1 and 9999"
        if (rpe.isNotBlank()) {
            val value = rpe.trim().replace(',', '.').toDoubleOrNull()
            if (value == null || !value.isFinite() || value !in 1.0..10.0)
                return "RPE must be between 1 and 10"
        }
        return null
    }

    fun save(prefs: SharedPreferences) {
        require(validationError() == null) { "Invalid trial draft" }
        prefs.edit().putString("exercise", exercise.trim())
            .putString("loadKg", loadKg.trim().replace(',', '.'))
            .putString("repetitions", repetitions.trim())
            .putString("mountPosition", mountPosition.trim())
            .putString("orientation", orientation.trim())
            .putString("calibrationProfile", calibrationProfile.trim())
            .putString("notes", notes.trim())
            .putString("setNumber", setNumber.trim()).putString("rpe", rpe.trim().replace(',', '.'))
            .putBoolean("useRepOne", useRepOne).apply()
    }

    companion object {
        fun load(prefs: SharedPreferences): SessionDraft = SessionDraft(
            exercise = prefs.getString("exercise", "") ?: "",
            loadKg = prefs.getString("loadKg", "") ?: "",
            repetitions = prefs.getString("repetitions", "") ?: "",
            mountPosition = prefs.getString("mountPosition", "") ?: "",
            orientation = prefs.getString("orientation", "Screen up") ?: "Screen up",
            calibrationProfile = prefs.getString("calibrationProfile", "") ?: "",
            notes = prefs.getString("notes", "") ?: "",
            useRepOne = prefs.getBoolean("useRepOne", false),
            setNumber = prefs.getString("setNumber", "") ?: "",
            rpe = prefs.getString("rpe", "") ?: ""
        )
    }
}

@Composable
private fun Wordmark(size: Int = 30) {
    Text(buildAnnotatedString {
        withStyle(SpanStyle(color = Cyan)) { append("LFT") }
        withStyle(SpanStyle(color = Yellow)) { append("VBT") }
    }, fontSize = size.sp, fontWeight = FontWeight.Black, letterSpacing = (-1).sp)
}

@Composable
private fun LaunchScreen() {
    var shown by rememberSaveable { mutableStateOf(false) }
    var age by remember { mutableStateOf(0L) }
    if (!shown) {
        LaunchedEffect(Unit) {
            if (android.animation.ValueAnimator.areAnimatorsEnabled()) {
                val start = withFrameNanos { it }
                while (age < 680) age = withFrameNanos { (it - start) / 1_000_000 }
            }
            delay(if (android.animation.ValueAnimator.areAnimatorsEnabled()) 1120 else 400)
            shown = true
        }
        Box(Modifier.fillMaxSize().background(Navy).clickable { shown = true },
            contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Canvas(Modifier.width(210.dp).height(80.dp)) {
                    val rests = listOf(15, 23, 30, 35, 28, 20)
                    val width = size.width / 7.5f
                    val gap = (size.width - width * 6) / 5
                    val scale = size.height / 43f
                    rests.forEachIndexed { i, rest ->
                        val phase = age - i * 65
                        val wave = if (phase > 0 && phase < 355)
                            (8 * sin(PI * phase / 355)).roundToInt() else 0
                        val height = (rest + wave) * scale
                        drawRoundRect(if (i == 5) Yellow else Cyan,
                            topLeft = Offset(i * (width + gap), size.height - height),
                            size = Size(width, height), cornerRadius = CornerRadius(3.dp.toPx()))
                    }
                }
                Wordmark(66)
                Text("BY LIFTALYTICS", color = Subtle, letterSpacing = 2.sp,
                    fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            }
        }
    } else CollectorApp()
}

private fun elapsedLabel(milliseconds: Long): String {
    val seconds = (milliseconds.coerceAtLeast(0L)) / 1000
    return "%02d:%02d".format(seconds / 60, seconds % 60)
}

@Composable
private fun ConnectionMarker(name: String, connection: String, modifier: Modifier = Modifier, battery: Int? = null, batteryAtMs: Long = 0L) {
    val color = when (connection) { "Connected" -> Green; "Connecting" -> Yellow; else -> Red }
    Row(modifier.background(Background, RoundedCornerShape(9.dp)).padding(9.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
        Box(Modifier.size(11.dp).background(color, RoundedCornerShape(50)))
        Text("$name · $connection", color = color, fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        val level = DeviceTelemetry.batteryLabel(connection, battery, batteryAtMs, SystemClock.elapsedRealtime())
        Text(level, color = if (battery != null && battery <= 20) Yellow else Light, fontSize = 13.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun CollectorApp() {
    val context = LocalContext.current
    val prefs = remember(context) { context.getSharedPreferences("trial-draft-v1", Context.MODE_PRIVATE) }
    var draft by remember { mutableStateOf(SessionDraft.load(prefs)) }
    var tab by rememberSaveable { mutableStateOf(0) }
    var feedback by remember { mutableStateOf("") }
    var exportBusy by remember { mutableStateOf(false) }
    val capture by CaptureBus.state.collectAsState()
    val reference by ReferenceBus.state.collectAsState()
    val calibration by CalibrationBus.state.collectAsState()
    var seenResult by rememberSaveable { mutableStateOf(capture.lastResult) }
    LaunchedEffect(capture.lastResult) {
        if (capture.lastResult.isNotEmpty() && seenResult != capture.lastResult) {
            seenResult = capture.lastResult
            val prefix = capture.lastResult.removeSuffix(".result.json")
            val saved = withContext(Dispatchers.IO) {
                TrialAnnotations.read(File(context.filesDir, "captures"), prefix)
            }
            if (saved != null && saved.exercise != "Calibration" && capture.stage == "Verified") {
                draft = draft.copy(setNumber = "", repetitions = "", rpe = "", notes = "")
                if (draft.validationError() == null) draft.save(prefs)
            }
        }
    }
    var restSince by rememberSaveable { mutableStateOf(0L) }
    var restElapsed by remember { mutableStateOf(0L) }
    LaunchedEffect(restSince) {
        restElapsed = 0L
        while (restSince > 0L) { restElapsed = (SystemClock.elapsedRealtime() - restSince).coerceAtLeast(0L); delay(250) }
    }
    LaunchedEffect(capture.working, calibration.active) { if (capture.working || calibration.active) restSince = 0L }
    var elapsed by remember { mutableStateOf(capture.elapsedMs) }
    LaunchedEffect(capture.recordingSince, capture.elapsedMs) {
        elapsed = capture.elapsedMs
        if (capture.recordingSince > 0) while (true) {
            elapsed = SystemClock.elapsedRealtime() - capture.recordingSince
            delay(250)
        }
    }
    val tabs = listOf("Session", "Calibration", "Recordings")
    val stateHolder = rememberSaveableStateHolder()
    Scaffold(
        containerColor = Background,
        topBar = {
            Column(Modifier.background(Navy).statusBarsPadding().padding(horizontal = 12.dp, vertical = 9.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically) {
                    Column { Wordmark(); Text("BY LIFTALYTICS", fontSize = 11.sp, color = Cyan,
                        letterSpacing = 1.sp, fontWeight = FontWeight.Bold) }
                    Text("Experimental", color = Subtle, fontSize = 12.sp)
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                    ConnectionMarker("M5", capture.connection, Modifier.weight(1f), capture.battery, capture.batteryAtMs)
                    if (draft.useRepOne || reference.connection != "Disconnected")
                        ConnectionMarker("RepOne", reference.connection, Modifier.weight(1f), reference.battery, reference.batteryAtMs)
                }
                if (capture.working || capture.stage in setOf("Interrupted", "Pending capture")) {
                    val text = when {
                        calibration.busy -> "● Calibration recording"
                        capture.stage == "Recording" -> "● RECORDING · " + elapsedLabel(elapsed)
                        capture.stage == "Pending capture" || capture.stage == "Interrupted" -> "Original M5 session pending"
                        else -> capture.stage + "…"
                    }
                    val color = if (capture.stage == "Recording" || calibration.busy) Red else Yellow
                    Row(Modifier.fillMaxWidth().background(Panel, RoundedCornerShape(9.dp)).padding(8.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text(text, color = color, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                        if (tab != (if (calibration.busy) 1 else 0))
                            TextButton(onClick = { tab = if (calibration.busy) 1 else 0 }, enabled = !exportBusy) {
                                Text("View", color = color)
                            }
                    }
                }
            }
        },
        bottomBar = {
            Row(Modifier.background(Navy).navigationBarsPadding().padding(6.dp).fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                tabs.forEachIndexed { index, label ->
                    val active = tab == index
                    Button(onClick = { tab = index }, enabled = !exportBusy || active,
                        modifier = Modifier.weight(1f).heightIn(min = 60.dp),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 3.dp, vertical = 8.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (active) Panel else Navy,
                            contentColor = if (active) Cyan else Subtle)) {
                        Text(label, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    ) { inset ->
        stateHolder.SaveableStateProvider(tab) {
            Column(Modifier.fillMaxSize().padding(inset).verticalScroll(rememberScrollState())
                .padding(horizontal = 12.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                when (tab) {
                    0 -> SessionScreen(draft, { draft = it; feedback = "" }, feedback,
                        onSaveDraft = {
                            val error = draft.validationError()
                            if (error != null) feedback = error
                            else { draft.save(prefs); feedback = "Draft saved" }
                        }, elapsedMs = elapsed, restSince = restSince, restElapsed = restElapsed,
                        onRest = { restSince = if (restSince == 0L) SystemClock.elapsedRealtime() else 0L },
                        cancelRest = { restSince = 0L })
                    1 -> CalibrationScreen()
                    else -> RecordingsScreen { exportBusy = it }
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}

@Composable
private fun SectionCard(title: String, modifier: Modifier = Modifier.fillMaxWidth(),
                        accent: Color = Border, content: @Composable () -> Unit) {
    Card(colors = CardDefaults.cardColors(containerColor = Panel), modifier = modifier,
        shape = RoundedCornerShape(13.dp), border = androidx.compose.foundation.BorderStroke(1.dp, accent)) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            if (title.isNotBlank()) Text(title, fontWeight = FontWeight.Bold, fontSize = 20.sp, color = Light)
            content()
        }
    }
}

@Composable
private fun SecondaryText(text: String) {
    Text(text, fontSize = 14.sp, color = Subtle, lineHeight = 19.sp)
}

@Composable
private fun Fold(title: String, content: @Composable () -> Unit) {
    var expanded by rememberSaveable { mutableStateOf(false) }
    OutlinedButton(onClick = { expanded = !expanded }, modifier = Modifier.fillMaxWidth().heightIn(min = 54.dp),
        shape = RoundedCornerShape(9.dp)) {
        Text(title, Modifier.weight(1f), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        Text(if (expanded) "▴" else "▾", color = Cyan)
    }
    if (expanded) content()
}

@Composable
private fun GymButton(label: String, enabled: Boolean = true, primary: Boolean = false,
                      stop: Boolean = false, modifier: Modifier = Modifier.fillMaxWidth(),
                      onClick: () -> Unit) {
    Button(onClick = onClick, enabled = enabled,
        modifier = modifier.heightIn(min = if (primary || stop) 64.dp else 50.dp),
        shape = RoundedCornerShape(10.dp), contentPadding = PaddingValues(horizontal = 7.dp, vertical = 10.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = if (stop) Red else if (primary) Yellow else Cyan,
            contentColor = Navy, disabledContainerColor = Color(0xFF12334A), disabledContentColor = Subtle)) {
        Text(label, fontSize = if (primary || stop) 18.sp else 15.sp, fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center)
    }
}

@Composable
private fun SessionScreen(
    draft: SessionDraft,
    onDraftChange: (SessionDraft) -> Unit,
    feedback: String,
    onSaveDraft: () -> Unit,
    elapsedMs: Long, restSince: Long, restElapsed: Long, onRest: () -> Unit, cancelRest: () -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val capture by CaptureBus.state.collectAsState()
    val reference by ReferenceBus.state.collectAsState()
    val calibration by CalibrationBus.state.collectAsState()
    val connectionHistory = remember(context) { context.getSharedPreferences("connection-history-v1", Context.MODE_PRIVATE) }
    var knownM5 by remember { mutableStateOf(connectionHistory.getString("m5", "").orEmpty()) }
    var knownRef by remember { mutableStateOf(connectionHistory.getString("repone", "").orEmpty()) }
    LaunchedEffect(capture.connection, capture.device, reference.connection, reference.device) {
        if (capture.connection == "Connected" && capture.device.isNotBlank()) {
            knownM5 = capture.device
            connectionHistory.edit().putString("m5", knownM5).apply()
        }
        if (reference.connection == "Connected" && reference.device.isNotBlank()) {
            knownRef = reference.device
            connectionHistory.edit().putString("repone", knownRef).apply()
        }
    }
    val m5Address = capture.device.ifBlank { knownM5 }
    val refAddress = reference.device.ifBlank { knownRef }
    var m5Picker by rememberSaveable { mutableStateOf(false) }
    var refPicker by rememberSaveable { mutableStateOf(false) }
    var referenceDiscovered by remember { mutableStateOf<List<RepOneDiscovery.Candidate>>(emptyList()) }
    var referenceScanning by remember { mutableStateOf(false) }
    var referenceScanFeedback by remember { mutableStateOf("") }
    val scanRepOne: () -> Unit = {
        scope.launch {
            refPicker = true
            referenceScanning = true
            referenceScanFeedback = "Scanning for RepOne Tether…"
            referenceDiscovered = emptyList()
            try {
                referenceDiscovered = RepOneDiscovery.scan(context)
                referenceScanFeedback = if (referenceDiscovered.isEmpty())
                    "No RepOne found. Pull the cord once to wake it; disconnect RepOne Personal before scanning again."
                else "Select the RepOne Tether to connect"
            } catch (ex: Exception) {
                referenceScanFeedback = ex.message ?: "RepOne scan failed"
            } finally { referenceScanning = false }
        }
    }
    var discovered by remember { mutableStateOf<List<M5Discovery.Candidate>>(emptyList()) }
    var scanning by remember { mutableStateOf(false) }
    var scanFeedback by remember { mutableStateOf("") }
    val doScan: () -> Unit = {
        scope.launch {
            m5Picker = true
            scanning = true
            scanFeedback = "Scanning for M5 v4 service…"
            discovered = emptyList()
            try {
                discovered = M5Discovery.scan(context)
                scanFeedback = if (discovered.isEmpty()) "No M5StickS3 found" else
                    "Select an M5StickS3 to connect"
            } catch (ex: Exception) {
                scanFeedback = ex.message ?: "Bluetooth scan failed"
            } finally { scanning = false }
        }
    }
    var reconnectM5AfterPermission by remember { mutableStateOf(false) }
    var reconnectRefAfterPermission by remember { mutableStateOf(false) }
    val permissionRequest = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { values ->
        val required = if (Build.VERSION.SDK_INT >= 31) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        if (required.all { values[it] == true }) {
            if (reconnectM5AfterPermission && m5Address.isNotBlank()) CaptureService.command(context, CaptureService.CONNECT, m5Address)
            else doScan()
        } else {
            scanFeedback = if (Build.VERSION.SDK_INT >= 31)
                "Nearby devices permission is required for Bluetooth"
            else "Location permission is required for BLE scans on Android 11; also enable phone Location"
        }
    }

    val referencePermissionRequest = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { values ->
        val required = if (Build.VERSION.SDK_INT >= 31) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        if (required.all { values[it] == true }) {
            if (reconnectRefAfterPermission && refAddress.isNotBlank()) CaptureService.command(context, CaptureService.REFERENCE_CONNECT, refAddress)
            else scanRepOne()
        }
        else referenceScanFeedback = "Bluetooth scan permission is required for RepOne"
    }

    val requiredPermissions = if (Build.VERSION.SDK_INT >= 31)
        arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
    else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
    val requestM5: (Boolean) -> Unit = { reconnect ->
        reconnectM5AfterPermission = reconnect
        if (requiredPermissions.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }) {
            if (reconnect && m5Address.isNotBlank()) CaptureService.command(context, CaptureService.CONNECT, m5Address)
            else doScan()
        } else permissionRequest.launch(requiredPermissions)
    }
    val requestRef: (Boolean) -> Unit = { reconnect ->
        reconnectRefAfterPermission = reconnect
        if (requiredPermissions.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }) {
            if (reconnect && refAddress.isNotBlank()) CaptureService.command(context, CaptureService.REFERENCE_CONNECT, refAddress)
            else scanRepOne()
        } else referencePermissionRequest.launch(requiredPermissions)
    }
    var timed by rememberSaveable { mutableStateOf(false) }
    var seconds by rememberSaveable { mutableStateOf("60") }
    var startFeedback by remember { mutableStateOf("") }
    val requestedSeconds = if (timed) seconds.toIntOrNull() else null
    val validDuration = !timed || (requestedSeconds != null && requestedSeconds > 0)
    val busy = capture.working || capture.stage in setOf("Preparing", "Recording", "Stopping", "Verifying", "Recovering")
    val pending = capture.stage in setOf("Interrupted", "Pending capture")
    val ready = capture.connection == "Connected" && capture.stage in setOf("Connected", "Verified") &&
        !busy && !calibration.active && reference.connection != "Connecting"
    val suggested by produceState(1, draft.exercise, capture.lastResult) {
        value = withContext(Dispatchers.IO) { TrialAnnotations.suggestNumber(File(context.filesDir, "captures"), draft.exercise) }
    }
    val number = draft.setNumber.ifBlank { suggested.toString() }
    var cameraOpen by remember { mutableStateOf(false) }
    var cameraFront by rememberSaveable { mutableStateOf(false) }
    val videoController = remember { SetVideoController(context.applicationContext) }
    var autoGallery by remember { mutableStateOf(GalleryVideos.autoEnabled(context)) }
    val cameraPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) { cameraOpen = true }
        else startFeedback = "Camera permission denied · sensor-only recording is available"
    }
    val openCamera: () -> Unit = {
        if (context.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            cameraOpen = true
        } else cameraPermission.launch(Manifest.permission.CAMERA)
    }
    fun startSet(recorder: androidx.camera.video.Recorder? = null, front: Boolean = false, fps: Int = 60, withVideo: Boolean = false): Boolean {
        if (!ready || !validDuration) return false
        val snapshot = draft.copy(setNumber = number)
        val error = snapshot.validationError()
        if (error != null) { startFeedback = error; return false }
        snapshot.save(context.getSharedPreferences("trial-draft-v1", Context.MODE_PRIVATE))
        startFeedback = ""; cancelRest()
        val prefix = V4CaptureStore.newPrefix()
        if (withVideo) runCatching { videoController.begin(prefix, recorder, front, fps) }
            .onFailure { startFeedback = "Camera error · M5 recording remains independent" }
        CaptureService.command(context, CaptureService.START, seconds = requestedSeconds, prefix = prefix)
        return true
    }
    if (cameraOpen) CameraPanel(capture, reference, draft.useRepOne, elapsedMs, ready && validDuration, videoController,
        front = cameraFront, autoGallery = autoGallery, onFlip = { cameraFront = !cameraFront },
        onStart = { recorder, front, fps -> startSet(recorder, front, fps, true) },
        onStop = { CaptureService.command(context, CaptureService.STOP) },
        onClose = { cameraOpen = false })
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically) {
        Text("Session", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Light)
        Text("Next · set $number", fontSize = 14.sp, color = Subtle)
        OutlinedButton(onClick = openCamera, enabled = !busy && !pending && !calibration.active,
            modifier = Modifier.heightIn(min = 48.dp)) { Text("Camera") }
    }
    val resting = restSince > 0 && !busy && !pending && !calibration.active
    val stageLabel = if (resting) "Resting" else when (capture.stage) {
        "Recording" -> "Recording"
        "Preparing" -> "Preparing…"
        "Stopping", "Verifying" -> "Verifying…"
        "Pending capture", "Interrupted" -> "Interrupted"
        "Recovering" -> "Recovering…"
        "Error" -> "Capture error"
        "Verified" -> "✓ Saved"
        else -> if (capture.connection == "Connected") "Ready" else "Connect M5"
    }
    val accent = if (resting) Cyan else when (capture.stage) {
        "Recording", "Error" -> Red
        "Interrupted", "Pending capture", "Stopping", "Recovering", "Verifying" -> Yellow
        "Verified" -> Green
        else -> Cyan
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(9.dp)) {
        SectionCard("", Modifier.weight(1f), accent) {
            Text(stageLabel, fontSize = 23.sp, fontWeight = FontWeight.Black, color = accent)
            Text(elapsedLabel(if (resting) restElapsed else elapsedMs), fontSize = 35.sp, fontWeight = FontWeight.Bold, color = Light)
            val description = when {
                resting -> "Time since rest started"
                calibration.active -> "Finish or cancel calibration"
                pending -> "Reconnect to check original data"
                capture.stage == "Recording" -> if (draft.useRepOne && reference.connection != "Connected")
                    "M5 recording · reference offline" else "Raw M5 recording"
                capture.stage == "Verified" -> "M5 source verified"
                capture.stage == "Error" -> "See device details; reconnect"
                busy -> capture.stage
                draft.useRepOne && reference.connection != "Connected" -> "Reference offline · M5 only"
                else -> if (capture.connection == "Connected") "Ready for next set" else "Connect your sensor"
            }
            SecondaryText(description)
            if (pending) {
                GymButton("Stop & recover original", enabled = capture.stage == "Pending capture" &&
                    capture.connection == "Connected" && !busy && !calibration.active, primary = true) {
                    CaptureService.command(context, CaptureService.RECOVER)
                }
            } else if (capture.stage == "Recording" && !calibration.active) {
                GymButton("Stop & verify", stop = true) { CaptureService.command(context, CaptureService.STOP) }
            } else {
                GymButton(if (busy) stageLabel else "Start recording", enabled = ready && validDuration,
                    primary = true) {
                    startSet()
                }
            }
            if (!busy && !pending && !calibration.active) {
                OutlinedButton(onClick = onRest, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                    Text(if (resting) "End rest" else "Start rest", fontWeight = FontWeight.Bold)
                }
            }
            if (startFeedback.isNotEmpty()) Text(startFeedback, color = Yellow, fontSize = 14.sp)
        }
        SectionCard("Devices", Modifier.weight(1f)) {
            Text("M5StickS3", fontWeight = FontWeight.Bold, color = Light, fontSize = 16.sp)
            GymButton(DeviceControl.label(capture.connection, scanning, m5Address.isNotBlank()),
                enabled = !scanning && !busy && capture.connection != "Connecting" &&
                    reference.connection != "Connecting" && !referenceScanning &&
                    (capture.connection != "Connected" || !calibration.active)) {
                if (capture.connection == "Connected") {
                    m5Picker = false
                    CaptureService.command(context, CaptureService.DISCONNECT)
                } else {
                    m5Picker = false
                    requestM5(m5Address.isNotBlank())
                }
            }
            HorizontalDivider(color = Border)
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = draft.useRepOne, enabled = !busy && !calibration.active,
                    onCheckedChange = {
                        if (!it && reference.connection != "Disconnected")
                            CaptureService.command(context, CaptureService.REFERENCE_DISCONNECT)
                        onDraftChange(draft.copy(useRepOne = it))
                    })
                Text("RepOne reference", fontSize = 14.sp, color = Light, modifier = Modifier.weight(1f))
            }
            if (draft.useRepOne) {
                Text("RepOne Tether", color = Light, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                GymButton(DeviceControl.label(reference.connection, referenceScanning, refAddress.isNotBlank()),
                    enabled = !busy && !calibration.active && !referenceScanning &&
                        reference.connection != "Connecting" && capture.connection != "Connecting" && !scanning) {
                    if (reference.connection == "Connected") {
                        refPicker = false
                        CaptureService.command(context, CaptureService.REFERENCE_DISCONNECT)
                    } else {
                        refPicker = false
                        requestRef(refAddress.isNotBlank())
                    }
                }
            }
        }
    }
    // One primary connection action per device. Discovery is secondary and
    // cannot switch the M5 during an outstanding original-session recovery.
    if (capture.connection != "Connected" && !pending && !calibration.active) {
        OutlinedButton(onClick = { m5Picker = !m5Picker }, enabled = !busy,
            modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp), shape = RoundedCornerShape(9.dp)) {
            Text("Choose M5 device", Modifier.weight(1f)); Text(if (m5Picker) "▴" else "▾", color = Cyan)
        }
        if (m5Picker) SectionCard("") {
            if (scanFeedback.isNotEmpty()) SecondaryText(scanFeedback)
            GymButton(if (scanning) "Scanning…" else "Scan for M5", enabled = !busy && !scanning &&
                capture.connection != "Connecting" && reference.connection != "Connecting") { requestM5(false) }
            discovered.forEach { candidate ->
                GymButton(candidate.name + " · " + candidate.address.takeLast(5),
                    enabled = !busy && !scanning && capture.connection != "Connecting" && reference.connection != "Connecting") {
                    m5Picker = false
                    CaptureService.command(context, CaptureService.CONNECT, candidate.address)
                }
            }
        }
    }
    if (draft.useRepOne && reference.connection != "Connected" && !calibration.active) {
        OutlinedButton(onClick = { refPicker = !refPicker }, enabled = !busy,
            modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp), shape = RoundedCornerShape(9.dp)) {
            Text("Choose reference device", Modifier.weight(1f)); Text(if (refPicker) "▴" else "▾", color = Cyan)
        }
        if (refPicker) SectionCard("") {
            if (referenceScanFeedback.isNotEmpty()) SecondaryText(referenceScanFeedback)
            GymButton(if (referenceScanning) "Scanning…" else "Scan for RepOne", enabled = !busy && !referenceScanning &&
                reference.connection != "Connecting" && capture.connection != "Connecting") { requestRef(false) }
            referenceDiscovered.forEach { candidate ->
                GymButton(candidate.name + " · " + candidate.address.takeLast(5),
                    enabled = !busy && !referenceScanning && reference.connection != "Connecting" && capture.connection != "Connecting") {
                    refPicker = false
                    CaptureService.command(context, CaptureService.REFERENCE_CONNECT, candidate.address)
                }
            }
        }
    }
    if (capture.stage == "Error" || pending || capture.stage == "Interrupted")
        Text(capture.detail, color = Yellow, fontSize = 14.sp)
    if (draft.useRepOne && reference.connection == "Disconnected" && reference.stage == "Error") {
        Text("Pull the RepOne cord once to wake it, then reconnect.", color = Yellow, fontSize = 14.sp)
        Fold("Reference connection details") { SecondaryText(reference.detail) }
    }
    SectionCard("Next set") {
        ExerciseField(draft.exercise, enabled = !busy && !pending) {
            onDraftChange(draft.copy(exercise = it, setNumber = ""))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            DetailField("Weight (kg)", draft.loadKg, Modifier.weight(1f), KeyboardType.Decimal,
                enabled = !busy && !pending) { onDraftChange(draft.copy(loadKg = it)) }
            DetailField("Expected reps (optional)", draft.repetitions, Modifier.weight(1f), KeyboardType.Number,
                enabled = !busy && !pending) { onDraftChange(draft.copy(repetitions = it)) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            DetailField("Set number", number, Modifier.weight(1f), KeyboardType.Number,
                enabled = !busy && !pending) { onDraftChange(draft.copy(setNumber = it)) }
            DetailField("RPE (optional)", draft.rpe, Modifier.weight(1f), KeyboardType.Decimal,
                enabled = !busy && !pending) { onDraftChange(draft.copy(rpe = it)) }
        }
        Fold("Recording options") {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = autoGallery, enabled = !busy && !pending, onCheckedChange = {
                    autoGallery = it; GalleryVideos.setAutoEnabled(context, it)
                })
                Text("Automatically save videos to Gallery", color = Light, modifier = Modifier.weight(1f))
            }
            SecondaryText("LFTVBT album · gallery/cloud photo backup settings apply. Private original retained.")
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { timed = false }, enabled = !busy && !pending,
                    modifier = Modifier.weight(1f).heightIn(min = 52.dp)) { Text(if (!timed) "✓ Open-ended" else "Open-ended") }
                OutlinedButton(onClick = { timed = true }, enabled = !busy && !pending,
                    modifier = Modifier.weight(1f).heightIn(min = 52.dp)) { Text(if (timed) "✓ Timed" else "Timed") }
            }
            if (timed) DetailField("Duration (seconds)", seconds, keyboard = KeyboardType.Number,
                enabled = !busy && !pending) { seconds = it.take(9) }
            if (!validDuration) Text("Enter a positive number of seconds", color = Yellow)
            DetailField("Mount position", draft.mountPosition, enabled = !busy && !pending) { onDraftChange(draft.copy(mountPosition = it)) }
            DetailField("Device orientation", draft.orientation, enabled = !busy && !pending) { onDraftChange(draft.copy(orientation = it)) }
            DetailField("Calibration profile", draft.calibrationProfile, enabled = !busy && !pending) { onDraftChange(draft.copy(calibrationProfile = it)) }
            DetailField("Notes", draft.notes, singleLine = false, enabled = !busy && !pending) { onDraftChange(draft.copy(notes = it)) }
            GymButton("Save details draft", enabled = !busy && !pending, onClick = onSaveDraft)
            if (feedback.isNotEmpty()) Text(feedback, color = Yellow)
        }
        SecondaryText(if (timed) "Timed · ${requestedSeconds ?: 0} s" else "Open-ended")
    }
    Fold("Device & capture details") {
        SecondaryText("M5: ${capture.stage} · ${capture.detail}")
        if (capture.device.isNotBlank()) SecondaryText(capture.device)
        if (draft.useRepOne) {
            SecondaryText("RepOne: ${reference.stage} · ${reference.detail}")
            SecondaryText("Stock 0273 summaries only. Disconnect RepOne Personal first. No qualified bulk trajectories or exact synchronization.")
        }
    }
}

@Composable
private fun ExerciseField(value: String, enabled: Boolean = true, onChange: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box(Modifier.fillMaxWidth()) {
        OutlinedButton(onClick = { expanded = true }, enabled = enabled,
            modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp), shape = RoundedCornerShape(9.dp)) {
            Text(value.ifBlank { "Exercise" }, Modifier.weight(1f), fontSize = 18.sp)
            Text("▾", color = Cyan)
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            listOf("Squat", "Bench press", "Deadlift", "OHP", "Pendlay row", "Other").forEach { name ->
                DropdownMenuItem(text = { Text(name, fontSize = 18.sp) },
                    onClick = { onChange(name); expanded = false })
            }
        }
    }
    if (value.isNotBlank() && value !in listOf("Squat", "Bench press", "Deadlift", "OHP", "Pendlay row"))
        DetailField("Exercise name", if (value == "Other") "" else value, enabled = enabled, onChange = onChange)
}

@Composable
private fun DetailField(
    label: String,
    value: String,
    modifier: Modifier = Modifier.fillMaxWidth(),
    keyboard: KeyboardType = KeyboardType.Text,
    singleLine: Boolean = true,
    enabled: Boolean = true,
    onChange: (String) -> Unit
) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) },
        modifier = modifier.heightIn(min = 58.dp), keyboardOptions = KeyboardOptions(keyboardType = keyboard),
        enabled = enabled, textStyle = MaterialTheme.typography.bodyLarge.copy(fontSize = 19.sp),
        singleLine = singleLine, minLines = if (singleLine) 1 else 3
    )
}

private val poseInstructions = mapOf(
    "back" to "Lay the back flat on a stable surface, screen up.",
    "long_edge" to "Rest on the long edge, screen toward you, blue button right.",
    "short_edge" to "Rest on the short edge, screen toward you, blue button high.",
    "opposite_back" to "Turn over, screen down, back facing up. Rest securely.",
    "opposite_long_edge" to "Rest on the opposite long edge, screen toward you, blue button left.",
    "opposite_short_edge" to "Rest on the opposite short edge, screen toward you, blue button low."
)

@Composable
private fun PoseIllustration(pose: String, modifier: Modifier = Modifier) {
    val angle = when (pose) { "short_edge" -> -90f; "opposite_short_edge" -> 90f; "opposite_long_edge" -> 180f; else -> 0f }
    val flat = pose in setOf("back", "opposite_back")
    Canvas(modifier.fillMaxWidth().height(155.dp)) {
        // Same 466:232 case proportions as the firmware preview; only uniform scaling.
        val bodyWidth = minOf(size.width * .72f, size.height * .86f)
        val bodyHeight = bodyWidth * 232f / 466f
        val base = size.height * .91f
        val center = Offset(size.width / 2f, if (flat) size.height / 2f else base -
            (if (angle == 90f || angle == -90f) bodyWidth else bodyHeight) / 2f)
        if (flat) drawRoundRect(Border, Offset(center.x - bodyWidth * .68f, center.y - bodyHeight * .85f),
            Size(bodyWidth * 1.36f, bodyHeight * 1.7f), CornerRadius(7.dp.toPx()), style = Stroke(1.dp.toPx()))
        else drawLine(Cyan, Offset(size.width * .12f, base), Offset(size.width * .88f, base), 2.dp.toPx())
        rotate(angle, center) {
            val x = center.x - bodyWidth / 2f
            val y = center.y - bodyHeight / 2f
            val scale = bodyWidth / 466f
            fun rect(color: Color, rx: Float, ry: Float, w: Float, h: Float, radius: Float) {
                drawRoundRect(color, Offset(x + rx * scale, y + ry * scale),
                    Size(w * scale, h * scale), CornerRadius(radius * scale))
            }
            rect(Color(0xFF56616A), 0f, 0f, 466f, 232f, 31f)
            rect(Color(0xFF30363D), 4f, 4f, 458f, 224f, 28f)
            if (pose == "opposite_back") {
                rect(Color(0xFF252B32), 39f, 34f, 388f, 164f, 20f)
            } else {
                rect(Color(0xFF101A23), 36f, 34f, 264f, 159f, 10f)
                rect(Navy, 42f, 40f, 252f, 147f, 9f)
                val bars = listOf(15f, 23f, 30f, 35f, 28f, 20f)
                bars.forEachIndexed { i, height ->
                    rect(if (i == 5) Yellow else Cyan, 75f + i * 27f, 111f - height, 21f, height, 2f)
                }
                rect(Color(0xFF147FE9), 353f, 62f, 22f, 108f, 11f)
            }
            rect(Color(0xFF10161E), 205f, -6f, 74f, 9f, 4f)
        }
    }
}

@Composable
private fun CalibrationScreen() {
    val context = LocalContext.current
    val run by CalibrationBus.state.collectAsState()
    val capture by CaptureBus.state.collectAsState()
    var selected by rememberSaveable { mutableStateOf(if (run.captures.isEmpty()) "Basic" else run.mode) }
    val shownMode = if (run.active) run.mode else selected
    val poses = CalibrationQuality.poses.getValue(shownMode)
    val complete = !run.active && run.mode == shownMode && run.captures.size == poses.size
    val accepted = if (run.mode == shownMode) run.captures.size else 0
    val pose = if (complete) null else if (run.active) run.nextPose else poses.first()
    val connected = capture.connection == "Connected"
    val canBegin = connected && !capture.working && capture.stage in setOf("Connected", "Verified")
    val canRecord = connected && !capture.working && !run.busy &&
        capture.stage in setOf("Connected", "Verified", "Error")
    Text("Calibration", color = Light, fontSize = 26.sp, fontWeight = FontWeight.Bold)
    SectionCard("") {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            CalibrationQuality.poses.forEach { (choice, sequence) ->
                val active = shownMode == choice
                OutlinedButton(onClick = { selected = choice }, enabled = !run.active && !run.busy,
                    modifier = Modifier.weight(1f).heightIn(min = 55.dp),
                    contentPadding = PaddingValues(horizontal = 3.dp, vertical = 7.dp),
                    border = androidx.compose.foundation.BorderStroke(if (active) 2.dp else 1.dp, if (active) Cyan else Border),
                    shape = RoundedCornerShape(9.dp)) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(choice, fontSize = 15.sp, fontWeight = FontWeight.Bold, color = if (active) Cyan else Light)
                        Text("${sequence.size} pose${if (sequence.size == 1) "" else "s"}", fontSize = 12.sp, color = Subtle)
                    }
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(if (complete) "$accepted / ${poses.size} complete" else "Pose ${(if (run.active) accepted else 0) + 1} of ${poses.size}",
                color = Light, fontWeight = FontWeight.Bold)
            Text(if (complete) "Complete" else if (run.busy) "Recording" else "Hold still", color = if (complete) Green else Yellow)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            poses.forEachIndexed { i, id ->
                val done = run.mode == shownMode && id in run.captures
                Text(if (done) "✓" else "${i + 1}", color = if (done) Green else Cyan,
                    modifier = Modifier.background(Background, RoundedCornerShape(8.dp)).padding(8.dp),
                    fontWeight = FontWeight.Bold)
            }
        }
        if (pose != null) {
            PoseIllustration(pose)
            Text(CalibrationQuality.labels.getValue(pose), fontSize = 21.sp, color = Light, fontWeight = FontWeight.Bold)
            Text(poseInstructions.getValue(pose), fontSize = 16.sp, color = Light)
        } else Text("Calibration complete", fontSize = 24.sp, fontWeight = FontWeight.Bold, color = Green)
        if (!run.active) GymButton(if (complete) "Restart $selected" else if (!connected) "Connect M5 in Session" else "Record pose · 5 s",
            enabled = canBegin, primary = true) {
            CaptureService.command(context, CaptureService.CALIBRATION_BEGIN, mode = selected, recordFirst = !complete)
        } else {
            GymButton(if (run.busy) "Recording · hold still" else if (!connected) "Reconnect M5 in Session" else "Record pose · 5 s",
                enabled = canRecord, primary = true) {
                CaptureService.command(context, CaptureService.CALIBRATION_POSE)
            }
            OutlinedButton(onClick = { CaptureService.command(context, CaptureService.CALIBRATION_CANCEL) },
                enabled = !run.busy, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) { Text("Cancel sequence") }
        }
        val guidance = DeviceControl.calibrationGuidance(connected, run.active, run.busy, complete, run.message)
        if (guidance.isNotBlank()) SecondaryText(guidance)
    }
    SectionCard("Completed poses") {
        if (accepted == 0) SecondaryText("No completed poses yet")
        else poses.filter { run.mode == shownMode && it in run.captures }.forEach {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                Text("✓", color = Green, fontWeight = FontWeight.Bold)
                Text(CalibrationQuality.labels.getValue(it), color = Light, modifier = Modifier.weight(1f))
            }
        }
    }
    Fold("Calibration details") {
        SecondaryText("Verified raw five-second captures; rejected poses can be repeated. Original pose IDs and order are unchanged. The blue-button pose order was checked against sensor axes in physical QA.")
        SecondaryText("No coefficients are applied. Export raw captures for desktop profile fitting.")
    }
}

@Composable
private fun RecordingsScreen(onExportBusy: (Boolean) -> Unit) {
    val context = LocalContext.current
    val capture by CaptureBus.state.collectAsState()
    val reference by ReferenceBus.state.collectAsState()
    val scope = rememberCoroutineScope()
    var refresh by remember { mutableStateOf(0) }
    var pendingPrefixes by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var exporting by remember { mutableStateOf(false) }
    var exportFeedback by remember { mutableStateOf("") }
    var videoExportPrefix by rememberSaveable { mutableStateOf("") }
    val videoChooser = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        val prefix = videoExportPrefix; videoExportPrefix = ""
        if (uri != null && prefix.isNotBlank()) {
            exporting = true; onExportBusy(true)
            scope.launch {
                val outcome = runCatching { withContext(Dispatchers.IO) {
                    val output = context.contentResolver.openOutputStream(uri) ?: error("Cannot open output")
                    java.util.zip.ZipOutputStream(output).use { zip ->
                        val files = listOf(SetVideos.clip(context, prefix), SetVideos.report(context, prefix), File(context.filesDir, "captures/$prefix.result.json"))
                        for (file in files) {
                            require(file.isFile) { "Missing " + file.name }
                            zip.putNextEntry(java.util.zip.ZipEntry(file.name)); file.inputStream().use { it.copyTo(zip) }; zip.closeEntry()
                        }
                    }
                } }
                exporting = false; onExportBusy(false)
                exportFeedback = if (outcome.isSuccess) "Original video and timing exported; source retained" else "Video export failed: " + outcome.exceptionOrNull()?.message
            }
        }
    }
    val chooser = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("application/zip")
    ) { uri ->
        val prefixes = pendingPrefixes.toList()
        pendingPrefixes = arrayListOf()
        if (uri == null) {
            exportFeedback = "Export cancelled; originals are unchanged."
        } else if (prefixes.isNotEmpty()) {
            exporting = true
            onExportBusy(true)
            exportFeedback = "Exporting " + prefixes.size + " selected trial(s)…"
            scope.launch {
                val result = runCatching {
                    withContext(Dispatchers.IO) {
                        val destination = context.contentResolver.openOutputStream(uri)
                            ?: error("Android document provider could not open the destination")
                        destination.use {
                            PairedTrialZipExport.export(File(context.filesDir, "captures"), prefixes, it)
                        }
                    }
                }
                exporting = false
                onExportBusy(false)
                exportFeedback = result.fold(
                    onSuccess = { manifest ->
                        "Exported ZIP v" + manifest.getInt("schema_version") + ": " +
                            manifest.getJSONArray("trials").length() +
                            " trial(s) and SHA-256 manifest. Source copies retained."
                    },
                    onFailure = { problem ->
                        "Export failed: " + (problem.message ?: "Unknown error") +
                            ". Destination may be partial; source recordings are unchanged."
                    }
                )
            }
        }
    }
    val files by produceState<List<SavedTrial>>(emptyList(), capture.lastResult, reference.lastReport, refresh) {
        value = withContext(Dispatchers.IO) { SavedTrial.list(File(context.filesDir, "captures")) }
    }
    val eligible = files.filter { it.integrity == "PASS" }.map { it.prefix }
    val chosen = selected.filter { it in eligible }
    var editPrefix by rememberSaveable { mutableStateOf("") }
    var editDraft by remember { mutableStateOf(SessionDraft()) }
    var editError by remember { mutableStateOf("") }
    fun export(prefixes: List<String>) {
        pendingPrefixes = ArrayList(prefixes)
        exportFeedback = ""
        val version = if (files.any { it.prefix in prefixes && it.reference != null }) "v2" else "v1"
        chooser.launch("lftvbt-" + System.currentTimeMillis() + "-" + version + ".zip")
    }
    fun toggle(prefix: String, checked: Boolean) {
        selected = ArrayList(if (checked) (chosen + prefix).distinct().take(1000) else chosen.filterNot { it == prefix })
    }
    val edited = files.firstOrNull { it.prefix == editPrefix }
    if (edited != null) {
        LaunchedEffect(editPrefix) { editDraft = edited.draft; editError = "" }
        OutlinedButton(onClick = { editPrefix = "" }, modifier = Modifier.heightIn(min = 50.dp)) { Text("‹ Recordings") }
        SectionCard(edited.draft.exercise.ifBlank { "Edit set" }) {
            TrialBadges(edited)
            DetailField("Exercise", editDraft.exercise) { editDraft = editDraft.copy(exercise = it) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                DetailField("Weight (kg)", editDraft.loadKg, Modifier.weight(1f), KeyboardType.Decimal) { editDraft = editDraft.copy(loadKg = it) }
                DetailField("Actual reps", editDraft.repetitions, Modifier.weight(1f), KeyboardType.Number) { editDraft = editDraft.copy(repetitions = it) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                DetailField("Set number", editDraft.setNumber, Modifier.weight(1f), KeyboardType.Number) { editDraft = editDraft.copy(setNumber = it) }
                DetailField("RPE", editDraft.rpe, Modifier.weight(1f), KeyboardType.Decimal) { editDraft = editDraft.copy(rpe = it) }
            }
            DetailField("Notes", editDraft.notes, singleLine = false) { editDraft = editDraft.copy(notes = it) }
            val expected = edited.result?.optInt("expected_repetitions_at_capture", -1)?.takeIf { it >= 0 }
                ?: edited.reference?.optInt("expected_repetitions", -1)?.takeIf { it >= 0 }
            SecondaryText("Expected at capture: " + (expected?.toString() ?: "Not specified / unavailable"))
            edited.reference?.let { SecondaryText("RepOne detected: " + it.optInt("summary_count")) }
            val temp = edited.result?.optJSONObject("sensor_temperature")
            SecondaryText("IMU die temperature: " + (temp?.let {
                listOf("Start" to "start_c", "End" to "end_c").mapNotNull { (label, key) ->
                    if (it.isNull(key)) null else "$label " + "%.1f °C".format(it.optDouble(key))
                }.joinToString(" · ").ifBlank { "Unavailable" }
            } ?: "Unavailable"))
            val video = remember(edited.prefix, refresh) { SetVideos.read(context, edited.prefix) }
            val clip = remember(edited.prefix) { SetVideos.clip(context, edited.prefix) }
            if (video != null || clip.isFile) {
                Text("Set video", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                SecondaryText("Video: " + (video?.optString("integrity") ?: "Unverified") +
                    (video?.optDouble("measured_fps")?.takeIf { it.isFinite() }?.let { " · %.1f FPS".format(it) } ?: ""))
                if (clip.isFile && clip.length() > 0L) {
                    SavedVideoPlayer(clip)
                    SecondaryText(GalleryVideos.status(context, edited.prefix))
                    if (video?.optString("integrity") == "SAVED") {
                        GymButton("Save / check gallery copy", enabled = !exporting && !GalleryVideos.busy(edited.prefix)) {
                            GalleryVideos.publish(context, edited.prefix) { refresh++ }
                        }
                    }
                    GymButton("Export original video + timing", enabled = !exporting && video != null) {
                        videoExportPrefix = edited.prefix; videoChooser.launch("lftvbt-${edited.prefix}-video.zip")
                    }
                }
                SecondaryText("Original clip; exact sensor/video synchronization not yet qualified.")
            }
            if (editError.isNotBlank()) Text(editError, color = Yellow)
            GymButton("Save set", primary = true, enabled = !exporting) {
                val error = editDraft.validationError()
                if (error != null) editError = error else {
                    val snapshot = editDraft.copy(useRepOne = edited.reference != null || edited.draft.useRepOne)
                    scope.launch {
                        val result = runCatching { withContext(Dispatchers.IO) {
                            TrialAnnotations.write(File(context.filesDir, "captures"), edited.prefix, snapshot)
                        } }
                        if (result.isSuccess) { editPrefix = ""; refresh++; exportFeedback = "Set metadata saved; original raw source unchanged" }
                        else editError = result.exceptionOrNull()?.message ?: "Metadata save failed"
                    }
                }
            }
            Fold("Source & integrity details") { TrialTechnical(edited) }
            GymButton("Export set ZIP", enabled = !exporting && edited.integrity == "PASS") { export(listOf(edited.prefix)) }
        }
        return
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
        Text("Recordings", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Light)
        SecondaryText("${files.count { !it.calibration }} sets · ${eligible.size} verified")
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        GymButton("Select verified", enabled = !exporting && eligible.isNotEmpty(), modifier = Modifier.weight(1f)) {
            selected = ArrayList((chosen + files.filter { !it.calibration && it.integrity == "PASS" }.map { it.prefix }).distinct().take(1000))
        }
        OutlinedButton(onClick = { selected = arrayListOf() }, enabled = !exporting && chosen.isNotEmpty(),
            modifier = Modifier.weight(.7f).heightIn(min = 50.dp), contentPadding = PaddingValues(5.dp),
            shape = RoundedCornerShape(9.dp)) { Text("Clear") }
        GymButton("Export (${chosen.size})", enabled = !exporting && chosen.isNotEmpty(), modifier = Modifier.weight(1f)) { export(chosen) }
    }
    if (exportFeedback.isNotEmpty()) Text(exportFeedback, color = Light, fontSize = 14.sp)
    Fold("Calibration captures (${files.count { it.calibration }})") {
        val verified = files.filter { it.calibration && it.integrity == "PASS" }.map { it.prefix }
        GymButton("Select verified calibration", enabled = verified.isNotEmpty() && !exporting) {
            selected = ArrayList((chosen + verified).distinct().take(1000))
        }
        files.filter { it.calibration }.forEach { trial ->
            SectionCard("") {
                Text(trial.calibrationLabel, color = Light, fontWeight = FontWeight.Bold)
                TrialBadges(trial)
                if (trial.integrity == "PASS") Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = trial.prefix in chosen, enabled = !exporting, onCheckedChange = { toggle(trial.prefix, it) })
                    Text("Select for export", color = Light)
                }
                Fold("Source details") { TrialTechnical(trial) }
            }
        }
    }
    if (files.none { !it.calibration }) SecondaryText("No sets yet")
    files.filter { !it.calibration }.forEach { trial ->
        SectionCard("") {
            Column(Modifier.fillMaxWidth().clickable(enabled = !exporting) { editPrefix = trial.prefix },
                verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    SecondaryText("Set ${trial.draft.setNumber.ifBlank { "—" }} · ${trial.time}")
                    Text("›", color = Cyan, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                }
                Text(trial.draft.exercise.ifBlank { "Unlabelled set" }, fontSize = 23.sp, fontWeight = FontWeight.Bold, color = Light)
                Text(trial.summary, fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Light)
                TrialBadges(trial)
                if (remember(trial.prefix, refresh) { SetVideos.clip(context, trial.prefix).isFile }) Text("Video", color = Cyan, fontWeight = FontWeight.Bold)
                if (trial.duration.isNotEmpty()) SecondaryText(trial.duration)
            }
            if (trial.integrity == "PASS") Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = trial.prefix in chosen, enabled = !exporting, onCheckedChange = { toggle(trial.prefix, it) })
                Text("Select for export", color = Light, fontSize = 16.sp)
            } else SecondaryText("Partial source retained · normal export unavailable")
        }
    }
    OutlinedButton(onClick = { refresh++ }, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) { Text("Refresh recordings") }
}

private data class SavedTrial(val prefix: String, val draft: SessionDraft, val integrity: String,
                              val time: String, val duration: String, val reference: JSONObject?,
                              val calibration: Boolean, val calibrationLabel: String, val result: JSONObject?) {
    val summary get() = listOfNotNull(
        draft.loadKg.takeIf { it.isNotBlank() }?.let { "$it kg" },
        draft.repetitions.takeIf { it.isNotBlank() }?.let { "× $it" },
        draft.rpe.takeIf { it.isNotBlank() }?.let { "· RPE $it" }
    ).joinToString(" ").ifBlank { "Set details not entered" }
    companion object {
        fun list(directory: File): List<SavedTrial> =
            directory.listFiles { f -> f.isFile && f.name.endsWith(".result.json") }
                ?.sortedByDescending { it.lastModified() }?.map { file ->
                val prefix = file.name.removeSuffix(".result.json")
                val result = runCatching { JSONObject(file.readText()) }.getOrNull()
                val draft = TrialAnnotations.read(directory, prefix) ?: SessionDraft()
                val refFile = File(directory, "$prefix.repone.report.json")
                val ref = if (refFile.isFile) runCatching { JSONObject(refFile.readText()) }.getOrElse { JSONObject().put("integrity", "UNREADABLE") } else null
                val qcFile = File(directory, "$prefix.calibration.json")
                val qc = runCatching { JSONObject(qcFile.readText()) }.getOrNull()
                val calibration = qcFile.isFile || draft.exercise == "Calibration"
                val stamp = result?.optString("finished_utc").orEmpty()
                val time = runCatching {
                    java.time.Instant.parse(stamp).atZone(java.time.ZoneId.systemDefault())
                        .format(java.time.format.DateTimeFormatter.ofPattern("dd MMM · HH:mm"))
                }.getOrDefault(stamp.ifBlank { "Unknown time" })
                val status = result?.optJSONObject("last_status")
                val rate = status?.optInt("odr_hz") ?: 0
                val bytes = status?.optLong("produced") ?: 0L
                val duration = if (rate > 0 && bytes > 0) "~" + elapsedLabel(bytes / 13 * 1000 / rate) + " source duration" else ""
                val label = if (qc != null) qc.optString("calibration_mode") + " · " +
                    (CalibrationQuality.labels[qc.optString("calibration_pose")] ?: qc.optString("calibration_pose")) +
                    if (qc.optBoolean("pose_attempt_accepted")) " · accepted" else " · review"
                    else "Calibration attempt"
                SavedTrial(prefix, draft, result?.optString("integrity") ?: "UNREADABLE", time,
                    duration, ref, calibration, label, result)
            } ?: emptyList()
    }
}

@Composable
private fun TrialBadges(trial: SavedTrial) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(if ((trial.reference?.optInt("summary_count") ?: 0) > 0) "M5 + RepOne" else "M5 only", color = Cyan, fontWeight = FontWeight.Bold,
            fontSize = 14.sp, modifier = Modifier.weight(1f))
        Text(if (trial.integrity == "PASS") "M5 verified" else "M5 failed",
            color = if (trial.integrity == "PASS") Green else Red, fontSize = 14.sp, fontWeight = FontWeight.Bold)
    }
    trial.reference?.let { ref ->
        val status = ref.optString("integrity")
        val error = status == "ERROR" || status == "UNREADABLE"
        Text(if (error) "Reference interrupted/error · ${ref.optInt("summary_count")} summaries" else if (status == "INCOMPLETE") "Reference incomplete · ${ref.optInt("summary_count")} summaries" else "Reference summaries · ${ref.optInt("summary_count")}",
            color = if (error) Red else Yellow, fontSize = 14.sp, fontWeight = FontWeight.Bold)
        val expected = ref.optInt("expected_repetitions", -1)
        if (expected > 0 && expected != ref.optInt("summary_count"))
            SecondaryText("${ref.optInt("summary_count")} received / $expected originally expected")
    }
}

@Composable
private fun TrialTechnical(trial: SavedTrial) {
    SecondaryText("Source: ${trial.prefix} · ${trial.integrity}")
    trial.result?.optString("recovered_from_prefix")?.takeIf { it.isNotBlank() }?.let {
        SecondaryText("Recovered original session: $it")
    }
    trial.result?.optJSONObject("last_status")?.let { status ->
        SecondaryText("Mode ${status.optInt("mode")} · produced ${status.optLong("produced")} · ACK ${status.optLong("acknowledged")} · CRC ${status.optLong("crc32")}")
    }
    trial.reference?.let { ref ->
        SecondaryText("RepOne: ${ref.optString("integrity")} · stock summaries only; synchronization and velocity accuracy unqualified")
        val summaries = ref.optJSONArray("summaries")
        if (summaries != null) for (i in 0 until minOf(10, summaries.length())) {
            val one = summaries.optJSONObject(i) ?: continue
            SecondaryText("Rep ${one.optInt("rep_number")} · mean ${"%.3f".format(one.optDouble("mean_velocity_m_s"))} m/s · peak ${"%.3f".format(one.optDouble("peak_velocity_m_s"))} m/s")
        }
    }
}