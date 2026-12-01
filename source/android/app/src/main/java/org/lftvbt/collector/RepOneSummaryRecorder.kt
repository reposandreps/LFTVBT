package org.lftvbt.collector

import kotlinx.coroutines.CompletableDeferred
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.time.Instant
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Independent 0273 per-trial reference. Never mutates M5 raw/checkpoint/CRC.
 * Raw 22-byte BLE notifications and callback-side host clocks are saved before
 * decoding; a separate result reports reference completeness, never M5 PASS.
 */
internal class RepOneSummaryRecorder(
    private val directory: File,
    private val prefix: String,
    private val address: String,
    private val expectedReps: Int? = null
) {
    val ready = CompletableDeferred<Unit>()
    private val stopped = AtomicBoolean(false)
    fun stop() { stopped.set(true) }

    suspend fun capture(link: RepOneConnection, seconds: Int?): File {
        require(prefix.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        require(directory.isDirectory && (seconds == null || seconds > 0))
        val raw = File(directory, "$prefix.repone.jsonl")
        val reportFile = File(directory, "$prefix.repone.report.json")
        val associationFile = File(directory, "$prefix.reference-link.json")
        require(!raw.exists() && !reportFile.exists() && !associationFile.exists()) {
            "Reference files already exist; refusing overwrite"
        }
        check(raw.createNewFile()) { "Cannot reserve RepOne raw file" }
        var notifications = 0
        var malformed = 0
        var failure: String? = null
        val summaries = JSONArray()
        val seen = mutableSetOf<Int>()
        var duplicates = 0
        var unixStarted = 0L
        var nanoStarted = 0L
        FileOutputStream(raw, true).use { output ->
            fun append(record: JSONObject) {
                output.write((record.toString() + "\n").toByteArray(Charsets.UTF_8))
            }
            try {
                link.subscribeSummary()
                check(link.connected) { "RepOne disconnected before reference START" }
                link.discardBeforeStart()
                unixStarted = System.currentTimeMillis() * 1_000_000L
                nanoStarted = System.nanoTime()
                append(JSONObject().put("event", "session_start")
                    .put("mode", "repone_summary_reference")
                    .put("device_identifier", address)
                    .put("characteristics", JSONArray().put(RepOneWire.summary.toString()))
                    .put("time_utc", Instant.now().toString())
                    .put("time_unix_ns", unixStarted)
                    .put("time_monotonic_ns", nanoStarted)
                    .put("safety", "0273 notifications only; no vendor writes or bulk ACK"))
                output.flush()
                ready.complete(Unit)
                val startedAt = System.nanoTime()
                val maxElapsedNs = seconds?.let { (it.toLong() + 5L) * 1_000_000_000L }
                while (!stopped.get() &&
                    (maxElapsedNs == null || System.nanoTime() - startedAt < maxElapsedNs)) {
                    check(link.connected) { "RepOne disconnected during reference trial" }
                    check(!link.overflowed) { "RepOne notification queue overflow" }
                    val packet = link.nextSummary(100) ?: continue
                    notifications++
                    val hex = packet.payload.joinToString("") { "%02x".format(it.toInt() and 0xff) }
                    append(JSONObject().put("event", "notification")
                        .put("characteristic_uuid", RepOneWire.summary.toString())
                        .put("length", packet.payload.size).put("hex", hex)
                        .put("time_unix_ns", packet.timeUnixNs)
                        .put("time_monotonic_ns", packet.timeMonotonicNs))
                    try {
                        val summary = RepOneWire.readSummary(packet.payload)
                        if (!seen.add(summary.deviceRepId)) duplicates++
                        summaries.put(JSONObject()
                            .put("device_rep_id", summary.deviceRepId)
                            .put("rep_number", summary.repNumber)
                            .put("mean_velocity_mm_s", summary.meanVelocityMmS)
                            .put("mean_velocity_m_s", summary.meanVelocityMs)
                            .put("rom_mm", summary.romMm)
                            .put("peak_velocity_mm_s", summary.peakVelocityMmS)
                            .put("peak_velocity_m_s", summary.peakVelocityMs)
                            .put("peak_height_mm", summary.peakHeightMm)
                            .put("peak_location_pct", if (summary.romMm > 0)
                                summary.peakHeightMm * 100.0 / summary.romMm else JSONObject.NULL)
                            .put("duration_ms", summary.durationMs)
                            .put("sample_count", summary.sampleCount ?: JSONObject.NULL)
                            .put("linear3d_mean_velocity_mm_s",
                                summary.linear3dMeanRaw ?: JSONObject.NULL)
                            .put("linear3d_rom_mm", summary.linear3dRomRaw ?: JSONObject.NULL)
                            .put("time_to_peak_velocity_ms",
                                summary.timeToPeakMs ?: JSONObject.NULL)
                            .put("host_time_unix_ns", packet.timeUnixNs)
                            .put("host_time_monotonic_ns", packet.timeMonotonicNs))
                    } catch (_: Exception) { malformed++ }
                    if (notifications % 32 == 0) output.fd.sync()
                }
            } catch (ex: Exception) {
                failure = ex.javaClass.simpleName + ": " + ex.message
                if (!ready.isCompleted) ready.completeExceptionally(ex)
            } finally {
                append(JSONObject().put("event", "session_end")
                    .put("count", notifications).put("error", failure ?: JSONObject.NULL)
                    .put("time_utc", Instant.now().toString())
                    .put("time_unix_ns", System.currentTimeMillis() * 1_000_000L)
                    .put("time_monotonic_ns", System.nanoTime()))
                output.fd.sync()
            }
        }
        val count = summaries.length()
        val mismatch = expectedReps != null && expectedReps > 0 && count != expectedReps
        // Expected rep count is trial metadata, not a BLE delivery guarantee.
        // Keep a count mismatch warning separate from observed packet integrity.
        val integrity = if (failure != null) "ERROR" else if (
            count == 0 || malformed > 0 || duplicates > 0 || link.overflowed
        ) "INCOMPLETE" else "SUMMARY_CAPTURED_UNVERIFIED"
        val report = JSONObject()
            .put("capture_type", "repone_summary_reference")
            .put("integrity", integrity)
            .put("raw_file", raw.name)
            .put("device_identifier", address)
            .put("notification_count", notifications)
            .put("summary_count", count)
            .put("expected_repetitions", expectedReps ?: JSONObject.NULL)
            .put("expected_count_mismatch", mismatch)
            .put("malformed_packets", malformed)
            .put("duplicate_rep_ids", duplicates)
            .put("error", failure ?: JSONObject.NULL)
            .put("trajectory_status", "NOT_CAPTURED_UNQUALIFIED")
            .put("timing", "host callback timestamps only; not precisely synchronized")
            .put("summaries", summaries)
        writeNewJson(reportFile, report)
        writeNewJson(associationFile, JSONObject()
            .put("schema_version", 1)
            .put("trial_prefix", prefix).put("reference_type", "repone")
            .put("device_identifier", address)
            .put("raw_file", raw.name).put("report_file", reportFile.name)
            .put("reference_integrity", integrity)
            .put("host_start_unix_ns", unixStarted)
            .put("host_start_monotonic_ns", nanoStarted)
            .put("source_timing", "arrival only; no exact M5 alignment"))
        return reportFile
    }

    private fun writeNewJson(file: File, value: JSONObject) {
        check(!file.exists()) { "Reference result already exists" }
        val temp = File(file.parentFile, "." + file.name + ".tmp")
        check(!temp.exists()) { "Reference temp file already exists" }
        FileOutputStream(temp, false).use {
            it.write((value.toString(2) + "\n").toByteArray(Charsets.UTF_8))
            it.fd.sync()
        }
        Files.move(temp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE)
    }
}