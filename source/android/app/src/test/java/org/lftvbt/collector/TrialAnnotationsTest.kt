package org.lftvbt.collector

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class TrialAnnotationsTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun matchesDesktopSidecarFieldsWithoutTouchingSourceFiles() {
        val dir = folder.newFolder()
        val raw = java.io.File(dir, "t1.fifo.bin").apply { writeBytes(byteArrayOf(1, 2, 3)) }
        val draft = SessionDraft(
            exercise = "Deadlift", loadKg = "150,5", repetitions = "3",
            mountPosition = "Shaft", orientation = "Screen up",
            calibrationProfile = "Standard", notes = "Session A", useRepOne = true
        )
        val result = TrialAnnotations.write(dir, "t1", draft)
        val contents = JSONObject(result.readText())
        assertEquals(1, contents.getInt("schema_version"))
        assertEquals("t1", contents.getString("capture_prefix"))
        assertEquals("trial", contents.getString("capture_kind"))
        val d = contents.getJSONObject("details")
        assertEquals("Deadlift", d.getString("exercise"))
        assertEquals(150.5, d.getDouble("load_kg"), 0.0)
        assertEquals(3, d.getInt("repetitions"))
        assertEquals("RepOne", d.getString("reference_device"))
        assertEquals("Standard", d.getString("calibration_profile"))
        assertEquals(listOf(
            "exercise", "load_kg", "repetitions", "mount_position",
            "device_orientation", "reference_device", "calibration_profile", "notes"
        ).toSet(), d.keys().asSequence().toSet())
        assertArrayEquals(byteArrayOf(1, 2, 3), raw.readBytes())
        TrialAnnotations.write(dir, "t1", draft.copy(notes = "Session B"))
        assertEquals(contents.getString("created_utc"),
            JSONObject(result.readText()).getString("created_utc"))
        assertEquals("Session B", JSONObject(result.readText())
            .getJSONObject("details").getString("notes"))
    }

    @Test fun optionalGymMetadataRoundTripsWithoutChangingRaw() {
        val dir = folder.newFolder()
        val raw = java.io.File(dir, "t1.fifo.bin").apply { writeBytes(byteArrayOf(5, 6)) }
        val draft = SessionDraft(exercise = "Squat", loadKg = "140", repetitions = "5", setNumber = "4", rpe = "8.5")
        TrialAnnotations.write(dir, "t1", draft)
        val read = TrialAnnotations.read(dir, "t1")!!
        assertEquals("4", read.setNumber)
        assertEquals("8.5", read.rpe)
        assertEquals(5, TrialAnnotations.suggestNumber(dir, "Squat"))
        TrialAnnotations.write(dir, "t1", read.copy(rpe = "9"))
        assertEquals(9.0, TrialAnnotations.read(dir, "t1")!!.rpe.toDouble(), 0.0)
        assertArrayEquals(byteArrayOf(5, 6), raw.readBytes())
        assertNotNull(SessionDraft(setNumber = "0").validationError())
        assertNotNull(SessionDraft(rpe = "11").validationError())
    }

    @Test fun rejectsInvalidMetadataAndTraversal() {
        val dir = folder.newFolder()
        assertThrows(IllegalArgumentException::class.java) {
            TrialAnnotations.write(dir, "../outside", SessionDraft())
        }
        assertThrows(IllegalArgumentException::class.java) {
            TrialAnnotations.write(dir, "t2", SessionDraft(loadKg = "-10"))
        }
        assertThrows(IllegalArgumentException::class.java) {
            TrialAnnotations.write(dir, "t2", SessionDraft(repetitions = "3.5"))
        }
    }
}