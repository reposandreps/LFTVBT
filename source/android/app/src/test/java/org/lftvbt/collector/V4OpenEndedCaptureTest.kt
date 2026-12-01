package org.lftvbt.collector

import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32

/** Open-ended recording must make rolling durable ACKs while the device is in mode 1. */
class V4OpenEndedCaptureTest {
    @get:Rule val folder = TemporaryFolder()

    private class StreamingDevice(private val onFinished: () -> Unit) : V4Connection {
        private val sid = 999UL
        val raw = ByteArray(1_310_720) { (it % 251).toByte() }
        val crc = CRC32().apply { update(raw) }.value
        private var mode = 0
        private var sent = 0
        private var acked = 0UL
        private var notified = false
        var liveAcks = 0
            private set
        var stopped = false
            private set
        override val connected = true
        override val overflowed = false
        override suspend fun subscribe() { notified = true }
        override suspend fun unsubscribe() { notified = false }
        override suspend fun status(): V4Wire.Status = V4Wire.Status(
            mode, 800, if (mode == 0) 0UL else sid, acked,
            if (mode == 0) 0UL else raw.size.toULong(), acked, crc,
            0, 0, 0, 0, 0, 185, 0
        )

        override suspend fun writeControl(value: ByteArray) {
            when (value[0].toInt().toChar()) {
                'S' -> { assertEquals(0, mode); mode = 1 }
                'R' -> Unit
                'A' -> {
                    val b = ByteBuffer.wrap(value).order(ByteOrder.LITTLE_ENDIAN)
                    b.position(9)
                    val offset = b.long.toULong()
                    require(offset >= acked && offset <= raw.size.toULong())
                    acked = offset
                    if (mode == 1 && offset > 0UL) liveAcks++
                    if (mode == 2 && offset == raw.size.toULong()) mode = 5
                }
                'X' -> { stopped = true; if (mode == 1) mode = 2 }
                else -> error("Unexpected vendor control")
            }
        }

        override suspend fun nextPacket(waitMs: Long): ByteArray? {
            if (!notified || mode != 1 || sent >= raw.size) {
                if (waitMs > 0) delay(1)
                return null
            }
            val count = minOf(2048, raw.size - sent)
            val b = ByteBuffer.allocate(42 + count).order(ByteOrder.LITTLE_ENDIAN)
            b.putLong(sid.toLong())
            b.putLong(sent.toLong())
            b.putLong(sent.toLong())
            b.putInt(sent / 4)
            b.putInt((sent / 4) and 0xffffff)
            b.putInt(sent / 4)
            b.putInt(sent / 4 + 1)
            b.putShort(count.toShort())
            b.put(raw, sent, count)
            sent += count
            if (sent == raw.size) onFinished()
            return b.array()
        }
        override fun close() {}
    }

    @Test fun manualStopAfterMoreThanOneMiBAllowsVerifiedSource() = runBlocking {
        val dir = folder.newFolder()
        val engine = V4CaptureEngine(dir)
        val fake = StreamingDevice { engine.stop() }
        val result = engine.record(fake, seconds = null)
        val report = JSONObject(result.readText())
        assertEquals("PASS", report.getString("integrity"))
        assertEquals(5, report.getJSONObject("last_status").getInt("mode"))
        assertTrue("No mid-recording ACKs", fake.liveAcks >= 5)
        assertTrue(fake.stopped)
        assertEquals(fake.raw.size.toLong(), report.getJSONObject("last_status").getLong("acknowledged"))
        assertEquals(fake.crc, report.getJSONObject("last_status").getLong("crc32"))
        assertArrayEquals(fake.raw,
            dir.resolve(result.name.removeSuffix(".result.json") + ".fifo.bin").readBytes())
    }

    @Test fun explicitTimedDurationOverSixtySecondsIsAcceptedAndManuallyStoppable() = runBlocking {
        val dir = folder.newFolder()
        val engine = V4CaptureEngine(dir)
        val fake = StreamingDevice { engine.stop() }
        val result = engine.record(fake, seconds = 120)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
        assertTrue(fake.liveAcks >= 5)
    }
}
