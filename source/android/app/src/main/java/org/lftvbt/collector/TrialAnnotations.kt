package org.lftvbt.collector

import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.time.Instant

/**
 * Annotation sidecar matching the desktop trial_metadata_v4.py schema.
 * It never changes .fifo.bin, .anchors.jsonl, .state.json or .result.json.
 */
internal object TrialAnnotations {
    fun read(directory: File, prefix: String): SessionDraft? = runCatching {
        require(prefix.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        val record = JSONObject(File(directory, "$prefix.trial.json").readText())
        require(record.getInt("schema_version") == 1 && record.getString("capture_prefix") == prefix)
        val d = record.getJSONObject("details")
        fun field(key: String) = if (d.isNull(key)) "" else d.optString(key)
        SessionDraft(exercise = field("exercise"), loadKg = field("load_kg"),
            repetitions = field("repetitions"), mountPosition = field("mount_position"),
            orientation = field("device_orientation"), calibrationProfile = field("calibration_profile"),
            notes = field("notes"), useRepOne = field("reference_device") == "RepOne",
            setNumber = field("set_number"), rpe = field("rpe"))
    }.getOrNull()

    fun suggestNumber(directory: File, exercise: String): Int {
        if (exercise.isBlank()) return 1
        var max = 0
        var legacy = 0
        directory.listFiles { file -> file.isFile && file.name.endsWith(".trial.json") }?.forEach { file ->
            val prefix = file.name.removeSuffix(".trial.json")
            val draft = read(directory, prefix) ?: return@forEach
            if (!draft.exercise.equals(exercise, ignoreCase = true)) return@forEach
            val number = draft.setNumber.toIntOrNull()
            if (number != null) max = maxOf(max, number)
            else if (runCatching { JSONObject(File(directory, "$prefix.result.json").readText())
                .optString("integrity") == "PASS" }.getOrDefault(false)) legacy++
        }
        return (maxOf(max, legacy) + 1).coerceAtMost(9999)
    }

    fun write(directory: File, prefix: String, draft: SessionDraft, kind: String = "trial"): File {
        require(draft.validationError() == null) { "Invalid trial details" }
        require(prefix.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        require(directory.isDirectory)
        val destination = File(directory, "$prefix.trial.json")
        val existing = if (destination.isFile) JSONObject(destination.readText(Charsets.UTF_8)) else null
        require(existing == null || (
            existing.getInt("schema_version") == 1 &&
            existing.getString("capture_prefix") == prefix
        )) { "Existing trial annotation is for a different capture" }

        val now = Instant.now().toString()
        val details = JSONObject()
            .put("exercise", draft.exercise.trim())
            .put("load_kg", if (draft.loadKg.isBlank()) JSONObject.NULL
                else draft.loadKg.trim().replace(',', '.').toDouble())
            .put("repetitions", if (draft.repetitions.isBlank()) JSONObject.NULL
                else draft.repetitions.trim().toInt())
            .put("mount_position", draft.mountPosition.trim())
            .put("device_orientation", draft.orientation.trim())
            .put("reference_device", if (draft.useRepOne) "RepOne" else "None")
            .put("calibration_profile", draft.calibrationProfile.trim())
            .put("notes", draft.notes.replace("\r\n", "\n").trim())
        if (draft.setNumber.isNotBlank()) details.put("set_number", draft.setNumber.trim().toInt())
        if (draft.rpe.isNotBlank()) details.put("rpe", draft.rpe.trim().replace(',', '.').toDouble())
        val record = JSONObject()
            .put("schema_version", 1)
            .put("capture_prefix", prefix)
            .put("capture_kind", existing?.getString("capture_kind") ?: kind)
            .put("created_utc", existing?.getString("created_utc") ?: now)
            .put("updated_utc", now)
            .put("details", details)

        val temp = File(directory, ".$prefix.trial.json.tmp")
        FileOutputStream(temp, false).use { stream ->
            stream.write((record.toString(2) + "\n").toByteArray(Charsets.UTF_8))
            stream.fd.sync()
        }
        Files.move(temp.toPath(), destination.toPath(),
            StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        FileChannel.open(directory.toPath(), StandardOpenOption.READ).use { it.force(true) }
        return destination
    }
}