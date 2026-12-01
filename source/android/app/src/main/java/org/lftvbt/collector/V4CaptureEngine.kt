package org.lftvbt.collector

import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/** Android BLE implementation supplies serialized GATT operations and a bounded
 * notification queue; the capture engine owns source files and all ACK decisions.
 */
internal interface V4Connection : AutoCloseable {
    val connected: Boolean
    val overflowed: Boolean
    suspend fun subscribe()
    suspend fun unsubscribe()
    suspend fun status(): V4Wire.Status
    suspend fun temperature(): ByteArray? = null
    suspend fun writeControl(value: ByteArray)
    suspend fun nextPacket(waitMs: Long): ByteArray?
}

internal class V4CaptureEngine(
    private val captureDirectory: File,
    private val notificationIdleNs: Long = 3_000_000_000L,
    private val report: (String) -> Unit = {}
) {
    private val stopRequested = AtomicBoolean(false)
    private var recording = false
    fun stop() { stopRequested.set(true) }

    /**
     * First on-device capture slice: fail closed on disconnection; resuming
     * after a real Android GATT failure requires a separate qualified slice.
     * The original device session is NEVER reset or silently replaced.
     */
    suspend fun record(link: V4Connection, seconds: Int? = null, trialPrefix: String? = null, expectedRepetitions: Int? = null): File {
        require(seconds == null || seconds > 0) { "Timed duration must be positive" }
        check(!recording) { "One recording owner at a time" }
        recording = true
        stopRequested.set(false)
        val prefix = trialPrefix ?: V4CaptureStore.newPrefix()
        require(prefix.matches(Regex("[A-Za-z0-9_-]{1,100}")))
        var writer: V4CaptureStore? = null
        var last: V4Wire.Status? = null
        var startedSession: ULong? = null
        var success = false
        var failureReason: String? = null
        var temperature: org.json.JSONObject? = null
        var temperatureWarning: String? = null
        val timing = org.json.JSONObject().put("clock", "host System.nanoTime")
        var notifications = 0
        var repeats = 0
        var gaps = 0
        try {
            val idle = link.status()
            last = idle
            checkSource(idle, null)
            require(idle.peerMtu >= V4Wire.fragmentHeaderBytes + 4) {
                "MTU too small for v4 raw FIFO; refuse to START"
            }
            require(idle.mode == 0 || idle.mode == 5) {
                "Existing device capture is active: refuse to replace it"
            }
            require(idle.mode != 5 || V4CaptureStore.recoveryCheckpoint(captureDirectory, idle) == null) {
                "Original final-ACKed session still needs local recovery; refuse new START"
            }
            // Subscribe BEFORE START to avoid missing the initial FIFO blocks.
            link.subscribe()
            timing.put("start_command_ns", System.nanoTime())
            link.writeControl(byteArrayOf('S'.code.toByte()))
            val startBy = System.nanoTime() + 7_000_000_000L
            var started: V4Wire.Status? = null
            while (link.connected && System.nanoTime() < startBy) {
                val status = link.status()
                checkSource(status, null)
                if (status.mode == 1 && status.session != idle.session) {
                    started = status
                    break
                }
                delay(200)
            }
            val current = requireNotNull(started) { "Device START not confirmed" }
            timing.put("start_confirmed_ns", System.nanoTime())
            last = current
            val session = current.session
            startedSession = session
            writer = V4CaptureStore(captureDirectory, prefix, session)
            // The new store's initial zero-byte checkpoint was fsynced.
            link.writeControl(V4Wire.ackOrResume('A', session, writer.acknowledged))
            link.writeControl(V4Wire.ackOrResume('R', session, writer.acknowledged))
            // No artificial timeout for open-ended sets. The device has only
            // 1 MiB volatile FIFO history, so live durable ACKs below are essential.
            val startedAt = System.nanoTime()
            val maxElapsedNs = seconds?.toLong()?.times(1_000_000_000L)
            report("Recording raw FIFO")
            var lastPacketAt = System.nanoTime()
            while (link.connected && !stopRequested.get() &&
                (maxElapsedNs == null || System.nanoTime() - startedAt < maxElapsedNs)) {
                if (link.overflowed) error("BLE queue overflow; capture incomplete")
                val packet = link.nextPacket(200)
                if (packet == null) {
                    if (System.nanoTime() - lastPacketAt >= notificationIdleNs) {
                        // A healthy raw stream is continuous, unlike RepOne summaries.
                        // Bound the STATUS probe and close stale GATT even if a disconnect callback was missed.
                        val observed = runCatching { withTimeoutOrNull(2_000) { link.status() } }.getOrNull()
                        if (observed != null) last = observed
                        link.close()
                        if (observed != null) checkSource(observed, session)
                        error("M5 raw notifications stalled; reconnect to recover original session" +
                            (observed?.let { " • mode ${it.mode}, produced ${it.produced}, ACKed ${it.acknowledged}" } ?: " • STATUS unavailable"))
                    }
                    continue
                }
                lastPacketAt = System.nanoTime()
                val outcome = writer.accept(V4Wire.readFragment(packet))
                notifications++
                if (outcome == "duplicate") repeats++
                if (outcome == "gap") gaps++
                // ACK only the contiguous prefix after fsync of both source files
                // AND atomic durable state. Releasing old PSRAM records while
                // mode=1 prevents DATA LOST in long/open-ended recordings.
                if (writer.gapAt == null &&
                    writer.received - writer.acknowledged >= 128UL * 1024UL) {
                    val durable = writer.checkpoint()
                    link.writeControl(V4Wire.ackOrResume('A', session, durable))
                }
                if (notifications % 128 == 0) {
                    report("Recording • " + writer.received + " source bytes; " +
                        gaps + " notification gaps")
                }
            }
            require(link.connected) { "BLE link lost; original session retained" }
            // STOP first: Android 11 may reject CCCD writes under the active
            // FIFO notification flood (GATT 17). Never leave the device
            // acquiring because a notification unsubscribe failed.
            timing.put("stop_command_ns", System.nanoTime())
            link.writeControl(byteArrayOf('X'.code.toByte()))
            report("Stopping and verifying")
            var stopped = false
            for (attempt in 0 until 40) {
                val status = link.status()
                checkSource(status, session)
                last = status
                if (status.mode != 1) {
                    stopped = true
                    break
                }
                delay(100)
            }
            require(stopped) { "STOP not confirmed by device" }
            // Keep CCCD subscribed while STOP/replay/ACK settle. Android 11
            // reported GATT 17 when disabling notifications under load.
            // Drain queued in-flight data; later R fills any remaining tail.
            while (true) {
                val packet = link.nextPacket(0) ?: break
                val outcome = writer.accept(V4Wire.readFragment(packet))
                notifications++
                if (outcome == "duplicate") repeats++
                if (outcome == "gap") gaps++
            }
            if (link.overflowed) error("BLE queue overflow before checkpoint")
            val checkpoint = writer.checkpoint()
            link.writeControl(V4Wire.ackOrResume('A', session, checkpoint))
            var status = link.status()
            checkSource(status, session)
            last = status
            val expected = status.produced
            require(expected >= writer.acknowledged) { "Produced offset moved backwards" }
            for (attempt in 0 until 5) {
                if (writer.acknowledged == expected) {
                    if (status.mode != 5) {
                        link.writeControl(V4Wire.ackOrResume('A', session, writer.acknowledged))
                    }
                    for (settle in 0 until 12) {
                        status = link.status()
                        checkSource(status, session)
                        last = status
                        if (status.mode == 5) break
                        delay(150)
                    }
                    if (status.mode == 5) {
                        if (link.overflowed) error("BLE queue overflow before terminal PASS")
                        writer.validateFinal(status)
                        success = true
                        break
                    }
                }
                if (writer.acknowledged >= expected) {
                    error("Final ACK/STATUS did not settle")
                }
                link.writeControl(V4Wire.ackOrResume('R', session, writer.acknowledged))
                val replayBy = System.nanoTime() + 25_000_000_000L
                while (link.connected && writer.received < expected && System.nanoTime() < replayBy) {
                    if (link.overflowed) error("BLE replay overflow")
                    val packet = link.nextPacket(1500) ?: break
                    val outcome = writer.accept(V4Wire.readFragment(packet))
                    notifications++
                    if (outcome == "duplicate") repeats++
                    if (outcome == "gap") gaps++
                }
                require(link.connected) { "BLE disconnected during stopped-tail replay" }
                while (true) {
                    val packet = link.nextPacket(0) ?: break
                    val outcome = writer.accept(V4Wire.readFragment(packet))
                    notifications++
                    if (outcome == "duplicate") repeats++
                    if (outcome == "gap") gaps++
                }
                if (link.overflowed) error("BLE replay overflow before ACK")
                link.writeControl(V4Wire.ackOrResume('A', session, writer.checkpoint()))
                status = link.status()
                checkSource(status, session)
                last = status
                require(status.produced == expected) { "Sensor produced data after STOP" }
            }
            require(success) { "STOP tail not completely replayed and ACKed" }
            timing.put("terminal_ack_confirmed_ns", System.nanoTime())
            // Optional telemetry only after durable terminal ACK; never affects source PASS.
            try {
                val bytes = withTimeoutOrNull(2_000) { link.temperature() }
                if (bytes != null) {
                    temperature = DeviceTelemetry.temperature(bytes, session)
                    if (temperature!!.isNull("start_c") && temperature!!.isNull("end_c"))
                        temperatureWarning = "No valid temperature sample reported"
                } else temperatureWarning = "Temperature unavailable or read timed out"
            } catch (ex: Exception) {
                temperatureWarning = ex.message ?: "Temperature read failed"
            }
            report("PASS — source CRC and ACK verified")
            return File(captureDirectory, "$prefix.result.json")
        } catch (ex: Exception) {
            failureReason = ex.javaClass.simpleName + ": " + ex.message
            // If a GATT error, CRC exception, or unsubscribe failure occurs
            // after START, request STOP while the original BLE link survives.
            // X is idempotent; unlike START it is safe to retry. Never ACK.
            if (startedSession != null && link.connected) {
                for (attempt in 0 until 3) {
                    val sent = try {
                        link.writeControl(byteArrayOf('X'.code.toByte()))
                        true
                    } catch (_: Exception) { false }
                    if (sent) break
                    delay(200)
                }
                val state = try { link.status() } catch (_: Exception) { null }
                if (state != null && state.session == startedSession) last = state
                if (state?.mode == 1) {
                    report("WARNING — BLE failure left M5 recording; keep original session")
                }
            }
            report("FAIL — " + ex.message)
            throw ex
        } finally {
            val store = writer
            if (store != null) {
                if (!success) {
                    try { store.checkpoint() } catch (_: Exception) { }
                }
                try { store.close() } catch (_: Exception) { }
                try {
                    store.writeResult(
                        if (success) "PASS" else "FAIL", last,
                        notifications, repeats, gaps, 0, failureReason,
                        temperature = temperature, temperatureWarning = temperatureWarning, timing = timing,
                        expectedRepetitions = expectedRepetitions
                    )
                } catch (ex: Exception) {
                    report("Result save failed: " + ex.message)
                    if (success) throw IllegalStateException(
                        "Capture verified but terminal result could not be saved", ex
                    )
                }
            }
            recording = false
        }
    }

    /**
     * Explicit stop-and-recover, never a new START or a continuation of a set.
     * Replay starts at a verified local checkpoint, or zero for wholly retained
     * stopped data. A new prefix preserves the original failed attempt.
     */
    suspend fun recoverStopped(link: V4Connection): File {
        check(!recording) { "One recording owner at a time" }
        recording = true
        val prefix = V4CaptureStore.newPrefix() + "-recovery"
        var writer: V4CaptureStore? = null
        var recoveredFrom: String? = null
        var last: V4Wire.Status? = null
        var success = false
        var failureReason: String? = null
        var notifications = 0
        var repeats = 0
        var gaps = 0
        try {
            var initial = link.status()
            last = initial
            checkSource(initial, null)
            require(initial.peerMtu >= V4Wire.fragmentHeaderBytes + 4) {
                "MTU too small to recover original raw data"
            }
            require(initial.mode in setOf(1, 2, 5) && initial.session != 0UL) {
                "No retained v4 session to recover"
            }
            val sid = initial.session
            val checkpoint = V4CaptureStore.recoveryCheckpoint(captureDirectory, initial)
            require(checkpoint != null || (initial.mode == 2 && initial.oldest == 0UL &&
                initial.acknowledged == 0UL && initial.produced > 0UL)) {
                "Original source is incomplete or partly ACKed: no matching durable checkpoint"
            }
            recoveredFrom = checkpoint?.prefix
            val store = if (checkpoint == null) V4CaptureStore(captureDirectory, prefix, sid)
                else V4CaptureStore.copyCheckpoint(captureDirectory, checkpoint, prefix, sid)
            writer = store
            // Copying a long prefix can take time. Re-observe the same source
            // immediately before issuing the session-less STOP command.
            initial = link.status()
            checkSource(initial, sid)
            last = initial
            require(store.acknowledged in maxOf(initial.oldest, initial.acknowledged)..initial.produced) {
                "Device retention no longer covers the durable prefix"
            }
            if (initial.mode == 1) {
                require(checkpoint != null) { "No matching checkpoint for active session" }
                // Only stop an active session that matches a verified local
                // checkpoint. X is idempotent; S would destroy its history.
                report("Stopping original interrupted session; no new START")
                link.writeControl(byteArrayOf('X'.code.toByte()))
                for (attempt in 0 until 40) {
                    initial = link.status()
                    checkSource(initial, sid)
                    last = initial
                    if (initial.mode != 1) break
                    delay(100)
                }
            }
            require(initial.mode == 2 || initial.mode == 5) { "Original STOP not confirmed" }
            val expected = initial.produced
            require(expected > 0UL && store.acknowledged in
                maxOf(initial.oldest, initial.acknowledged)..expected) {
                "Device retention no longer covers the durable prefix"
            }
            report("Recovering original stopped session; no new START")
            if (initial.mode == 5) {
                // Final ACK may have succeeded immediately before a disconnect.
                store.validateFinal(initial)
                success = true
            }
            for (attempt in 0 until 5) {
                if (success) break
                check(link.connected) { "BLE disconnected during stopped-session recovery" }
                check(!link.overflowed) { "BLE queue overflow before recovery" }
                if (store.received < expected) {
                    link.subscribe()
                    link.writeControl(V4Wire.ackOrResume('R', sid, store.acknowledged))
                    val deadline = System.nanoTime() + 25_000_000_000L
                    while (link.connected && store.received < expected && System.nanoTime() < deadline) {
                        if (link.overflowed) error("BLE queue overflow during recovery")
                        val packet = link.nextPacket(500) ?: break
                        val outcome = store.accept(V4Wire.readFragment(packet))
                        notifications++
                        if (outcome == "duplicate") repeats++
                        if (outcome == "gap") gaps++
                        if (notifications % 128 == 0)
                            report("Recovering • " + store.received + "/" + expected + " bytes")
                    }
                    require(link.connected) { "BLE disconnected; preserved session not verified" }
                    link.unsubscribe()
                    while (true) {
                        val packet = link.nextPacket(0) ?: break
                        val outcome = store.accept(V4Wire.readFragment(packet))
                        notifications++
                        if (outcome == "duplicate") repeats++
                        if (outcome == "gap") gaps++
                    }
                }
                check(!link.overflowed) { "BLE overflow before durable checkpoint" }
                val durable = store.checkpoint()
                var current = link.status()
                checkSource(current, sid)
                last = current
                require(current.produced == expected && current.mode in setOf(2, 5) &&
                    maxOf(current.oldest, current.acknowledged) <= durable) {
                    "Original source changed or exceeded durable local data"
                }
                if (durable == expected) {
                    // Never evict retained PSRAM on a locally corrupted stream.
                    require(current.crc32 == store.crc32) {
                        "Pre-ACK session/source CRC check failed; leave PSRAM intact"
                    }
                    if (current.mode != 5) link.writeControl(V4Wire.ackOrResume('A', sid, durable))
                    for (settle in 0 until 15) {
                        current = link.status()
                        checkSource(current, sid)
                        last = current
                        if (current.mode == 5 && current.acknowledged == expected) break
                        delay(150)
                    }
                    store.validateFinal(current)
                    success = true
                    break
                }
                require(current.mode == 2) { "Device ACKed data not locally complete" }
                report("Recovery replay " + (attempt + 1) + " • " + durable + "/" + expected)
            }
            require(success) { "Original stopped-session FIFO replay incomplete" }
            report("PASS — recovered original session, CRC and ACK verified")
            return File(captureDirectory, "$prefix.result.json")
        } catch (ex: Exception) {
            failureReason = ex.javaClass.simpleName + ": " + ex.message
            report("FAIL — " + ex.message)
            throw ex
        } finally {
            writer?.let { store ->
                if (!success) {
                    try { store.checkpoint() } catch (_: Exception) { }
                }
                try { store.close() } catch (_: Exception) { }
                try {
                    store.writeResult(
                        if (success) "PASS" else "FAIL", last,
                        notifications, repeats, gaps, if (recoveredFrom == null) 0 else 1,
                        failureReason, recoveredFrom
                    )
                } catch (ex: Exception) {
                    report("Recovery result save failed: " + ex.message)
                    if (success) throw IllegalStateException(
                        "Recovered data but terminal result was not saved", ex
                    )
                }
            }
            recording = false
        }
    }

    private fun checkSource(status: V4Wire.Status, session: ULong?) {
        require(session == null || status.session == session) { "Device session changed" }
        require(status.mode != 3 && status.mode != 4 && status.droppedBytes == 0L && status.busErrors == 0L) {
            "Source error: mode ${status.mode}, dropped ${status.droppedBytes}, bus ${status.busErrors}, notify ${status.notifyErrors}, command ${status.commandErrors}, produced ${status.produced}, ACKed ${status.acknowledged}"
        }
    }
}