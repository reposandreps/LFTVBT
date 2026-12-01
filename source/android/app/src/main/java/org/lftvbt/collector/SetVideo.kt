package org.lftvbt.collector

import android.content.Context
import android.media.MediaMetadataRetriever
import android.os.SystemClock
import androidx.camera.video.FileOutputOptions
import androidx.camera.video.Recorder
import androidx.camera.video.Recording
import androidx.camera.video.VideoRecordEvent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.time.Instant
import java.time.ZoneId
import java.util.concurrent.Executors

/** Original silent video and an independent timing report; no raw ZIP schema changes. */
internal object SetVideos {
    private val writer = Executors.newSingleThreadExecutor()
    private fun directory(context: Context) = File(context.filesDir, "videos").apply { mkdirs() }
    fun clip(context: Context, prefix: String): File = File(directory(context), "$prefix.mp4")
    fun report(context: Context, prefix: String): File = File(directory(context), "$prefix.video.json")
    fun read(context: Context, prefix: String): JSONObject? =
        runCatching { JSONObject(report(context, prefix).readText()) }.getOrNull()

    fun persist(context: Context, prefix: String, data: JSONObject, inspect: Boolean = false,
                complete: (JSONObject) -> Unit = {}) {
        val app = context.applicationContext
        writer.execute {
            val file = clip(app, prefix)
            try {
                if (inspect && file.isFile && file.length() > 0) {
                    val reader = MediaMetadataRetriever()
                    try {
                        reader.setDataSource(file.absolutePath)
                        val duration = reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()
                        val frames = reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_FRAME_COUNT)?.toLongOrNull()
                        data.put("duration_ms", duration ?: JSONObject.NULL)
                            .put("frame_count", frames ?: JSONObject.NULL)
                            .put("measured_fps", if (duration != null && duration > 0 && frames != null)
                                frames * 1000.0 / duration else JSONObject.NULL)
                            .put("width", reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: JSONObject.NULL)
                            .put("height", reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull() ?: JSONObject.NULL)
                            .put("rotation", reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)?.toIntOrNull() ?: JSONObject.NULL)
                            .put("mp4_creation_metadata", reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DATE) ?: JSONObject.NULL)
                        if (duration == null || duration <= 0) {
                            data.put("inspection_error", "Video duration unavailable")
                            if (data.optString("integrity") == "SAVED") data.put("integrity", "UNVERIFIED")
                        }
                    } catch (ex: Exception) {
                        data.put("inspection_error", ex.message ?: "Unreadable video")
                        if (data.optString("integrity") == "SAVED") data.put("integrity", "UNVERIFIED")
                    } finally { reader.release() }
                    FileOutputStream(file, true).use { it.fd.sync() }
                    data.put("bytes", file.length())
                } else if (inspect && data.optString("integrity") == "SAVED") {
                    data.put("integrity", "UNVERIFIED").put("inspection_error", "Original video missing or empty")
                }
                val dest = report(app, prefix)
                val tmp = File(dest.parentFile, ".$prefix.video.json.tmp")
                FileOutputStream(tmp).use { out ->
                    out.write((data.toString(2) + "\n").toByteArray(Charsets.UTF_8)); out.fd.sync()
                }
                Files.move(tmp.toPath(), dest.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
            } catch (ex: Exception) {
                data.put("persistence_error", ex.message ?: "Video metadata could not be saved")
            }
            ContextCompat.getMainExecutor(app).execute { complete(data) }
        }
    }
}

/** Main-thread-owned recorder. Camera errors never send a BLE command. */
internal class SetVideoController(private val context: Context) {
    var status by mutableStateOf("Camera ready")
        private set
    var finalizing by mutableStateOf(false)
        private set
    private var recording: Recording? = null
    private var prefix: String? = null
    private var startedNs: Long? = null
    private var startedEpochMs: Long? = null
    private var stopNs: Long? = null
    private var interrupted = false

