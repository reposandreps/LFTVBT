package org.lftvbt.collector

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.util.UUID
import java.util.zip.CRC32
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** Desktop v4_stationary_calibration.py and v4_multipose_calibration.py are the
 * reference for pose order, nominal range assumptions and stationary QC.
 * This collector saves raw evidence; it never applies calibration coefficients. */
internal object CalibrationQuality {
    val poses = mapOf(
        "Basic" to listOf("back"),
        "Standard" to listOf("back", "long_edge", "short_edge"),
        "Extended" to listOf("back", "long_edge", "short_edge",
            "opposite_back", "opposite_long_edge", "opposite_short_edge")
    )
    val labels = mapOf(
        "back" to "Back flat, screen up",
        "long_edge" to "Blue button right",
        "short_edge" to "Blue button high",
        "opposite_back" to "Opposite back, screen down",
        "opposite_long_edge" to "Blue button left",
        "opposite_short_edge" to "Blue button low"
    )
    private const val FRAME = 13
    private const val ACCEL_SCALE = 8.0 / 32768.0
    private const val GYRO_SCALE = 2000.0 / 32768.0

    data class Reading(val report: JSONObject, val direction: List<Double>, val warnings: List<String>)

    fun analyze(resultFile: File): Reading {
        val prefix = resultFile.name.removeSuffix(".result.json")
        require(resultFile.name == "$prefix.result.json")
        val source = resultFile.readText()
        val exactSession = ExactSourceSession.fromResult(source)
        val result = JSONObject(source)
        require(result.getString("integrity") == "PASS") { "Source not verified" }
        val status = result.getJSONObject("last_status")
        val size = status.getLong("produced")
        require(status.getInt("version") == 4 && status.getInt("mode") == 5 &&
            status.getLong("acknowledged") == size &&
            status.getLong("dropped_bytes") == 0L && status.getLong("bus_errors") == 0L
        ) { "Source terminal state is not qualified" }
        val raw = File(resultFile.parentFile, "$prefix.fifo.bin")
        // Five-second calibration recordings should be small. Bound the read
        // independently of the unrestricted ordinary recording length.
        require(size in FRAME.toLong()..2_000_000L && size % FRAME == 0L &&
            raw.length() == size) { "Unexpected calibration FIFO size" }
        val bytes = raw.readBytes()
        require(bytes.size.toLong() == size && CRC32().apply { update(bytes) }.value ==
            status.getLong("crc32")) { "Calibration source CRC mismatch" }
        val anchors = File(resultFile.parentFile, "$prefix.anchors.jsonl")
        val validAnchors = anchors.useLines { lines ->
            lines.filter { it.isNotBlank() }.map { JSONObject(it) }
                .filter { it.getLong("start") in 0 until size }.toList()
        }
        val estimated = if (validAnchors.size >= 2) {
            val a = validAnchors.first()
            val b = validAnchors.last()
            val df = (b.getLong("start") - a.getLong("start")).toDouble() / FRAME
            val dt = (b.getLong("fifo_end_us") - a.getLong("fifo_end_us")) and 0xffffffffL
            if (df > 0 && dt in 1L until 120_000_000L)
                (df * 1_000_000 / dt).takeIf { it in 300.0..1800.0 }
            else null
        } else null
        val hz = estimated ?: status.getDouble("odr_hz")
        require(hz in 300.0..1800.0) { "Invalid stationary time scale" }
        val start = (0.5 * hz).roundToInt()
        val end = (3.5 * hz).roundToInt()
        require(end <= bytes.size / FRAME && end - start >= 400) { "Stationary window too short" }
        val mean = DoubleArray(6)
        val m2 = DoubleArray(6)
        val input = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        input.position(start * FRAME)
        var n = 0
        repeat(end - start) {
            require((input.get().toInt() and 255) == 0x8c) { "Invalid FIFO frame" }
            n++
            for (j in 0..5) {
                val value = input.short.toDouble()
                val delta = value - mean[j]
                mean[j] += delta / n
                m2[j] += delta * (value - mean[j])
            }
        }
        val std = m2.map { sqrt((it / n).coerceAtLeast(0.0)) }
        val gyro = mean.take(3).map { it * GYRO_SCALE }
        val gyroNoise = sqrt(std.take(3).sumOf { (it * GYRO_SCALE) * (it * GYRO_SCALE) })
        val accelNoise = sqrt(std.drop(3).sumOf { (it * ACCEL_SCALE) * (it * ACCEL_SCALE) })
        val gravity = mean.drop(3).map { it * ACCEL_SCALE }
        val norm = sqrt(gravity.sumOf { it * it })
        val direction = if (norm > 0) gravity.map { it / norm } else emptyList()
        val warnings = buildList {
            if (gyroNoise > 3.0) add("Gyro movement/noise exceeds 3 deg/s RMS")
            if (accelNoise > 0.05) add("Acceleration movement/noise exceeds 0.05 g RMS")
            if (gyro.any { abs(it) > 5.0 }) add("Nonzero rotation too large")
            if (norm !in 0.80..1.20) add("Measured gravity inconsistent with 1 g")
        }
        val report = JSONObject()
            .put("kind", "stationary_calibration").put("schema_version", 1)
            .put("capture_session", exactSession).put("capture_crc32", status.getLong("crc32"))
            .put("capture_integrity", "PASS").put("stationary_qc", if (warnings.isEmpty()) "PASS" else "REVIEW")
            .put("qc_warnings", JSONArray(warnings)).put("window_seconds", JSONArray(listOf(0.5, 3.5)))
            .put("window_samples", n).put("rate_hz_estimated", hz)
            .put("timing_basis", if (estimated != null) "fifo-anchor cadence estimate" else "nominal v4 STATUS ODR")
            .put("anchor_count", validAnchors.size)
            .put("gyro_bias_counts_xyz", JSONArray(mean.take(3))).put("gyro_bias_dps_xyz_nominal", JSONArray(gyro))
            .put("gyro_noise_rms_dps_nominal", gyroNoise).put("accel_mean_counts_xyz", JSONArray(mean.drop(3)))
            .put("accel_noise_rms_g_nominal", accelNoise)
            .put("initial_gravity_direction_sensor_xyz", if (direction.isEmpty()) JSONObject.NULL else JSONArray(direction))
            .put("gravity_magnitude_g_nominal", norm)
            .put("scale_provenance", "M5Unified BMI270 assumed +/-8g, +/-2000 dps; actual range registers not verified")
            .put("limitations", "Stationary QC only; no coefficients applied to source samples")
        return Reading(report, direction, warnings)
    }

