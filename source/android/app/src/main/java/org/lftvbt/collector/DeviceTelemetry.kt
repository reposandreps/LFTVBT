package org.lftvbt.collector

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import org.json.JSONObject

internal object DeviceTelemetry {
    val batteryService: UUID = UUID.fromString("0000180f-0000-1000-8000-00805f9b34fb")
    val batteryLevel: UUID = UUID.fromString("00002a19-0000-1000-8000-00805f9b34fb")
    fun battery(bytes: ByteArray): Int {
        require(bytes.size == 1)
        return (bytes[0].toInt() and 255).also { require(it in 0..100) }
    }
    fun temperature(bytes: ByteArray, session: ULong): JSONObject {
        require(bytes.size == 16) { "Invalid temperature length" }
        val b = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        val version = b.get().toInt() and 255
        val flags = b.get().toInt() and 255
        require(version == 1 && flags in 0..3 && b.short.toInt() == 0 && b.long.toULong() == session) {
            "Temperature version/flags/session mismatch"
        }
        val start = b.short.toInt()
        val end = b.short.toInt()
        require(flags and 1 == 0 || start != -32768)
        require(flags and 2 == 0 || end != -32768)
        fun value(raw: Int, flag: Int): Any = if (flags and flag != 0) raw else JSONObject.NULL
        fun celsius(raw: Int, flag: Int): Any = if (flags and flag != 0)
            kotlin.math.round((23.0 + raw / 512.0) * 10000.0) / 10000.0 else JSONObject.NULL
        return JSONObject().put("kind", "BMI270 die temperature").put("version", version)
            .put("start_c", celsius(start, 1)).put("end_c", celsius(end, 2))
            .put("start_raw", value(start, 1)).put("end_raw", value(end, 2))
            .put("timing", "start=recent idle sample (<=5s), end=first post-STOP read")
            .put("correction", "none")
    }
    fun batteryLabel(connection: String, level: Int?, measuredMs: Long, nowMs: Long): String =
        if (connection != "Connected" || level == null) "—"
        else (if (nowMs - measuredMs > 120_000) "~" else "") + "$level%"
}
