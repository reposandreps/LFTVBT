package org.lftvbt.collector

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32

class CalibrationQualityTest {
    @get:Rule val temp = TemporaryFolder()

    private fun fixture(name: String, gravity: List<Int> = listOf(0, 0, 4096),
                        moving: Boolean = false, integrity: String = "PASS",
                        frames: Int = 4000): File {
        val directory = temp.root
        val raw = ByteBuffer.allocate(frames * 13).order(ByteOrder.LITTLE_ENDIAN)
        repeat(frames) { i ->
            raw.put(0x8c.toByte())
            raw.putShort((if (moving) if (i % 2 == 0) 1000 else -1000 else 8).toShort())
            raw.putShort(0); raw.putShort(0)
            gravity.forEach { raw.putShort(it.toShort()) }
        }
        val bytes = raw.array()
        File(directory, "$name.fifo.bin").writeBytes(bytes)
        File(directory, "$name.anchors.jsonl").writeText(
            "{\"start\":0,\"fifo_end_us\":4294960000}\n" +
            "{\"start\":10400,\"fifo_end_us\":992704}\n")
        val status = JSONObject().put("version", 4).put("mode", 5).put("session", 42)
            .put("odr_hz", 800).put("produced", bytes.size).put("acknowledged", bytes.size)
            .put("dropped_bytes", 0).put("bus_errors", 0)
            .put("crc32", CRC32().apply { update(bytes) }.value)
        return File(directory, "$name.result.json").apply {
            writeText(JSONObject().put("integrity", integrity).put("session", 42)
                .put("last_status", status).toString())
        }
    }

    @Test fun stationaryPoseHasIndependentQualityAndOriginalsRemainUnchanged() {
        val result = fixture("stationary")
        val raw = File(temp.root, "stationary.fifo.bin")
        val original = raw.readBytes()
        val resultBytes = result.readBytes()
        val reading = CalibrationQuality.analyze(result)
        assertEquals("PASS", reading.report.getString("stationary_qc"))
        assertEquals("PASS", reading.report.getString("capture_integrity"))
        assertEquals(800.0, reading.report.getDouble("rate_hz_estimated"), 0.001)
        assertEquals("fifo-anchor cadence estimate", reading.report.getString("timing_basis"))
        assertEquals(2400, reading.report.getInt("window_samples"))
        assertEquals(listOf(0.0, 0.0, 1.0), reading.direction)
        CalibrationQuality.save(result, reading.report)
        assertTrue(File(temp.root, "stationary.calibration.json").isFile)
        assertArrayEquals(original, raw.readBytes())
        assertArrayEquals(resultBytes, result.readBytes())
        assertThrows(IllegalArgumentException::class.java) { CalibrationQuality.save(result, reading.report) }
    }

    @Test fun highBitUnsignedSourceIdRemainsExactInCalibrationAndZip() {
        val result = fixture("high_bit")
        val exact = "18446744073709551614"
        result.writeText(result.readText().replace("\"session\":42", "\"session\":" + exact))
        val reading = CalibrationQuality.analyze(result)
        CalibrationQuality.save(result, reading.report)
        val sidecar = File(temp.root, "high_bit.calibration.json")
        val original = sidecar.readBytes()
        assertTrue(Regex("\"capture_session\"\\s*:\\s*" + exact + "(?=\\s*[,}])").containsMatchIn(sidecar.readText()))
        val out = java.io.ByteArrayOutputStream()
        PairedTrialZipExport.export(temp.root, "high_bit", out)
        java.util.zip.ZipInputStream(java.io.ByteArrayInputStream(out.toByteArray())).use { zip ->
            var found = false
            while (true) {
                val entry = zip.nextEntry ?: break
                if (entry.name.endsWith(".calibration.json")) {
                    assertArrayEquals(original, zip.readBytes())
                    found = true
                }
                zip.closeEntry()
            }
            assertTrue(found)
        }
        assertArrayEquals(original, sidecar.readBytes())
        // Adjacent high-bit IDs can be identical as Double, but must fail exact comparison.
        val source = result.readText()
        result.writeText(source.replaceFirst(exact, "18446744073709551615"))
        assertThrows(IllegalArgumentException::class.java) { CalibrationQuality.analyze(result) }
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(temp.root, "high_bit", java.io.ByteArrayOutputStream())
        }
    }

    @Test fun movingCaptureCanBeRawPassButNotStationaryPass() {
        val reading = CalibrationQuality.analyze(fixture("moving", moving = true))
        assertEquals("PASS", reading.report.getString("capture_integrity"))
        assertEquals("REVIEW", reading.report.getString("stationary_qc"))
        assertTrue(reading.warnings.isNotEmpty())
    }

    @Test fun corruptFailedAndTooShortCapturesCannotQualify() {
        val bad = fixture("corrupt")
        File(temp.root, "corrupt.fifo.bin").apply {
            val data = readBytes(); data[12] = 1; writeBytes(data)
        }
        assertThrows(IllegalArgumentException::class.java) { CalibrationQuality.analyze(bad) }
        val failed = fixture("failed", integrity = "FAIL")
        assertThrows(IllegalArgumentException::class.java) { CalibrationQuality.analyze(failed) }
        val short = fixture("short", frames = 100)
        assertThrows(IllegalArgumentException::class.java) { CalibrationQuality.analyze(short) }
    }

    @Test fun allModesHaveDesktopOrderAndRequireDistinctAcceptedSources() {
        val x = listOf(1.0, 0.0, 0.0)
        val y = listOf(0.0, 1.0, 0.0)
        val z = listOf(0.0, 0.0, 1.0)
        val sequence = listOf(z, x, y, z.map { -it }, x.map { -it }, y.map { -it })
        assertEquals(listOf("back", "long_edge", "short_edge",
            "opposite_back", "opposite_long_edge", "opposite_short_edge"),
            CalibrationQuality.poses.getValue("Extended"))
        for ((mode, poses) in CalibrationQuality.poses) {
            var run = CalibrationRun(mode = mode, device = "test", active = true)
            poses.forEachIndexed { index, pose ->
                assertEquals(pose, run.nextPose)
                assertTrue(run.active)
                run = run.accept(pose, "test-$index", sequence[index])
            }
            assertFalse(run.active)
            assertNull(run.nextPose)
            assertEquals(poses.size, run.captures.size)
        }
        val first = CalibrationRun(mode = "Standard", active = true)
            .accept("back", "first", z)
        assertThrows(IllegalArgumentException::class.java) { first.accept("short_edge", "wrong", y) }
        assertThrows(IllegalArgumentException::class.java) { first.accept("long_edge", "first", x) }
        assertThrows(IllegalArgumentException::class.java) { first.accept("long_edge", "same-axis", z) }
        val previous = mapOf("back" to z, "long_edge" to x, "short_edge" to y)
        assertNotNull(CalibrationQuality.poseWarning("Extended", "opposite_back", z, previous))
        assertNull(CalibrationQuality.poseWarning("Extended", "opposite_back", sequence[3], previous))
    }
}