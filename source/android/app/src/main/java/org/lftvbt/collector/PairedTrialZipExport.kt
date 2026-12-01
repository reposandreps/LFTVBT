package org.lftvbt.collector

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.OutputStream
import java.nio.ByteBuffer
import java.util.UUID
import java.security.MessageDigest
import java.time.Instant
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * A portable, append-only evidence snapshot. Never modifies the collector's
 * private source files or claims exact synchronization between BLE devices.
 *
 * Follows the canonical desktop capture-bundle manifest: M5-only is v1,
 * paired data is the versioned v2 extension. All originals are byte-identical.
 */
internal object PairedTrialZipExport {
    private val safePrefix = Regex("[A-Za-z0-9_-]{1,100}")
    const val FORMAT = "lftvbt-capture-bundle"
    const val SCHEMA_VERSION = 2
    private const val MAX_FILE = 64L * 1024 * 1024 // non-FIFO sidecars
    private const val MAX_TOTAL = 1024L * 1024 * 1024
    private const val MAX_RAW = MAX_TOTAL
    private val roles = linkedMapOf(
        ".fifo.bin" to "raw_fifo",
        ".anchors.jsonl" to "anchors",
        ".result.json" to "receiver_result",
        ".state.json" to "checkpoint",
        ".trial.json" to "annotations",
        ".calibration.json" to "calibration",
        ".repone.jsonl" to "repone_raw",
        ".repone.report.json" to "repone_report",
        ".reference-link.json" to "reference_link"
    )
    private fun fileSha256(file: File, expectedSize: Long): String {
        val sha = MessageDigest.getInstance("SHA-256")
        var read = 0L
        file.inputStream().buffered().use { stream ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val n = stream.read(buffer)
                if (n < 0) break
                if (n > 0) {
                    read += n
                    require(read <= expectedSize) { "Raw source grew during hashing" }
                    sha.update(buffer, 0, n)
                }
            }
        }
        require(read == expectedSize) { "Raw source changed during hashing" }
        return sha.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }
    /** Matches desktop uuid5(NAMESPACE_URL, "lftvbt:v4:session:sha256"). */
    private fun sourceTrialId(session: String, sha256: String): String {
        val namespace = UUID.fromString("6ba7b811-9dad-11d1-80b4-00c04fd430c8")
        val label = ("lftvbt:v4:" + session + ":" + sha256).toByteArray(Charsets.UTF_8)
        val bytes = ByteBuffer.allocate(16 + label.size)
            .putLong(namespace.mostSignificantBits).putLong(namespace.leastSignificantBits)
            .put(label).array()
        val hash = MessageDigest.getInstance("SHA-1").digest(bytes)
        hash[6] = ((hash[6].toInt() and 0x0f) or 0x50).toByte()
        hash[8] = ((hash[8].toInt() and 0x3f) or 0x80).toByte()
        val words = ByteBuffer.wrap(hash)
        return UUID(words.long, words.long).toString()
    }
    private fun frameContract(): JSONObject {
        val fields = JSONArray()
        listOf("header","gyro_x","gyro_y","gyro_z","accel_x","accel_y","accel_z")
            .forEach { fields.put(it) }
        return JSONObject().put("protocol_version", 4).put("imu", "BMI270")
            .put("fifo_frame_struct", "<B6h").put("data_header_hex", "8c")
            .put("field_order", fields).put("raw_units", "sensor_counts")
            .put("timing", "separate_original_anchors_jsonl")
    }

    fun export(directory: File, prefix: String, destination: OutputStream): JSONObject =
        export(directory, listOf(prefix), destination)

    fun export(directory: File, prefixes: List<String>, destination: OutputStream): JSONObject {
        require(prefixes.size in 1..1000 && prefixes.distinct().size == prefixes.size) {
            "Select 1–1000 distinct trials"
        }
        val trials = JSONArray()
        val identities = mutableSetOf<String>()
        var totalBytes = 0L
        var members = 1
        var paired = false
        ZipOutputStream(destination).use { zip ->
            for (prefix in prefixes) {
                val trial = appendTrial(directory, prefix, zip, identities, MAX_TOTAL - totalBytes)
                val artifacts = trial.getJSONArray("artifacts")
                members += artifacts.length()
                require(members <= 6001) { "Too many archive members; split the selection" }
                for (i in 0 until artifacts.length()) {
                    totalBytes += artifacts.getJSONObject(i).getLong("bytes")
                    require(totalBytes <= MAX_TOTAL) {
                        "Bundle exceeds 1 GiB uncompressed; split the selection"
                    }
                }
                paired = paired || trial.has("reference")
                trials.put(trial)
            }
            val metadata = JSONObject()
                .put("format", FORMAT)
                .put("schema_version", if (paired) SCHEMA_VERSION else 1)
                .put("export_id", UUID.randomUUID().toString())
                .put("created_utc", Instant.now().toString())
                .put("producer", "LFTVBT")
                .put("frame", frameContract())
                .put("trials", trials)
            val manifest = (metadata.toString() + "\n").toByteArray(Charsets.UTF_8)
            require(manifest.size <= 4 * 1024 * 1024) { "Manifest exceeds 4 MiB" }
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest)
            zip.closeEntry()
            zip.finish()
            return metadata
        }
    }

    private fun appendTrial(directory: File, prefix: String, zip: ZipOutputStream,
                            identities: MutableSet<String>, remainingBytes: Long): JSONObject {
        require(safePrefix.matches(prefix)) { "Unsafe trial prefix" }
        require(directory.isDirectory) { "Missing capture directory" }

        val mandatory = listOf(".fifo.bin", ".anchors.jsonl", ".result.json")
        val optional = listOf(".state.json", ".trial.json", ".calibration.json")
        val reference = listOf(".repone.jsonl", ".repone.report.json", ".reference-link.json")
        val names = mandatory.map { prefix + it }.toMutableList()
        mandatory.forEach { suffix ->
            require(File(directory, prefix + suffix).isFile) { "Missing M5 file: " + suffix }
        }
        optional.forEach { suffix ->
            if (File(directory, prefix + suffix).isFile) names.add(prefix + suffix)
        }

        val foundReference = reference.filter { File(directory, prefix + it).exists() }
        require(foundReference.isEmpty() || foundReference.size == reference.size) {
            "Reference sidecars are incomplete; refusing a partial paired export"
        }
        if (foundReference.isNotEmpty()) names.addAll(reference.map { prefix + it })

        // Check the complete trial budget before parsing metadata or hashing
        // potentially large raw data. Raw and sidecars have different limits.
        val checkedFolder = directory.canonicalFile
        val sourceSizes = names.associateWith { name ->
            val file = File(directory, name)
            require(file.isFile && file.canonicalFile.parentFile == checkedFolder) {
                "Unsafe or missing source file: $name"
            }
            val size = file.length()
            val limit = if (name.endsWith(".fifo.bin")) MAX_RAW else MAX_FILE
            require(size <= limit) { "Source exceeds shared ZIP member limit: $name" }
            size
        }
        require(sourceSizes.values.sum() <= remainingBytes) {
            "Bundle exceeds 1 GiB uncompressed; split the selection"
        }
        val selectedReference = File(directory, prefix + ".trial.json").takeIf { it.isFile }
            ?.let { JSONObject(it.readText()).optJSONObject("details") }
            ?.optString("reference_device") == "RepOne"
        require(!selectedReference || foundReference.size == reference.size) {
            "Trial selected RepOne but source files are missing"
        }

        val resultText = File(directory, prefix + ".result.json").readText()
        val m5 = JSONObject(resultText)
        val m5Status = m5.optJSONObject("last_status")
        val m5Integrity = m5.getString("integrity")
        require(m5Integrity == "PASS" && m5Status != null &&
            m5Status.getInt("mode") == 5 && m5Status.getInt("version") == 4 &&
            m5Status.getLong("dropped_bytes") == 0L &&
            m5Status.getLong("bus_errors") == 0L) {
            "Only terminal source-verified M5 PASS captures can be exported normally"
        }
        // Android JSONObject can round uint64 source sessions; original JSON
        // digits preserve cross-platform stable trial identity.
        val session = ExactSourceSession.fromResult(resultText).toString()
        val rawName = prefix + ".fifo.bin"
        val rawHash = fileSha256(File(directory, rawName), sourceSizes.getValue(rawName))
        val trialId = sourceTrialId(session, rawHash)
        require(identities.add(trialId)) { "Duplicate source trial identity: " + prefix }
        val root = "trials/" + trialId + "/"
        val paired = foundReference.isNotEmpty()
        val repone = if (foundReference.isNotEmpty())
            JSONObject(File(directory, prefix + ".repone.report.json").readText()) else null
        val link = if (repone != null)
            JSONObject(File(directory, prefix + ".reference-link.json").readText()) else null
        if (link != null) {
            require(link.getString("trial_prefix") == prefix &&
                link.getString("reference_type") == "repone" &&
                link.getString("raw_file") == prefix + ".repone.jsonl" &&
                link.getString("report_file") == prefix + ".repone.report.json") {
                "Reference association does not match selected source"
            }
        }
        val count = repone?.optInt("summary_count") ?: 0
        val expected = repone?.optInt("expected_repetitions", -1) ?: -1
        val mismatch = expected > 0 && count != expected
        val inventory = JSONArray()
        for (name in names) {
                val file = File(directory, name)
                require(file.isFile && file.canonicalFile.parentFile == checkedFolder) {
                    "Unsafe or missing source file: " + name
                }
                val before = file.length()
                val modified = file.lastModified()
                require(before == sourceSizes.getValue(name)) { "Source size changed before export" }
                val suffix = name.removePrefix(prefix)
                val role = roles[suffix] ?: error("Unknown artifact extension")
                val member = root + role + suffix
                val digest = MessageDigest.getInstance("SHA-256")
                val crc = CRC32()
                var written = 0L
                zip.putNextEntry(ZipEntry(member))
                file.inputStream().buffered().use { source ->
                    val chunk = ByteArray(64 * 1024)
                    while (true) {
                        val n = source.read(chunk)
                        if (n < 0) break
                        if (n == 0) continue
                        written += n
                        require(written <= before) { "Source grew during export: $name" }
                        digest.update(chunk, 0, n)
                        if (name == rawName) crc.update(chunk, 0, n)
                        zip.write(chunk, 0, n)
                    }
                }
                zip.closeEntry()
                require(written == before && file.length() == before &&
                    file.lastModified() == modified) {
                    "Source changed during export: " + name
                }
                val sha256 = digest.digest().joinToString("") {
                    "%02x".format(it.toInt() and 0xff)
                }
                if (name == rawName && m5Integrity == "PASS") {
                    require(sha256 == rawHash) { "Raw source changed after trial identity was computed" }
                    require(m5Status != null &&
                        m5Status.getLong("crc32") == crc.value &&
                        m5Status.getLong("produced") == written &&
                        m5Status.getLong("acknowledged") == written) {
                        "M5 source differs from terminal PASS status; export refused"
                    }
                }
                inventory.put(JSONObject()
                    .put("role", role).put("path", member)
                    .put("bytes", written)
                    .put("sha256", sha256))
            }
            val annotation = File(directory, prefix + ".trial.json")
            val kind = if (annotation.isFile)
                JSONObject(annotation.readText()).optString("capture_kind", "unknown")
                else "unknown"
            val trial = JSONObject()
                .put("trial_id", trialId)
                .put("capture_kind", kind)
                .put("integrity", "PASS")
                .put("receiver_integrity", "PASS")
                .put("artifacts", inventory)
            if (paired) {
                trial.put("reference", JSONObject()
                    .put("type", "repone")
                    .put("integrity_original", repone?.optString("integrity"))
                    .put("summary_count", count)
                    .put("expected_repetitions",
                        if (expected > 0) expected else JSONObject.NULL)
                    .put("expected_count_mismatch", mismatch)
                    .put("timing", "host arrivals only; not precisely synchronized"))
            }
            return trial
    }
}