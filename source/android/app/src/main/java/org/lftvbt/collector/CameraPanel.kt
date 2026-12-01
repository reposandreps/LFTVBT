@file:OptIn(androidx.camera.camera2.interop.ExperimentalCamera2Interop::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
package org.lftvbt.collector

import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.TotalCaptureResult
import android.hardware.camera2.CaptureResult
import android.util.Range
import android.view.WindowManager
import android.widget.VideoView
import android.widget.MediaController
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.camera.camera2.interop.Camera2CameraInfo
import androidx.camera.camera2.interop.Camera2Interop
import androidx.camera.core.CameraSelector
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.video.FallbackStrategy
import androidx.camera.video.Quality
import androidx.camera.video.QualitySelector
import androidx.camera.video.Recorder
import androidx.camera.video.VideoCapture
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import kotlinx.coroutines.delay
import java.io.File
import java.util.concurrent.atomic.AtomicReference

private val overlay = Color(0xD900182D)
private val yellow = Color(0xFFFFDF5A)
private val cyan = Color(0xFF00B9F4)
private val red = Color(0xFFFF777C)

/** Callback measures camera sensor frame intervals, not guaranteed encoded FPS. */
internal class PreviewCadence {
    private var first = 0L
    private var count = 0
    val measured = AtomicReference<Double?>(null)
    @Synchronized fun accept(ns: Long) {
        if (first == 0L || ns <= first) { first = ns; count = 0; return }
        count++
        if (ns - first >= 1_000_000_000L) {
            measured.set(count * 1_000_000_000.0 / (ns - first))
            first = ns; count = 0
        }
    }
}

@Composable
internal fun CameraPanel(capture: CaptureUiState, reference: ReferenceUiState, useReference: Boolean,
                         elapsedMs: Long, ready: Boolean, controller: SetVideoController,
                         front: Boolean, autoGallery: Boolean, onFlip: () -> Unit,
                         onStart: (Recorder?, Boolean, Int) -> Boolean, onStop: () -> Unit,
                         onClose: () -> Unit) {
    val context = LocalContext.current
    val activity = context as ComponentActivity
    var recorder by remember { mutableStateOf<Recorder?>(null) }
    var target by remember { mutableStateOf(60) }
    var problem by remember { mutableStateOf("") }
    var cadence by remember { mutableStateOf<Double?>(null) }
    var requested by remember { mutableStateOf(false) }
    var sawBusy by remember { mutableStateOf(false) }
    val busy = requested || capture.working || capture.stage in setOf("Preparing","Recording","Stopping","Verifying","Recovering")
    val preview = remember { PreviewView(context).apply {
        scaleType = PreviewView.ScaleType.FIT_CENTER
        implementationMode = PreviewView.ImplementationMode.COMPATIBLE
    } }
    val executor = remember { ContextCompat.getMainExecutor(context) }
    // Only close after the source operation is terminal; camera finalization is independent.
    LaunchedEffect(capture.stage, capture.working, controller.finalizing, requested) {
        if (requested) {
            if (capture.working || capture.stage in setOf("Preparing","Recording","Stopping","Verifying")) sawBusy = true
            if (capture.stage in setOf("Stopping","Verifying","Verified","Error","Interrupted","Pending capture","Disconnected") && sawBusy)
                controller.stop(capture.stage in setOf("Error","Interrupted","Pending capture","Disconnected"))
            if (sawBusy && !capture.working && capture.stage in setOf("Verified","Error","Interrupted","Pending capture","Disconnected") &&
                !controller.finalizing) onClose()
        }
    }
    LaunchedEffect(requested) {
        if (requested) { delay(15_000); if (!sawBusy) { controller.stop(true); onClose() } }
    }
    DisposableEffect(activity, controller) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) controller.stop(true)
        }
        activity.lifecycle.addObserver(observer)
        activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose {
            activity.lifecycle.removeObserver(observer)
            activity.window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            controller.stop(true)
        }
    }
    var videoCapture by remember { mutableStateOf<VideoCapture<Recorder>?>(null) }
    val counter = remember(front) { PreviewCadence() }
    DisposableEffect(front, preview) {
        recorder = null; videoCapture = null; cadence = null; problem = ""; target = 60
        var disposed = false
        var provider: ProcessCameraProvider? = null
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            if (!disposed) {
                try {
                    val p = future.get(); provider = p
                    val selector = if (front) CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
                    require(p.hasCamera(selector)) { "Selected camera unavailable" }
                    val info = p.availableCameraInfos.firstOrNull { camera ->
                        Camera2CameraInfo.from(camera).getCameraCharacteristic(CameraCharacteristics.LENS_FACING) ==
                            if (front) CameraCharacteristics.LENS_FACING_FRONT else CameraCharacteristics.LENS_FACING_BACK
                    }
                    val ranges = info?.let { Camera2CameraInfo.from(it).getCameraCharacteristic(
                        CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) }.orEmpty()
                    val preferred = ranges.filter { it.upper <= 60 }.maxWithOrNull(compareBy<Range<Int>> { it.upper }.thenBy { it.lower })
                    val desired = if (ranges.any { it.lower == 60 && it.upper == 60 }) 60
                        else preferred?.upper ?: 30
                    fun bind(fps: Int): Recorder {
                        val rate = Range(fps, fps)
                        val builder = Preview.Builder().setTargetAspectRatio(androidx.camera.core.AspectRatio.RATIO_16_9)
                        Camera2Interop.Extender(builder).setSessionCaptureCallback(object : CameraCaptureSession.CaptureCallback() {
                            override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest,
                                                            result: TotalCaptureResult) {
                                result.get(CaptureResult.SENSOR_TIMESTAMP)?.let { counter.accept(it) }
                            }
                        })
                        val live = builder.setTargetFrameRate(rate).build()
                        live.setSurfaceProvider(preview.surfaceProvider)
                        val r = Recorder.Builder().setQualitySelector(QualitySelector.fromOrderedList(
                            listOf(Quality.HD, Quality.SD), FallbackStrategy.lowerQualityOrHigherThan(Quality.HD))).build()
                        val video = VideoCapture.Builder(r).setTargetFrameRate(rate).build()
                        p.unbindAll()
                        p.bindToLifecycle(activity, selector, live, video)
                        target = fps
                        videoCapture = video
                        return r
                    }
                    recorder = try { bind(desired) } catch (ex: Exception) {
                        if (desired == 30) throw ex
                        bind(30)
                    }
                } catch (ex: Exception) { problem = ex.message ?: "Camera unavailable" }
            }
        }, executor)
        onDispose { disposed = true; controller.stop(true); provider?.unbindAll() }
    }
    LaunchedEffect(counter) { while (true) { cadence = counter.measured.get(); delay(500) } }
    Dialog(onDismissRequest = { if (!busy) onClose() },
        properties = DialogProperties(dismissOnBackPress = false, dismissOnClickOutside = false,
            usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        val view = LocalView.current
        DisposableEffect(view) {
            val window = (view.parent as? DialogWindowProvider)?.window
            window?.setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT)
            window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            if (window != null) {
                WindowCompat.setDecorFitsSystemWindows(window, false)
                WindowInsetsControllerCompat(window, view).apply {
                    hide(WindowInsetsCompat.Type.systemBars())
                    systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                }
            }
            onDispose { }
        }
        BackHandler(enabled = true) { if (!busy) onClose() }
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            AndroidView(factory = { preview }, modifier = Modifier.fillMaxSize())
            Column(Modifier.align(Alignment.TopCenter).fillMaxWidth().safeDrawingPadding().padding(10.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Row(Modifier.fillMaxWidth().background(overlay, RoundedCornerShape(10.dp)).padding(9.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    fun battery(c: String, b: Int?, at: Long) = DeviceTelemetry.batteryLabel(c,b,at,android.os.SystemClock.elapsedRealtime())
                    Text("M5 " + battery(capture.connection,capture.battery,capture.batteryAtMs),
                        color = if (capture.connection == "Connected") Color(0xFF5EE6A2) else red, modifier = Modifier.weight(1f))
                    if (useReference) Text("RepOne " + battery(reference.connection,reference.battery,reference.batteryAtMs),
                        color = if (reference.connection == "Connected") Color(0xFF5EE6A2) else red, modifier = Modifier.weight(1f))
                    Text(cadence?.let { "≈%.0f FPS".format(it) } ?: "${target} FPS target",
                        color = cyan, fontWeight = FontWeight.Bold)
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (!busy) {
                        OutlinedButton(onClick = onClose, modifier = Modifier.weight(1f).heightIn(min=48.dp)) { Text("‹ Session") }
                        OutlinedButton(onClick = onFlip, modifier = Modifier.weight(1f).heightIn(min=48.dp)) {
                            Text(if (front) "Rear camera" else "Front camera")
                        }
                    } else Text(controller.status, Modifier.background(overlay, RoundedCornerShape(8.dp)).padding(8.dp),
                        color = red, fontWeight = FontWeight.Bold)
                }
            }
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().windowInsetsPadding(WindowInsets.navigationBarsIgnoringVisibility).padding(horizontal = 12.dp, vertical = 32.dp)
                .background(overlay, RoundedCornerShape(14.dp)).padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(if (busy) capture.stage else "Ready", fontSize=20.sp, fontWeight=FontWeight.Bold, color=if (busy) red else cyan)
                        val s = elapsedMs.coerceAtLeast(0L)/1000L
                        Text(if (busy) "%02d:%02d".format(s/60,s%60) else "00:00", fontSize=34.sp, fontWeight=FontWeight.Bold, color=Color.White)
                    }
                    Button(onClick = {
                        if (busy) { controller.stop(); onStop() }
                        else {
                            preview.display?.rotation?.let { videoCapture?.targetRotation = it }
                            requested = onStart(recorder, front, target)
                        }
                    }, enabled = if (busy) capture.stage == "Recording" else ready && recorder != null,
                        modifier = Modifier.weight(1f).heightIn(min=64.dp),
                        colors = ButtonDefaults.buttonColors(containerColor=if(busy) red else yellow,contentColor=Color(0xFF001C35))) {
                        Text(if (busy) "Stop & verify" else "Start recording",fontSize=18.sp,fontWeight=FontWeight.Bold)
                    }
                }
                Text(if (problem.isNotBlank()) "Camera unavailable · return to Session for sensor-only recording"
                    else if (busy) "Raw M5 and original video recorded independently"
                    else if (autoGallery) "Saved clips go to Gallery · photo backup settings apply"
                    else "Frame your lift · private video only",
                    color=Color.White,fontSize=13.sp)
            }
        }
    }
}

@Composable
internal fun SavedVideoPlayer(file: File) {
    val context = LocalContext.current
    var view by remember(file) { mutableStateOf<VideoView?>(null) }
    AndroidView(factory = {
        VideoView(context).apply {
            setVideoPath(file.absolutePath)
            val controls = MediaController(context)
            controls.setAnchorView(this); setMediaController(controls)
            setOnPreparedListener { seekTo(1) }
            view = this
        }
    }, modifier=Modifier.fillMaxWidth().height(230.dp))
    DisposableEffect(file) { onDispose { view?.stopPlayback() } }
}