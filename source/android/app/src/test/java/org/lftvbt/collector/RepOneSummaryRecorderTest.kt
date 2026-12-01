package org.lftvbt.collector

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files

internal class RepOneSummaryRecorderTest {
    private fun summary(id: Int, rep: Int): ByteArray =
        ByteBuffer.allocate(22).order(ByteOrder.LITTLE_ENDIAN).apply {
            listOf(id, rep, 1333, 625, 2040, 400, 1200, 229, 0xffff, 0xffff, 610)
                .forEach { putShort(it.toShort()) }
        }.array()

    private class FakeRepOne(
        val values: List<RepOneNotification>,
        val onLast: () -> Unit
    ) : RepOneConnection {
        override val connected = true
        override val overflowed = false
        private var i = 0
        var subscribes = 0
        override suspend fun subscribeSummary() { subscribes++ }
        override fun discardBeforeStart() {}
        override suspend fun nextSummary(waitMs: Long): RepOneNotification? {
            if (i >= values.size) return null
            val item = values[i++]
            if (i == values.size) onLast()
            return item
        }
        override fun close() {}
    }

    @Test fun preservesOriginalSummaryBytesAndIndependentReport() = runBlocking {
        val folder = Files.createTempDirectory("repone-summary-test").toFile()
        try {
            val recorder = RepOneSummaryRecorder(folder, "trial_1", "AA:BB:CC", 2)
            val packets = listOf(
                RepOneNotification(summary(4, 20), 1_000_000_000L, 500L),
                RepOneNotification(summary(5, 21), 1_100_000_000L, 650L)
            )
            val fake = FakeRepOne(packets) { recorder.stop() }
            val result = recorder.capture(fake, 2)
            assertEquals(1, fake.subscribes)
            val report = JSONObject(result.readText())
            assertEquals("SUMMARY_CAPTURED_UNVERIFIED", report.getString("integrity"))
            assertEquals(2, report.getInt("summary_count"))
            assertEquals(2, report.getJSONArray("summaries").length())
            assertEquals(1.333, report.getJSONArray("summaries")
                .getJSONObject(0).getDouble("mean_velocity_m_s"), 0.0001)
            assertEquals(229, report.getJSONArray("summaries")
                .getJSONObject(0).getInt("sample_count"))
            val lines = folder.resolve("trial_1.repone.jsonl").readLines()
            assertEquals(4, lines.size)
            assertEquals(packets[0].payload.joinToString("") { "%02x".format(it.toInt() and 0xff) },
                JSONObject(lines[1]).getString("hex"))
            assertEquals(500L, JSONObject(lines[1]).getLong("time_monotonic_ns"))
            assertEquals("repone", JSONObject(
                folder.resolve("trial_1.reference-link.json").readText())
                .getString("reference_type"))
            assertFalse(folder.resolve("trial_1.result.json").exists())
        } finally { folder.deleteRecursively() }
    }

    @Test fun zeroSummariesNeverCountsAsVerified() = runBlocking {
        val folder = Files.createTempDirectory("repone-empty-test").toFile()
        try {
            val recorder = RepOneSummaryRecorder(folder, "trial_empty", "AA:BB", null)
            // 1s minimum source capture: don't wait for clock, stop on subscribe.
            val fake = object : RepOneConnection {
                override val connected = true
                override val overflowed = false
                override suspend fun subscribeSummary() { recorder.stop() }
                override fun discardBeforeStart() {}
                override suspend fun nextSummary(waitMs: Long): RepOneNotification? = null
                override fun close() {}
            }
            val report = JSONObject(recorder.capture(fake, 1).readText())
            assertEquals("INCOMPLETE", report.getString("integrity"))
            assertEquals(0, report.getInt("summary_count"))
        } finally { folder.deleteRecursively() }
    }

    @Test fun duplicateRepIdsAreNotCountedAsComplete() = runBlocking {
        val folder = Files.createTempDirectory("repone-duplicate-test").toFile()
        try {
            val recorder = RepOneSummaryRecorder(folder, "trial_dup", "AA:BB", null)
            val fake = FakeRepOne(listOf(
                RepOneNotification(summary(1, 1), 100L, 50L),
                RepOneNotification(summary(1, 1), 200L, 75L)
            )) { recorder.stop() }
            val result = JSONObject(recorder.capture(fake, 1).readText())
            assertEquals("INCOMPLETE", result.getString("integrity"))
            assertEquals(1, result.getInt("duplicate_rep_ids"))
        } finally { folder.deleteRecursively() }
    }

    @Test fun extraValidRepsAreCountWarningNotPacketLoss() = runBlocking {
        val folder = Files.createTempDirectory("repone-mismatch-test").toFile()
        try {
            val recorder = RepOneSummaryRecorder(folder, "trial_more", "AA:BB", 2)
            val fake = FakeRepOne(listOf(
                RepOneNotification(summary(7, 30), 100L, 50L),
                RepOneNotification(summary(8, 31), 200L, 75L),
                RepOneNotification(summary(9, 32), 300L, 95L)
            )) { recorder.stop() }
            val report = JSONObject(recorder.capture(fake, 1).readText())
            assertEquals("SUMMARY_CAPTURED_UNVERIFIED", report.getString("integrity"))
            assertTrue(report.getBoolean("expected_count_mismatch"))
            assertEquals(3, report.getInt("summary_count"))
            assertEquals(2, report.getInt("expected_repetitions"))
            assertEquals(0, report.getInt("duplicate_rep_ids"))
            assertEquals(0, report.getInt("malformed_packets"))
            val linked = JSONObject(folder.resolve("trial_more.reference-link.json").readText())
            assertEquals("SUMMARY_CAPTURED_UNVERIFIED", linked.getString("reference_integrity"))
        } finally { folder.deleteRecursively() }
    }

    @Test fun originalDecoderRejectsShortPayload() {
        assertThrows(IllegalArgumentException::class.java) {
            RepOneWire.readSummary(byteArrayOf(1, 2))
        }
    }
}