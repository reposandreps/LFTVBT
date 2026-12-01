package org.lftvbt.collector

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID

/**
 * Decoder-only adapters. They never send BLE writes, acknowledge raw bytes, or
 * manufacture sample timestamps. Capture, durability, and device IO belong to
 * later separate transport adapters.
 */
object V4Wire {
    val service: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0001")
    val data: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0002")
    val control: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0003")
    val status: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0004")
    val calibrationCapabilities: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0005")
    val temperature: UUID = UUID.fromString("137a4b00-42a6-44d6-987e-b310174d0006")

    const val fragmentHeaderBytes = 42
    const val statusBytes = 64

    data class Status(
        val mode: Int,
        val odrHz: Int,
        val session: ULong,
        val oldest: ULong,
        val produced: ULong,
        val acknowledged: ULong,
        val crc32: Long,
        val droppedBytes: Long,
        val busErrors: Long,
        val notifyErrors: Long,
        val replayBytes: Long,
        val commandErrors: Long,
        val peerMtu: Int,
        val retainedRecords: Int
    )

    data class Fragment(
        val session: ULong,
        val offset: ULong,
        val blockStart: ULong,
        val fifoEndUs: Long,
        val tick24: Long,
        val clockStartUs: Long,
        val clockEndUs: Long,
        val raw: ByteArray
    )

    private fun ByteBuffer.u16(): Int = short.toInt() and 0xffff
    private fun ByteBuffer.u32(): Long = int.toLong() and 0xffffffffL
    private fun ByteBuffer.u64(): ULong = long.toULong()
    private fun buffer(payload: ByteArray) = ByteBuffer.wrap(payload).order(ByteOrder.LITTLE_ENDIAN)

    fun readStatus(payload: ByteArray): Status {
        require(payload.size == statusBytes) { "v4 STATUS must be 64 bytes" }
        val b = buffer(payload)
        require(b.get().toInt() and 0xff == 4) { "expected v4" }
        val mode = b.get().toInt() and 0xff
        val odr = b.u16()
        val session = b.u64()
        val oldest = b.u64()
        val produced = b.u64()
        val ack = b.u64()
        val value = Status(mode, odr, session, oldest, produced, ack,
            b.u32(), b.u32(), b.u32(), b.u32(), b.u32(), b.u32(), b.u16(), b.u16())
        require(session != 0UL || mode == 0 || mode == 3) { "invalid v4 session" }
        require(oldest <= produced && ack <= produced) { "invalid offset counters" }
        return value
    }

    fun readFragment(payload: ByteArray): Fragment {
        require(payload.size > fragmentHeaderBytes) { "short v4 fragment" }
        val b = buffer(payload)
        val session = b.u64()
        val offset = b.u64()
        val blockStart = b.u64()
        val fifoEnd = b.u32()
        val tick = b.u32()
        val clockStart = b.u32()
        val clockEnd = b.u32()
        val count = b.u16()
        require(session != 0UL && count != 0 && count == b.remaining()) { "bad fragment length/session" }
        require(tick <= 0xffffffL && blockStart <= offset && offset - blockStart <= 0xffffUL) {
            "invalid FIFO fragment offset/tick"
        }
        require(offset <= ULong.MAX_VALUE - count.toULong()) { "offset overflow" }
        val data = ByteArray(count)
        b.get(data)
        return Fragment(session, offset, blockStart, fifoEnd, tick, clockStart, clockEnd, data)
    }

    /** Pure encoding helper; caller must enforce fsync + durable checkpoint before ACK. */
    fun ackOrResume(command: Char, session: ULong, offset: ULong): ByteArray {
        require(command == 'A' || command == 'R')
        require(session != 0UL)
        return ByteBuffer.allocate(17).order(ByteOrder.LITTLE_ENDIAN)
            .put(command.code.toByte()).putLong(session.toLong()).putLong(offset.toLong()).array()
    }
}

object RepOneWire {
    const val SUMMARY_BYTES = 22
    val service: UUID = UUID.fromString("a5183278-ca65-45b7-b6c3-a68552f2026d")
    val summary: UUID = UUID.fromString("a5183278-ca65-45b7-b6c3-a68552f20273")
    val bulk: UUID = UUID.fromString("a5183278-ca65-45b7-b6c3-a68552f20274")

    data class Summary(
        val deviceRepId: Int,
        val repNumber: Int,
        val meanVelocityMmS: Int,
        val romMm: Int,
        val peakVelocityMmS: Int,
        val peakHeightMm: Int,
        val durationMs: Int,
        val sampleCount: Int?,
        val linear3dMeanRaw: Int?,
        val linear3dRomRaw: Int?,
        val timeToPeakMs: Int?
    ) {
        val meanVelocityMs: Double get() = meanVelocityMmS / 1000.0
        val peakVelocityMs: Double get() = peakVelocityMmS / 1000.0
    }

    data class Bulk(
        val deviceRepId: Int,
        val sampleId: Int,
        val timeUs: Long,
        val xTenthsMm: Short,
        val yTenthsMm: Short,
        val zTenthsMm: Short
    )

    fun readSummary(payload: ByteArray): Summary {
        require(payload.size == 22) { "RepOne 0273 summary must be 22 bytes" }
        val b = ByteBuffer.wrap(payload).order(ByteOrder.LITTLE_ENDIAN)
        val a = IntArray(11) { b.short.toInt() and 0xffff }
        fun nullable(value: Int) = value.takeUnless { it == 0xffff }
        return Summary(a[0], a[1], a[2], a[3], a[4], a[5], a[6],
            nullable(a[7]), nullable(a[8]), nullable(a[9]), nullable(a[10]))
    }

    fun readBulk(payload: ByteArray): Bulk {
        require(payload.size == 14) { "RepOne 0274 record must be 14 bytes" }
        val b = ByteBuffer.wrap(payload).order(ByteOrder.LITTLE_ENDIAN)
        return Bulk(b.short.toInt() and 0xffff, b.short.toInt() and 0xffff,
            b.int.toLong() and 0xffffffffL, b.short, b.short, b.short)
    }
}