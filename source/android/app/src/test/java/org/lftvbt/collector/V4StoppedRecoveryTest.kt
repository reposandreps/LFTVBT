package org.lftvbt.collector

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32

/** Recover the same immutable PSRAM session without issuing a new START. */
class V4StoppedRecoveryTest {
    @get:Rule val folder = TemporaryFolder()

    private class StoppedDevice(
        private val oldAck: ULong = 0UL,
        private val oldest: ULong = 0UL,
        private val corruptSourceCrc: Boolean = false,
        initialMode: Int = 2,
        private val firstReplayPacketOnly: Boolean = false,
        private val disconnectDuringReplay: Boolean = false
    ) : V4Connection {
        val sid = 15254330829293459029UL
        val raw = ByteArray(212) { i -> (i * 7).toByte() }
        val crc = CRC32().apply { update(raw) }.value
        private var acked = oldAck
        private var mode = initialMode
        private var listening = false
        private val fifo = ArrayDeque<ByteArray>()
        var resumed = false
        var sentStart = false
        var stopCommands = 0
        val replayOffsets = mutableListOf<ULong>()
        val durableAcks = mutableListOf<ULong>()
        private var alive = true
        override val connected get() = alive
        override val overflowed = false

        override suspend fun status() = V4Wire.Status(
            mode, 800, sid, oldest, raw.size.toULong(), acked,
            if (corruptSourceCrc) crc xor 1L else crc, 0, 0, 0, 0, 0, 185, 1
        )

        private fun packet(offset: Int, bytes: ByteArray): ByteArray {
            return ByteBuffer.allocate(V4Wire.fragmentHeaderBytes + bytes.size)
                .order(ByteOrder.LITTLE_ENDIAN)
                .putLong(sid.toLong()).putLong(offset.toLong()).putLong(0L)
                .putInt(9000).putInt(42).putInt(8990).putInt(9000)
                .putShort(bytes.size.toShort()).put(bytes).array()
        }

        override suspend fun subscribe() { listening = true }
        override suspend fun unsubscribe() { listening = false }
        override suspend fun writeControl(value: ByteArray) {
            val b = ByteBuffer.wrap(value).order(ByteOrder.LITTLE_ENDIAN)
            when (b.get().toInt().toChar()) {
                'R' -> {
                    require(b.long.toULong() == sid)
                    val offset = b.long.toInt()
                    require(offset >= oldest.toInt() && offset >= acked.toInt())
                    replayOffsets.add(offset.toULong())
                    resumed = true
                    fifo.clear()
                    var cursor = offset
                    while (cursor < raw.size) {
                        val end = minOf(cursor + 80, raw.size)
                        fifo.add(packet(cursor, raw.copyOfRange(cursor, end)))
                        cursor = end
                        if (firstReplayPacketOnly && replayOffsets.size == 1) break
                    }
                }
                'A' -> {
                    require(b.long.toULong() == sid)
                    acked = b.long.toULong()
                    durableAcks.add(acked)
                    if (acked == raw.size.toULong()) mode = 5
                }
                'X' -> { stopCommands++; if (mode == 1) mode = 2 }
                'S' -> { sentStart = true; error("Recovery must never START") }
                else -> error("Unexpected control")
            }
        }
        override suspend fun nextPacket(waitMs: Long): ByteArray? {
            val packet = if (listening) fifo.removeFirstOrNull() else null
            if (packet != null && disconnectDuringReplay) alive = false
            return packet
        }
        override fun close() { }
    }