    fun begin(id: String, recorder: Recorder?, front: Boolean, targetFps: Int) {
        check(prefix == null)
        require(id.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        val file = SetVideos.clip(context, id)
        require(!file.exists() && !SetVideos.report(context, id).exists()) { "Video identity already exists" }
        val requestedNs = System.nanoTime()
        val requestedEpochMs = System.currentTimeMillis()
        val zone = ZoneId.systemDefault()
        val autoGallery = GalleryVideos.autoEnabled(context)
        val base = JSONObject().put("schema_version", 1).put("capture_prefix", id)
            .put("clock", "host System.nanoTime").put("video_start_requested_ns", requestedNs)
            .put("video_start_requested_epoch_ms", requestedEpochMs)
            .put("video_start_requested_utc", Instant.ofEpochMilli(requestedEpochMs).toString())
            .put("recording_timezone", zone.id)
            .put("recording_utc_offset", zone.rules.getOffset(Instant.ofEpochMilli(requestedEpochMs)).id)
            .put("auto_gallery_requested", autoGallery)
            .put("requested_fps", 60).put("configured_target_fps", targetFps)
            .put("lens", if (front) "front" else "rear").put("audio", false)
            .put("synchronization", "Host event bounds only; exact frame-to-IMU alignment unqualified")
        startedNs = null; startedEpochMs = null; stopNs = null; interrupted = false
        if (recorder == null) {
            status = "Camera unavailable · M5 independent"
            SetVideos.persist(context, id, base.put("integrity", "ERROR").put("error", "Camera unavailable"))
            return
        }
        prefix = id; finalizing = true; status = "Starting video…"
        SetVideos.persist(context, id, JSONObject(base.toString()).put("integrity", "PENDING"))
        try {
            recording = recorder.prepareRecording(context, FileOutputOptions.Builder(file).build())
                .start(ContextCompat.getMainExecutor(context)) { event ->
                    when (event) {
                        is VideoRecordEvent.Start -> {
                            startedNs = System.nanoTime(); startedEpochMs = System.currentTimeMillis(); status = "● VIDEO REC"
                        }
                        is VideoRecordEvent.Finalize -> {
                            val result = base.put("video_start_event_ns", startedNs ?: JSONObject.NULL)
                                .put("video_start_event_epoch_ms", startedEpochMs ?: JSONObject.NULL)
                                .put("video_stop_requested_ns", stopNs ?: JSONObject.NULL)
                                .put("video_finalize_event_ns", System.nanoTime())
                                .put("video_finalize_epoch_ms", System.currentTimeMillis())
                                .put("recorded_duration_ns", event.recordingStats.recordedDurationNanos)
                                .put("integrity", if (event.error == VideoRecordEvent.Finalize.ERROR_NONE && !interrupted) "SAVED" else "ERROR")
                                .put("camera_error_code", event.error)
                                .put("interrupted", interrupted)
                            recording = null
                            status = "Saving clip…"
                            SetVideos.persist(context, id, result, inspect = true) {
                                prefix = null; finalizing = false
                                val saved = it.optString("integrity") == "SAVED" && !it.has("persistence_error")
                                status = if (saved) "Video saved" else "Video incomplete · M5 independent"
                                if (saved && autoGallery) GalleryVideos.publish(context, id) { success ->
                                    if (prefix == null && status == "Video saved")
                                        status = if (success) "Video saved to gallery" else "Video saved privately · retry gallery in Recordings"
                                }
                            }
                        }
                        else -> Unit
                    }
                }
        } catch (ex: Exception) {
            recording = null; prefix = null; finalizing = false; status = "Camera error · M5 independent"
            SetVideos.persist(context, id, base.put("integrity", "ERROR").put("error", ex.message ?: "Camera start failed"))
        }
    }
    fun stop(incomplete: Boolean = false) {
        if (prefix == null || stopNs != null) return
        interrupted = incomplete; stopNs = System.nanoTime()
        recording?.stop()
    }
}
