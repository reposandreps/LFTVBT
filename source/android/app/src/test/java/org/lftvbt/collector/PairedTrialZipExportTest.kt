package org.lftvbt.collector

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.CRC32
import java.util.zip.ZipInputStream

class PairedTrialZipExportTest {
    @get:Rule val temp = TemporaryFolder()

    private fun prepare(prefix: String, withReference: Boolean,
                        folder: File = temp.newFolder(), session: Int = 777): Pair<File, ByteArray> {
        val raw = ByteArray(128_000) { (it % 251).toByte() }
        val crc = CRC32().apply { update(raw) }.value
        folder.resolve(prefix + ".fifo.bin").writeBytes(raw)
        folder.resolve(prefix + ".anchors.jsonl").writeText("{\"start\":0}\n")
        folder.resolve(prefix + ".state.json").writeText("{\"version\":4,\"session\":" + session + ",\"acked_offset\":" + raw.size +
            ",\"crc32\":" + crc + "}")
        folder.resolve(prefix + ".result.json").writeText(JSONObject()
            .put("integrity", "PASS").put("session", session).put("error", JSONObject.NULL)
            .put("last_status", JSONObject().put("version", 4).put("mode", 5)
                .put("session", session).put("dropped_bytes", 0).put("bus_errors", 0)
                .put("crc32", crc).put("produced", raw.size)
                .put("acknowledged", raw.size)).toString())
        folder.resolve(prefix + ".trial.json").writeText(JSONObject()
            .put("capture_kind", "trial")
            .put("details", JSONObject()
                .put("reference_device", if (withReference) "RepOne" else "None")).toString())
        if (withReference) {
            folder.resolve(prefix + ".repone.jsonl").writeText(
                "{\"event\":\"session_start\"}\n{\"event\":\"notification\",\"hex\":\"000102\"}\n")
            folder.resolve(prefix + ".repone.report.json").writeText(JSONObject()
                .put("integrity", "INCOMPLETE")
                .put("summary_count", 6).put("expected_repetitions", 5)
                .put("malformed_packets", 0).put("duplicate_rep_ids", 0).toString())
            folder.resolve(prefix + ".reference-link.json").writeText(JSONObject()
                .put("trial_prefix", prefix).put("reference_type", "repone")
                .put("raw_file", prefix + ".repone.jsonl")
                .put("report_file", prefix + ".repone.report.json").toString())
        }
        return folder to raw
    }

