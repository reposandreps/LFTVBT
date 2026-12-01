package org.lftvbt.collector

import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32

class V4CaptureEngineTest {
    @get:Rule val folder = TemporaryFolder()

    private class FakeDevice(
        private val corruptFinalCrc: Boolean = false,
        private val disconnectOnPacket: Boolean = false,
        private val rejectCccdDisable: Boolean = false,
        private val rejectFirstStop: Boolean = false,
        private val suppressPackets: Boolean = false
    ) : V4Connection {
        private val sid = 77UL
        val raw = byteArrayOf(0x8c.toByte(), 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
        private val crc = CRC32().apply { update(raw) }.value
        private val fifo = ArrayDeque<ByteArray>()
        private var mode = 0
        private var acked = 0UL
        private var notificationsOn = false
        private var packetsIssued = false
        var stopWrites = 0
        private var stopRejected = false
        var unsubscribeCalls = 0
        override var connected = true
            private set
        override val overflowed = false

        override suspend fun subscribe() { notificationsOn = true }
        override suspend fun unsubscribe() {
            unsubscribeCalls++
            if (rejectCccdDisable) error("CCCD write failed 17")
            notificationsOn = false
        }

        override suspend fun status() = V4Wire.Status(
            mode = mode, odrHz = 809, session = if (mode == 0) 0UL else sid,
            oldest = 0UL, produced = if (mode == 0) 0UL else raw.size.toULong(),
            acknowledged = acked,
            crc32 = if (corruptFinalCrc) crc xor 1L else crc,
            droppedBytes = 0, busErrors = 0, notifyErrors = 0, replayBytes = 0,
            commandErrors = 0, peerMtu = 185, retainedRecords = 0
        )

        override suspend fun writeControl(value: ByteArray) {
            when (value[0].toInt().toChar()) {
                'S' -> { require(mode == 0); mode = 1 }
                'R' -> if (!packetsIssued) {
                    fifo.add(fragment())
                    packetsIssued = true
                }
                'X' -> {
                    stopWrites++
                    if (rejectFirstStop && !stopRejected) {
                        stopRejected = true
                        error("GATT 17 on STOP")
                    }
                    if (mode == 1) mode = 2
                }
                'A' -> {
                    val b = ByteBuffer.wrap(value).order(ByteOrder.LITTLE_ENDIAN)
                    b.position(9)
                    acked = b.long.toULong()
                    if (mode == 2 && acked == raw.size.toULong()) mode = 5
                }
                else -> error("Unexpected control")
            }
        }

        override suspend fun nextPacket(waitMs: Long): ByteArray? {
            if (!connected || !notificationsOn) return null
            if (suppressPackets) { delay(1); return null }
            val item = fifo.removeFirstOrNull()
            if (item != null && disconnectOnPacket) connected = false
            if (item != null) return item
            if (waitMs > 0) delay(waitMs.coerceAtMost(10))
            return null
        }

        private fun fragment(): ByteArray {
            val b = ByteBuffer.allocate(42 + raw.size).order(ByteOrder.LITTLE_ENDIAN)
            b.putLong(sid.toLong())
            b.putLong(0)
            b.putLong(0)
            b.putInt(1000)
            b.putInt(10)
            b.putInt(1010)
            b.putInt(1020)
            b.putShort(raw.size.toShort())
            b.put(raw)
            return b.array()
        }

        override fun close() { connected = false }
    }

    @Test fun missingDisconnectCallbackAndSilentNotificationsFailClosed() = runBlocking {
        val dir = folder.newFolder()
        val fake = FakeDevice(suppressPackets = true)
        try {
            V4CaptureEngine(dir, notificationIdleNs = 10_000_000L).record(fake)
            fail("Silent active raw stream must not hang indefinitely")
        } catch (_: IllegalStateException) { }
        assertFalse(fake.connected)
        val result = dir.listFiles { f -> f.name.endsWith(".result.json") }!!.single()
        assertEquals("FAIL", JSONObject(result.readText()).getString("integrity"))
    }

    @Test fun capturePersistsVerifiedFrameAndTerminalResult() = runBlocking {
        val folder = folder.newFolder()
        val fake = FakeDevice()
        val engine = V4CaptureEngine(folder)
        val result = engine.record(fake, seconds = 1)
        assertTrue(result.exists())
        val report = JSONObject(result.readText())
        assertEquals("PASS", report.getString("integrity"))
        assertEquals(77L, report.getLong("session"))
        val data = java.io.File(folder, result.name.removeSuffix(".result.json") + ".fifo.bin")
        assertArrayEquals(fake.raw, data.readBytes())
    }

    @Test fun captureNeverDisablesCccdDuringActiveStopAndReplay() = runBlocking {
        val folder = folder.newFolder()
        val fake = FakeDevice(rejectCccdDisable = true)
        val result = V4CaptureEngine(folder).record(fake, seconds = 1)
        // A Samsung Android 11 reported GATT 17 when attempting CCCD
        // disable before STOP. Recording now STOPs and verifies using the
        // existing active subscription; no CCCD disable is attempted.
        assertTrue(fake.stopWrites >= 1)
        assertEquals(0, fake.unsubscribeCalls)
        assertEquals(5, fake.status().mode)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
    }

    @Test fun failedInitialStopWriteIsRetriedWithoutRestartingSource() = runBlocking {
        val folder = folder.newFolder()
        val fake = FakeDevice(rejectFirstStop = true)
        try {
            V4CaptureEngine(folder).record(fake, seconds = 1)
            fail("Expected first STOP write to fail")
        } catch (_: IllegalStateException) { }
        assertTrue(fake.stopWrites >= 2)
        assertEquals(2, fake.status().mode)
        val report = folder.listFiles { f -> f.name.endsWith(".result.json") }!!.single()
        assertEquals("FAIL", JSONObject(report.readText()).getString("integrity"))
    }

    @Test fun corruptSourceCrcCannotBecomePass() = runBlocking {
        val folder = folder.newFolder()
        val fake = FakeDevice(corruptFinalCrc = true)
        val engine = V4CaptureEngine(folder)
        try {
            engine.record(fake, seconds = 1)
            fail("Expected final CRC failure")
        } catch (_: IllegalArgumentException) { }
        val outcomes = folder.listFiles { f -> f.name.endsWith(".result.json") }!!
        assertEquals(1, outcomes.size)
        assertEquals("FAIL", JSONObject(outcomes[0].readText()).getString("integrity"))
    }

    @Test fun disconnectRetainsRawEvidenceButDoesNotPass() = runBlocking {
        val folder = folder.newFolder()
        val fake = FakeDevice(disconnectOnPacket = true)
        val engine = V4CaptureEngine(folder)
        try {
            engine.record(fake, seconds = 1)
            fail("Expected link failure")
        } catch (_: IllegalArgumentException) { }
        val outcomes = folder.listFiles { f -> f.name.endsWith(".result.json") }!!
        assertEquals("FAIL", JSONObject(outcomes.single().readText()).getString("integrity"))
        assertTrue(folder.listFiles()!!.any { it.name.endsWith(".fifo.bin") })
    }
}