    @Test fun recoversOriginalStoppedBytesAndAcknowledgesAfterPersistence() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice()
        val result = V4CaptureEngine(directory).recoverStopped(device)
        val json = JSONObject(result.readText())
        assertTrue(device.resumed)
        assertFalse(device.sentStart)
        assertEquals(listOf(device.raw.size.toULong()), device.durableAcks)
        assertEquals("PASS", json.getString("integrity"))
        assertEquals(device.sid.toString(), json.get("session").toString())
        val data = File(directory, result.name.removeSuffix(".result.json") + ".fifo.bin")
        assertArrayEquals(device.raw, data.readBytes())
        assertEquals(5, device.status().mode)
        assertEquals(device.raw.size.toULong(), device.status().acknowledged)
        assertTrue(File(directory, result.name.removeSuffix(".result.json") + ".state.json").exists())
    }

    @Test fun crcMismatchCannotAcknowledgeOrEvictOriginalDeviceSource() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(corruptSourceCrc = true)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Bad source CRC must reject recovery before ACK")
        } catch (_: IllegalArgumentException) { }
        assertTrue(device.resumed)
        assertTrue(device.durableAcks.isEmpty())
        assertEquals(2, device.status().mode)
        val report = directory.listFiles { file -> file.name.endsWith(".result.json") }!!.single()
        assertEquals("FAIL", JSONObject(report.readText()).getString("integrity"))
        assertTrue(directory.listFiles()!!.any { it.name.endsWith(".fifo.bin") && it.length() > 0 })
    }

    @Test fun refusesPartialPreviouslyAckedSourceWithoutCreatingFiles() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 1UL, oldest = 1UL)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Partly ACKed source cannot be copied from offset zero")
        } catch (_: IllegalArgumentException) { }
        assertFalse(device.resumed)
        assertTrue(device.durableAcks.isEmpty())
        assertTrue(directory.listFiles().isNullOrEmpty())
    }

    private fun checkpoint(directory: File, device: StoppedDevice, offset: Int,
                           prefix: String = "original", corrupt: Boolean = false) {
        V4CaptureStore(directory, prefix, device.sid).use { store ->
            store.accept(V4Wire.Fragment(device.sid, 0UL, 0UL,
                9000, 42, 8990, 9000, device.raw.copyOfRange(0, offset)))
            store.checkpoint()
            store.writeResult("FAIL", null, 1, 0, 0, 0, "Link lost")
        }
        if (corrupt) File(directory, "$prefix.fifo.bin").apply {
            val data = readBytes(); data[0] = (data[0].toInt() xor 1).toByte(); writeBytes(data)
        }
    }

    private fun originals(directory: File) = directory.listFiles()!!.associate {
        it.name to it.readBytes()
    }

    private fun assertOriginals(directory: File, before: Map<String, ByteArray>) {
        before.forEach { (name, bytes) -> assertArrayEquals(name, bytes, File(directory, name).readBytes()) }
    }

    @Test fun recoversPartlyAckedSourceFromLargerDurablePrefix() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL)
        checkpoint(directory, device, 120)
        val before = originals(directory)
        val result = V4CaptureEngine(directory).recoverStopped(device)
        val report = JSONObject(result.readText())
        assertEquals("PASS", report.getString("integrity"))
        assertEquals("original", report.getString("recovered_from_prefix"))
        assertEquals(listOf(120UL), device.replayOffsets)
        assertEquals(listOf(device.raw.size.toULong()), device.durableAcks)
        assertEquals(0, device.stopCommands)
        assertFalse(device.sentStart)
        assertArrayEquals(device.raw, File(directory,
            result.name.removeSuffix(".result.json") + ".fifo.bin").readBytes())
        assertOriginals(directory, before)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Already verified source cannot produce a duplicate PASS")
        } catch (_: IllegalArgumentException) { }
    }

    @Test fun explicitRecoveryStopsOnlyMatchingInterruptedSession() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL, initialMode = 1)
        checkpoint(directory, device, 120)
        val before = originals(directory)
        val result = V4CaptureEngine(directory).recoverStopped(device)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
        assertEquals(1, device.stopCommands)
        assertFalse(device.sentStart)
        assertOriginals(directory, before)

        val unrelated = StoppedDevice(initialMode = 1)
        val other = folder.newFolder()
        try {
            V4CaptureEngine(other).recoverStopped(unrelated)
            fail("No local session; must not STOP an unrelated recording")
        } catch (_: IllegalArgumentException) { }
        assertEquals(0, unrelated.stopCommands)
        assertTrue(unrelated.durableAcks.isEmpty())
    }

    @Test fun newStartCannotOverwriteFinalAckedPendingSource() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 212UL, oldest = 212UL, initialMode = 5)
        checkpoint(directory, device, device.raw.size)
        val before = originals(directory)
        try {
            V4CaptureEngine(directory).record(device, seconds = 1)
            fail("Pending original final-ACK session must be finalized first")
        } catch (_: IllegalArgumentException) { }
        assertFalse(device.sentStart)
        assertTrue(device.durableAcks.isEmpty())
        assertOriginals(directory, before)
    }

    @Test fun canFinalizeAfterAckSucceededBeforeResultWasWritten() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 212UL, oldest = 212UL, initialMode = 5)
        checkpoint(directory, device, device.raw.size)
        val before = originals(directory)
        val result = V4CaptureEngine(directory).recoverStopped(device)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
        assertFalse(device.resumed)
        assertTrue(device.durableAcks.isEmpty())
        assertOriginals(directory, before)
    }

    @Test fun corruptOrInsufficientLocalPrefixDoesNotStopOrAck() = runBlocking {
        val cases = listOf(80 to false, 150 to true)
        for ((offset, corrupt) in cases) {
            val directory = folder.newFolder()
            val device = StoppedDevice(oldAck = 120UL, oldest = 120UL, initialMode = 1)
            checkpoint(directory, device, offset, corrupt = corrupt)
            val before = originals(directory)
            try {
                V4CaptureEngine(directory).recoverStopped(device)
                fail("Unsafe local prefix must fail before source commands")
            } catch (_: IllegalArgumentException) { }
            assertEquals(0, device.stopCommands)
            assertTrue(device.durableAcks.isEmpty())
            assertFalse(device.resumed)
            assertOriginals(directory, before)
        }
    }

    @Test fun fullCrcMismatchAfterPartialReplayCannotAdvanceDeviceAck() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL, corruptSourceCrc = true)
        checkpoint(directory, device, 120)
        val before = originals(directory)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Source CRC mismatch must fail before final ACK")
        } catch (_: IllegalArgumentException) { }
        assertEquals(listOf(120UL), device.replayOffsets)
        assertTrue(device.durableAcks.isEmpty())
        assertOriginals(directory, before)
    }

    @Test fun incompleteReplayRetriesFromNewDurableOffsetWithoutIntermediateAck() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL, firstReplayPacketOnly = true)
        checkpoint(directory, device, 120)
        val before = originals(directory)
        val result = V4CaptureEngine(directory).recoverStopped(device)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
        assertEquals(listOf(120UL, 200UL), device.replayOffsets)
        assertEquals(listOf(212UL), device.durableAcks)
        assertOriginals(directory, before)
    }

    @Test fun interruptedRecoveryCanRetryFromItsOwnDurableCheckpoint() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL, disconnectDuringReplay = true)
        checkpoint(directory, device, 120)
        val original = originals(directory)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Disconnected replay cannot PASS")
        } catch (_: IllegalArgumentException) { }
        assertTrue(device.durableAcks.isEmpty())
        assertOriginals(directory, original)
        val failedAttempt = directory.listFiles()!!.single {
            it.name.endsWith("-recovery.result.json")
        }
        assertEquals("FAIL", JSONObject(failedAttempt.readText()).getString("integrity"))
        val beforeRetry = originals(directory)
        val next = StoppedDevice(oldAck = 80UL)
        val result = V4CaptureEngine(directory).recoverStopped(next)
        assertEquals("PASS", JSONObject(result.readText()).getString("integrity"))
        assertEquals(listOf(200UL), next.replayOffsets)
        assertEquals(listOf(212UL), next.durableAcks)
        assertOriginals(directory, beforeRetry)
    }

    @Test fun lostDeviceSessionCannotSendRecoveryCommands() = runBlocking {
        val directory = folder.newFolder()
        val device = StoppedDevice(oldAck = 80UL, initialMode = 4)
        checkpoint(directory, device, 120)
        val before = originals(directory)
        try {
            V4CaptureEngine(directory).recoverStopped(device)
            fail("Device reports DATA LOST")
        } catch (_: IllegalArgumentException) { }
        assertEquals(0, device.stopCommands)
        assertFalse(device.resumed)
        assertTrue(device.durableAcks.isEmpty())
        assertEquals(before.keys, originals(directory).keys)
        assertOriginals(directory, before)
    }
}