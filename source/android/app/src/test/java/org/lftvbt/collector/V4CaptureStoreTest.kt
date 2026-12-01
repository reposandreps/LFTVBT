package org.lftvbt.collector

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class V4CaptureStoreTest {
    @get:Rule val folder = TemporaryFolder()
    private val sid = 0x88aabbccddee0123UL

    private fun fragment(offset: ULong, bytes: String, start: ULong = 0UL,
                         tick: Long = 0xfffffeL): V4Wire.Fragment =
        V4Wire.Fragment(
            session = sid, offset = offset, blockStart = start,
            fifoEndUs = 1000, tick24 = tick,
            clockStartUs = 1010, clockEndUs = 1020,
            raw = bytes.toByteArray(Charsets.US_ASCII)
        )

    @Test fun sourceReplayAndCrashResumeRemainByteExact() {
        val dir = folder.newFolder()
        V4CaptureStore(dir, "trial", sid).use { store ->
            assertEquals("append", store.accept(fragment(0UL, "ab")))
            assertEquals(2UL, store.checkpoint())
            assertEquals("gap", store.accept(fragment(5UL, "fgh", 5UL, 2)))
            assertEquals(2UL, store.gapAt)
            assertEquals("append", store.accept(fragment(2UL, "cde")))
            assertNull(store.gapAt)
            assertEquals("duplicate", store.accept(fragment(0UL, "ab")))
            assertEquals("append", store.accept(fragment(5UL, "fgh", 5UL, 2)))
            assertEquals(8UL, store.checkpoint())
            assertEquals(2934909520L, store.crc32)
            assertArrayEquals("abcdefgh".toByteArray(), java.io.File(dir, "trial.fifo.bin").readBytes())
            assertThrows(IllegalArgumentException::class.java) {
                store.accept(fragment(0UL, "XX"))
            }
            assertThrows(IllegalArgumentException::class.java) {
                store.accept(fragment(0UL, "ab", tick = 123))
            }
            assertThrows(IllegalArgumentException::class.java) {
                store.accept(fragment(8UL, "z").copy(session = sid + 1UL))
            }
        }
        V4CaptureStore(dir, "trial", sid, resume = true).use { resumed ->
            assertEquals(8UL, resumed.acknowledged)
            assertEquals(2934909520L, resumed.crc32)
            assertEquals("append", resumed.accept(fragment(8UL, "ijkl", 8UL)))
            assertEquals(12UL, resumed.checkpoint())
            val good = V4Wire.Status(
                mode = 5, odrHz = 809, session = sid,
                oldest = 0UL, produced = 12UL, acknowledged = 12UL,
                crc32 = resumed.crc32, droppedBytes = 0, busErrors = 0,
                notifyErrors = 0, replayBytes = 0, commandErrors = 0,
                peerMtu = 185, retainedRecords = 0
            )
            resumed.validateFinal(good)
            listOf(
                good.copy(mode = 2),
                good.copy(produced = 13UL),
                good.copy(acknowledged = 11UL),
                good.copy(crc32 = 7),
                good.copy(busErrors = 1)
            ).forEach { bad ->
                assertThrows(IllegalArgumentException::class.java) { resumed.validateFinal(bad) }
            }
            resumed.writeResult("PASS", good, 3, 1, 1, 0, null)
            val report = JSONObject(java.io.File(dir, "trial.result.json").readText())
            assertEquals("PASS", report.getString("integrity"))
            assertEquals(sid.toString(), report.get("session").toString())
            assertEquals(12UL, resumed.acknowledged)
        }
        assertArrayEquals("abcdefghijkl".toByteArray(),
            java.io.File(dir, "trial.fifo.bin").readBytes())
        assertThrows(IllegalArgumentException::class.java) {
            V4CaptureStore(dir, "trial", sid)
        }
    }

    @Test fun checkpointTruncatesOnlyUncommittedTailOnResume() {
        val dir = folder.newFolder()
        V4CaptureStore(dir, "recovery", sid).use {
            it.accept(fragment(0UL, "committed"))
            it.checkpoint()
            it.accept(fragment(9UL, "uncommitted", 9UL))
            // Process died before another fsync/ACK.
        }
        V4CaptureStore(dir, "recovery", sid, resume = true).use { restored ->
            assertEquals(9UL, restored.acknowledged)
            assertEquals(9UL, restored.received)
            assertArrayEquals("committed".toByteArray(),
                java.io.File(dir, "recovery.fifo.bin").readBytes())
        }
    }

    @Test fun invalidCapturePathsAreRejected() {
        val dir = folder.newFolder()
        assertThrows(IllegalArgumentException::class.java) {
            V4CaptureStore(dir, "../escape", sid)
        }
        assertThrows(IllegalArgumentException::class.java) {
            V4CaptureStore(dir, "trial", 0UL)
        }
    }
}
