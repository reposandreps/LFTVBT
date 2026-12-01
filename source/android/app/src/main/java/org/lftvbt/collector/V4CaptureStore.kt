package org.lftvbt.collector

import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.math.BigInteger
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.zip.CRC32
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption

/**
 * One immutable v4 source session. Raw FIFO and timing anchors are the source
 * evidence; ACK is permitted only after both files and the checkpoint are
 * durable. Own this class from ONE serial receiver coroutine, never a GATT
 * callback. This intentionally mirrors firmware/receiver/v4_recovery.py.
 */
internal class V4CaptureStore(
    private val directory: File,
    val prefix: String,
    val session: ULong,
    resume: Boolean = false
) : AutoCloseable {
    companion object {
        // Files are bounded by the JVM/OS file-offset range and available storage,
        // not by a fixed 64 MiB application time-equivalent limit.
        const val MAX_RAW_BYTES = Long.MAX_VALUE
        fun newPrefix(): String = "v4-" +
            java.time.Instant.now().toString().replace(Regex("[^0-9A-Za-z]"), "-") +
            "-" + java.util.UUID.randomUUID().toString().take(8)

        private fun unsigned(value: ULong): BigInteger = BigInteger(value.toString())

        // Parse exact uint64 digits: Android JSON can round large session IDs.
        private fun sessionId(source: String): ULong {
            val matches = Regex("\"session\"\\s*:\\s*([0-9]+)(?=\\s*[,}])")
                .findAll(source).toList()
            require(matches.size == 1) { "Missing or ambiguous numeric session ID" }
            return matches.single().groupValues[1].toULong()
        }

        data class RecoveryCheckpoint(val prefix: String, val offset: ULong)

        fun recoveryCheckpoint(directory: File, status: V4Wire.Status): RecoveryCheckpoint? {
            val candidates = mutableListOf<RecoveryCheckpoint>()
            for (stateFile in directory.listFiles { f -> f.isFile && f.name.endsWith(".state.json") }
                ?: emptyArray()) {
                val prefix = stateFile.name.removeSuffix(".state.json")
                if (!prefix.matches(Regex("[a-zA-Z0-9_-]{1,100}"))) continue
                val source = stateFile.readText(Charsets.UTF_8)
                if (runCatching { sessionId(source) }.getOrNull() != status.session) continue
                val state = JSONObject(source)
                val result = File(directory, "$prefix.result.json")
                if (result.isFile) {
                    val integrity = JSONObject(result.readText(Charsets.UTF_8)).getString("integrity")
                    // Never create a second successful result for the same source.
                    if (integrity == "PASS" && status.mode == 5) return null
                    require(integrity != "PASS") { "This device session is already verified" }
                    require(integrity == "FAIL" || integrity == "PARTIAL") { "Unknown prior result" }
                }
                val offset = state.getLong("acked_offset")
                if (state.getInt("version") != 4 || offset < 0 ||
                    offset.toULong() < maxOf(status.oldest, status.acknowledged) ||
                    offset.toULong() > status.produced) continue
                if (File(directory, "$prefix.fifo.bin").length() < offset ||
                    !File(directory, "$prefix.fifo.bin").isFile ||
                    !File(directory, "$prefix.anchors.jsonl").isFile) continue
                candidates.add(RecoveryCheckpoint(prefix, offset.toULong()))
            }
            return candidates.sortedWith(compareByDescending<RecoveryCheckpoint> { it.offset }
                .thenBy { it.prefix }).firstOrNull()
        }

        /** Clone only the durable prefix. The old FAIL/PARTIAL result, raw bytes,
         * reference evidence and metadata must survive even if replay fails. */
        fun copyCheckpoint(directory: File, source: RecoveryCheckpoint, prefix: String,
                           session: ULong): V4CaptureStore {
            val suffixes = listOf(".fifo.bin", ".anchors.jsonl", ".state.json")
            val destinations = suffixes.map { File(directory, prefix + it) }
            require(destinations.none { it.exists() } &&
                !File(directory, "$prefix.result.json").exists()) { "Recovery prefix exists" }
            require(directory.usableSpace > source.offset.toLong()) { "Not enough space for recovery copy" }
            try {
                File(directory, source.prefix + ".fifo.bin").inputStream().use { input ->
                    FileOutputStream(destinations[0]).use { output ->
                        var remaining = source.offset.toLong()
                        val buffer = ByteArray(64 * 1024)
                        while (remaining > 0) {
                            val n = input.read(buffer, 0, minOf(remaining, buffer.size.toLong()).toInt())
                            require(n > 0) { "Original durable prefix truncated" }
                            output.write(buffer, 0, n)
                            remaining -= n
                        }
                        output.fd.sync()
                    }
                }
                for (i in 1..2) {
                    File(directory, source.prefix + suffixes[i]).inputStream().use { input ->
                        FileOutputStream(destinations[i]).use { output ->
                            input.copyTo(output)
                            output.fd.sync()
                        }
                    }
                }
                syncDirectory(directory)
                return V4CaptureStore(directory, prefix, session, resume = true).also {
                    // Revalidate the copied checkpoint before any device command.
                    if (it.acknowledged != source.offset ||
                        (source.offset > 0UL && it.anchors.keys.firstOrNull() != 0UL)) {
                        it.close()
                        error("Checkpoint offset or initial timing anchor invalid")
                    }
                }
            } catch (ex: Exception) {
                destinations.forEach { it.delete() }
                throw ex
            }
        }

        private fun syncDirectory(directory: File) {
            // Atomic rename alone does not promise survival across sudden loss
            // of power. If the directory cannot be synced, fail BEFORE ACK.
            FileChannel.open(directory.toPath(), StandardOpenOption.READ).use {
                it.force(true)
            }
        }
    }

    private val rawFile = File(directory, "$prefix.fifo.bin")
    private val anchorFile = File(directory, "$prefix.anchors.jsonl")
    private val stateFile = File(directory, "$prefix.state.json")
    private val resultFile = File(directory, "$prefix.result.json")
    private val anchors = linkedMapOf<ULong, Anchor>()
    private val raw: RandomAccessFile
    private val anchorOut: FileOutputStream
    private val checksum = CRC32()

    var received: ULong = 0UL
        private set
    var acknowledged: ULong = 0UL
        private set
    var gapAt: ULong? = null
        private set
    val crc32: Long get() = checksum.value

    data class Anchor(
        val blockStart: ULong,
        val fifoEndUs: Long,
        val tick24: Long,
        val clockStartUs: Long,
        val clockEndUs: Long
    ) {
        fun json(): JSONObject = JSONObject()
            .put("start", BigInteger(blockStart.toString()))
            .put("fifo_end_us", fifoEndUs)
            .put("tick24", tick24)
            .put("clock_start_us", clockStartUs)
            .put("clock_end_us", clockEndUs)

        companion object {
            fun from(fragment: V4Wire.Fragment) = Anchor(
                fragment.blockStart, fragment.fifoEndUs, fragment.tick24,
                fragment.clockStartUs, fragment.clockEndUs
            )
            fun fromJson(j: JSONObject) = Anchor(
                j.get("start").toString().toULong(), j.getLong("fifo_end_us"),
                j.getLong("tick24"), j.getLong("clock_start_us"),
                j.getLong("clock_end_us")
            )
        }
    }

    init {
        require(session != 0UL)
        require(prefix.matches(Regex("[a-zA-Z0-9_-]{1,100}"))) { "Unsafe capture filename" }
        require(directory.isDirectory || directory.mkdirs()) { "Could not create capture directory" }
        if (resume) {
            require(stateFile.isFile && rawFile.isFile && anchorFile.isFile) { "Missing checkpoint" }
            val stateSource = stateFile.readText(Charsets.UTF_8)
            val state = JSONObject(stateSource)
            // Android org.json may coerce uint64 values above Long.MAX_VALUE
            // through Double and round them. Parse the *original* JSON digits
            // for session identity rather than JSONObject.get("session").
            val persistedSession = sessionId(stateSource)
            require(state.getInt("version") == 4 && persistedSession == session)
            val offset = state.getLong("acked_offset")
            require(offset in 0..MAX_RAW_BYTES && rawFile.length() >= offset)
            raw = RandomAccessFile(rawFile, "rw")
            try {
                raw.setLength(offset)
                raw.seek(0)
                val chunk = ByteArray(64 * 1024)
                var remaining = offset
                while (remaining > 0) {
                    val n = raw.read(chunk, 0, minOf(chunk.size.toLong(), remaining).toInt())
                    require(n > 0) { "Truncated source file" }
                    checksum.update(chunk, 0, n)
                    remaining -= n
                }
                require(checksum.value == state.getLong("crc32")) { "Checkpoint CRC mismatch" }
                received = offset.toULong()
                acknowledged = received
                // Only anchors belonging to the durable byte range survive resume.
                val valid = anchorFile.readLines(Charsets.UTF_8).filter(String::isNotBlank)
                    .map { Anchor.fromJson(JSONObject(it)) }.filter { it.blockStart < received }
                valid.forEach { require(anchors.put(it.blockStart, it) == null) { "Duplicate anchor" } }
                FileOutputStream(anchorFile, false).use { out ->
                    anchors.values.forEach { out.write((it.json().toString() + "\n").toByteArray(Charsets.UTF_8)) }
                    out.fd.sync()
                }
                raw.seek(offset)
            } catch (e: Exception) {
                raw.close()
                throw e
            }
            anchorOut = FileOutputStream(anchorFile, true)
        } else {
            require(!listOf(rawFile, anchorFile, stateFile, resultFile).any(File::exists)) {
                "Capture prefix exists; never overwrite evidence"
            }
            require(rawFile.createNewFile() && anchorFile.createNewFile())
            raw = RandomAccessFile(rawFile, "rw")
            anchorOut = FileOutputStream(anchorFile, true)
            checkpoint()
        }
    }

    /** Append only contiguous sensor bytes. Never zero-fill lost notifications. */
    fun accept(fragment: V4Wire.Fragment): String {
        require(fragment.session == session) { "Wrong session" }
        val size = fragment.raw.size.toULong()
        val end = fragment.offset + size
        require(end >= fragment.offset && end <= MAX_RAW_BYTES.toULong()) {
            "Capture exceeds safe size"
        }
        if (fragment.offset > received) {
            gapAt = received
            return "gap"
        }
        val overlap = (minOf(end, received) - fragment.offset).toInt()
        if (overlap > 0) {
            val previous = ByteArray(overlap)
            raw.seek(fragment.offset.toLong())
            raw.readFully(previous)
            require(previous.contentEquals(fragment.raw.copyOfRange(0, overlap))) {
                "Replayed bytes differ from stored data"
            }
        }
        val anchor = Anchor.from(fragment)
        val existing = anchors[anchor.blockStart]
        require(existing == null || existing == anchor) { "Conflicting timing anchor" }
        if (end <= received) {
            raw.seek(received.toLong())
            return "duplicate"
        }
        raw.seek(received.toLong())
        raw.write(fragment.raw, overlap, fragment.raw.size - overlap)
        checksum.update(fragment.raw, overlap, fragment.raw.size - overlap)
        received = end
        if (existing == null) {
            anchors[anchor.blockStart] = anchor
            anchorOut.write((anchor.json().toString() + "\n").toByteArray(Charsets.UTF_8))
        }
        if (gapAt != null && received > gapAt!!) gapAt = null
        return "append"
    }

    /** Must complete successfully before the BLE A command is ever sent. */
    fun checkpoint(): ULong {
        raw.fd.sync()
        anchorOut.fd.sync()
        val state = JSONObject().put("version", 4)
            .put("session", unsigned(session))
            .put("acked_offset", received.toLong())
            .put("crc32", checksum.value)
        val tmp = File(directory, "$prefix.state.json.tmp")
        FileOutputStream(tmp, false).use { out ->
            out.write((state.toString() + "\n").toByteArray(Charsets.UTF_8))
            out.fd.sync()
        }
        Files.move(tmp.toPath(), stateFile.toPath(),
            StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        syncDirectory(directory)
        acknowledged = received
        return acknowledged
    }

    fun validateFinal(status: V4Wire.Status) {
        require(status.session == session && status.mode == 5) { "Device not stopped/ACKed" }
        require(status.droppedBytes == 0L && status.busErrors == 0L) { "Source lost samples" }
        require(status.produced == acknowledged && status.acknowledged == acknowledged) {
            "Device and durable byte offsets disagree"
        }
        require(status.crc32 == checksum.value) { "Raw data CRC mismatch" }
    }

    /** Result sidecar is terminal: PASS only after validateFinal succeeds. */
    fun writeResult(
        integrity: String, lastStatus: V4Wire.Status?,
        receivedPackets: Int, duplicatePackets: Int, gaps: Int,
        reconnections: Int, error: String?, recoveredFrom: String? = null,
        temperature: JSONObject? = null, temperatureWarning: String? = null, timing: JSONObject? = null,
        expectedRepetitions: Int? = null
    ) {
        require(integrity in listOf("PASS", "FAIL", "PARTIAL"))
        val status = lastStatus?.let {
            JSONObject().put("version", 4).put("mode", it.mode).put("odr_hz", it.odrHz)
                .put("session", unsigned(it.session)).put("oldest", unsigned(it.oldest))
                .put("produced", unsigned(it.produced))
                .put("acknowledged", unsigned(it.acknowledged))
                .put("crc32", it.crc32).put("dropped_bytes", it.droppedBytes)
                .put("bus_errors", it.busErrors).put("notify_errors", it.notifyErrors)
                .put("replay_bytes", it.replayBytes)
                .put("command_errors", it.commandErrors)
                .put("peer_mtu", it.peerMtu).put("retained_records", it.retainedRecords)
        }
        val report = JSONObject().put("integrity", integrity)
            .put("session", unsigned(session)).put("received_packets", receivedPackets)
            .put("duplicate_packets", duplicatePackets).put("gap_events", gaps)
            .put("reconnections", reconnections)
            .put("last_status", status ?: JSONObject.NULL)
            .put("sensor_temperature", temperature ?: JSONObject.NULL)
            .put("temperature_warning", temperatureWarning ?: JSONObject.NULL)
            .put("error", error ?: JSONObject.NULL)
            .put("finished_utc", java.time.Instant.now().toString())
        if (timing != null) report.put("host_capture_timing", timing)
            .put("expected_repetitions_at_capture", expectedRepetitions ?: JSONObject.NULL)
        if (recoveredFrom != null) report.put("recovered_from_prefix", recoveredFrom)
            .put("recovery_scope", "M5 raw source only; original reference evidence retained separately")
        require(!resultFile.exists()) { "Never overwrite terminal result" }
        FileOutputStream(resultFile, false).use { out ->
            out.write((report.toString(2) + "\n").toByteArray(Charsets.UTF_8))
            out.fd.sync()
        }
        syncDirectory(directory)
    }

    override fun close() {
        try { anchorOut.close() } finally { raw.close() }
    }
}