    private fun readArchive(data: ByteArray): Map<String, ByteArray> {
        val entries = linkedMapOf<String, ByteArray>()
        ZipInputStream(ByteArrayInputStream(data)).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                assertFalse("Duplicate entry " + entry.name, entries.containsKey(entry.name))
                entries[entry.name] = zip.readBytes()
                zip.closeEntry()
            }
        }
        return entries
    }

    @Test fun pairedZipIncludesAllEightOriginalsAndVerifiedManifest() {
        val prefix = "trial_abc"
        val (folder, original) = prepare(prefix, true)
        val copies = folder.listFiles()!!.associate { it.name to it.readBytes() }
        val out = ByteArrayOutputStream()
        val manifest = PairedTrialZipExport.export(folder, prefix, out)
        val zip = readArchive(out.toByteArray())
        assertEquals(9, zip.size)
        assertEquals("lftvbt-capture-bundle", manifest.getString("format"))
        assertEquals(2, manifest.getInt("schema_version"))
        val trial = manifest.getJSONArray("trials").getJSONObject(0)
        val id = trial.getString("trial_id")
        assertArrayEquals(original, zip["trials/" + id + "/raw_fifo.fifo.bin"])
        assertTrue(zip.containsKey("trials/" + id + "/repone_raw.repone.jsonl"))
        val ref = trial.getJSONObject("reference")
        assertEquals("repone", ref.getString("type"))
        assertEquals("INCOMPLETE", ref.getString("integrity_original"))
        assertTrue(ref.getBoolean("expected_count_mismatch"))
        val fromZip = JSONObject(String(zip.getValue("manifest.json")))
        val inventory = fromZip.getJSONArray("trials").getJSONObject(0)
            .getJSONArray("artifacts")
        assertEquals(8, inventory.length())
        for (i in 0 until inventory.length()) {
            val f = inventory.getJSONObject(i)
            val name = f.getString("path")
            val bytes = zip.getValue(name)
            val sha = MessageDigest.getInstance("SHA-256").digest(bytes)
                .joinToString("") { "%02x".format(it.toInt() and 0xff) }
            assertEquals(bytes.size.toLong(), f.getLong("bytes"))
            assertEquals(sha, f.getString("sha256"))
        }
        for ((name, data) in copies) assertArrayEquals(data, folder.resolve(name).readBytes())
    }

    @Test fun m5OnlyZipContainsNoFabricatedReference() {
        val (folder, _) = prepare("m5_only", false)
        val out = ByteArrayOutputStream()
        val manifest = PairedTrialZipExport.export(folder, "m5_only", out)
        assertEquals(1, manifest.getInt("schema_version"))
        assertEquals("lftvbt-capture-bundle", manifest.getString("format"))
        assertFalse(manifest.getJSONArray("trials").getJSONObject(0).has("reference"))
        assertEquals(6, readArchive(out.toByteArray()).size)
    }

    @Test fun brokenReferenceSidecarsCannotBeSilentlyOmitted() {
        val (folder, _) = prepare("broken_pair", true)
        folder.resolve("broken_pair.repone.report.json").delete()
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, "broken_pair", ByteArrayOutputStream())
        }
    }

    @Test fun forgedPassCrcCannotProduceAUsableExport() {
        val (folder, _) = prepare("bad_crc", false)
        folder.resolve("bad_crc.fifo.bin").appendBytes(byteArrayOf(0x12))
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, "bad_crc", ByteArrayOutputStream())
        }
    }

    @Test fun mixedBatchPreservesDistinctTrialsWithoutInventingReference() {
        val folder = temp.newFolder()
        prepare("one", false, folder, 100)
        prepare("two", true, folder, 101)
        val out = ByteArrayOutputStream()
        val manifest = PairedTrialZipExport.export(folder, listOf("one", "two"), out)
        assertEquals(2, manifest.getInt("schema_version"))
        val trials = manifest.getJSONArray("trials")
        assertEquals(2, trials.length())
        assertFalse(trials.getJSONObject(0).has("reference"))
        assertTrue(trials.getJSONObject(1).has("reference"))
        assertEquals(14, readArchive(out.toByteArray()).size)
    }

    @Test fun failedTrialCannotEnterNormalBatch() {
        val folder = temp.newFolder()
        prepare("failed", false, folder)
        val file = folder.resolve("failed.result.json")
        file.writeText(JSONObject(file.readText()).put("integrity", "FAIL").toString())
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, listOf("failed"), ByteArrayOutputStream())
        }
    }

    @Test fun duplicateSelectionRejected() {
        val (folder, _) = prepare("one", false)
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, listOf("one", "one"), ByteArrayOutputStream())
        }
    }

    @Test fun unsafePrefixIsRejected() {
        val folder = temp.newFolder()
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, "../other", ByteArrayOutputStream())
        }
    }

    @Test fun rawMemberBeyond64MiBStreamsWithMatchingSourceDigest() {
        val prefix = "large_fifo"
        val (folder, _) = prepare(prefix, false)
        val frame = ByteBuffer.allocate(13).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x8c.toByte()).putShort(1).putShort(2).putShort(3)
            .putShort(100).putShort(200).putShort(300).array()
        val size = (64L * 1024 * 1024 / frame.size + 1) * frame.size
        val raw = folder.resolve("$prefix.fifo.bin")
        val chunk = ByteArray(frame.size * 4096) { frame[it % frame.size] }
        val crc = CRC32()
        val sha = MessageDigest.getInstance("SHA-256")
        raw.outputStream().buffered().use { out ->
            var remaining = size
            while (remaining > 0) {
                val n = minOf(remaining, chunk.size.toLong()).toInt()
                out.write(chunk, 0, n)
                crc.update(chunk, 0, n)
                sha.update(chunk, 0, n)
                remaining -= n
            }
        }
        val expected = "2f8b64b6f99d1acf427bc1630f42fe17d2685962abb2d44836698d609fe2ee73"
        fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 0xff) }
        assertEquals(67108873L, size)
        assertEquals(2080624034L, crc.value)
        assertEquals(expected, hex(sha.digest()))
        for (suffix in listOf(".state.json", ".result.json")) {
            val file = folder.resolve(prefix + suffix)
            val data = JSONObject(file.readText())
            if (suffix == ".state.json")
                data.put("acked_offset", size).put("crc32", crc.value)
            else data.getJSONObject("last_status").put("produced", size)
                .put("acknowledged", size).put("crc32", crc.value)
            file.writeText(data.toString())
        }
        val target = temp.newFile("large.zip")
        val manifest = target.outputStream().use { PairedTrialZipExport.export(folder, prefix, it) }
        val artifacts = manifest.getJSONArray("trials").getJSONObject(0).getJSONArray("artifacts")
        val member = (0 until artifacts.length()).map { artifacts.getJSONObject(it) }
            .single { it.getString("role") == "raw_fifo" }
        assertEquals(size, member.getLong("bytes"))
        assertEquals(expected, member.getString("sha256"))
        var found = false
        ZipInputStream(target.inputStream().buffered()).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                if (entry.name == member.getString("path")) {
                    val digest = MessageDigest.getInstance("SHA-256")
                    val buffer = ByteArray(64 * 1024)
                    var read = 0L
                    while (true) {
                        val n = zip.read(buffer)
                        if (n < 0) break
                        digest.update(buffer, 0, n)
                        read += n
                    }
                    assertEquals(size, read)
                    assertEquals(expected, hex(digest.digest()))
                    found = true
                }
                zip.closeEntry()
            }
        }
        assertTrue(found)
        assertEquals(size, raw.length())
    }

    @Test fun oversizedRawAndSidecarRejectedBeforeReading() {
        val (folder, _) = prepare("raw_cap", false)
        RandomAccessFile(folder.resolve("raw_cap.fifo.bin"), "rw").use {
            it.setLength(1024L * 1024 * 1024 + 1)
        }
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, "raw_cap", ByteArrayOutputStream())
        }
        prepare("sidecar_cap", false, folder, 778)
        RandomAccessFile(folder.resolve("sidecar_cap.anchors.jsonl"), "rw").use {
            it.setLength(64L * 1024 * 1024 + 1)
        }
        assertThrows(IllegalArgumentException::class.java) {
            PairedTrialZipExport.export(folder, "sidecar_cap", ByteArrayOutputStream())
        }
    }
}