    fun poseWarning(mode: String, pose: String, direction: List<Double>,
                    previous: Map<String, List<Double>>): String? {
        require(pose in poses.getValue(mode))
        if (direction.size != 3) return "Missing gravity direction"
        fun dot(a: List<Double>, b: List<Double>) = a.indices.sumOf { a[it] * b[it] }
        if (pose.startsWith("opposite_")) {
            val base = previous[pose.removePrefix("opposite_")] ?: return "Missing original pose"
            if (dot(base, direction) > -0.95) return "Wrong side — flip to the opposite face or edge"
            val axis = base.indices.maxBy { abs(base[it]) }
            if (abs(direction[axis]) < 0.95) return "Opposite pose is not aligned"
        } else {
            val axis = direction.indices.maxBy { abs(direction[it]) }
            val minimum = if (mode == "Extended") 0.95 else 0.80
            if (abs(direction[axis]) < minimum) return "Pose is tilted; rest the device securely"
            for (other in previous.values) {
                if (other.indices.maxBy { abs(other[it]) } == axis || abs(dot(other, direction)) > 0.35)
                    return "Use a different perpendicular face or edge"
            }
        }
        return null
    }

    fun save(resultFile: File, report: JSONObject) {
        val prefix = resultFile.name.removeSuffix(".result.json")
        val target = File(resultFile.parentFile, "$prefix.calibration.json")
        require(!target.exists()) { "Calibration evidence already exists" }
        val temp = File.createTempFile(".$prefix-", ".tmp", target.parentFile)
        try {
            FileOutputStream(temp).use { stream ->
                stream.write((report.toString(2) + "\n").toByteArray(Charsets.UTF_8))
                stream.fd.sync()
            }
            Files.move(temp.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE)
            FileChannel.open(target.parentFile.toPath(), StandardOpenOption.READ).use { it.force(true) }
        } finally { temp.delete() }
    }
}

internal data class CalibrationRun(
    val mode: String = "Basic",
    val group: String = UUID.randomUUID().toString(),
    val device: String = "",
    val active: Boolean = false,
    val busy: Boolean = false,
    val captures: Map<String, String> = emptyMap(),
    val directions: Map<String, List<Double>> = emptyMap(),
    val message: String = "Connect M5StickS3 on the Session tab"
) {
    val poses get() = CalibrationQuality.poses.getValue(mode)
    val nextPose get() = poses.getOrNull(captures.size)
    fun accept(pose: String, prefix: String, direction: List<Double>): CalibrationRun {
        require(active && pose == nextPose && prefix !in captures.values)
        require(CalibrationQuality.poseWarning(mode, pose, direction, directions) == null)
        val updated = captures + (pose to prefix)
        val complete = updated.size == poses.size
        return copy(active = !complete, busy = false, captures = updated,
            directions = directions + (pose to direction),
            message = if (complete) "All poses accepted; raw data saved for desktop calibration analysis"
                else "Pose accepted. Position the device for the next pose.")
    }
}