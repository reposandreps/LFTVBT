package org.lftvbt.collector

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.Instant

class GalleryVideoMetadataTest {
    private val prefix = "v4-2026-11-28T13-49-32-988Z-96ad060a"
    @Test fun stableAlbumAndName() {
        assertEquals("DCIM/LFTVBT/", GalleryVideoMetadata.ALBUM)
        assertEquals("LFTVBT-$prefix.mp4", GalleryVideoMetadata.name(prefix))
    }
    @Test(expected = IllegalArgumentException::class)
    fun unsafePrefixRejected() {
        GalleryVideoMetadata.name("../clip")
    }
    @Test fun recordingEventPreferredOverRequestAndFinalize() {
        val report = JSONObject().put("video_start_event_epoch_ms", 1234L)
            .put("video_start_requested_epoch_ms", 1200L).put("video_finalize_epoch_ms", 7000L)
        assertEquals(1234L, GalleryVideoMetadata.dateTaken(prefix, report))
        report.remove("video_start_event_epoch_ms")
        assertEquals(1200L, GalleryVideoMetadata.dateTaken(prefix, report))
    }
    @Test fun historicalCaptureIdIsUtcNotLocalTimeOrFinalizeTime() {
        val report = JSONObject().put("video_finalize_epoch_ms", 7000L)
        assertEquals(Instant.parse("2026-11-28T13:49:32.988Z").toEpochMilli(),
            GalleryVideoMetadata.dateTaken(prefix, report))
        assertEquals(Instant.parse("2026-11-28T13:49:32Z").toEpochMilli(),
            GalleryVideoMetadata.dateTaken("v4-2026-11-28T13-49-32Z-96ad060a", JSONObject()))
    }
    @Test fun byteHashMatchesKnownVector() {
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            GalleryVideoMetadata.sha256("abc".byteInputStream()))
    }
}
