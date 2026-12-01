package org.lftvbt.collector

import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.*
import org.junit.Test

class WireProtocolsTest {
    @Test fun v4StatusKeepsUnsignedCountersAndChecksOffsets() {
        val bb = ByteBuffer.allocate(64).order(ByteOrder.LITTLE_ENDIAN)
        bb.put(4).put(5).putShort(809)
        bb.putLong(17).putLong(0).putLong(52).putLong(52)
        repeat(6) { bb.putInt(if (it == 0) 0xdeadbeef.toInt() else 0) }
        bb.putShort(185).putShort(4)
        val result = V4Wire.readStatus(bb.array())
        assertEquals(5, result.mode)
        assertEquals(809, result.odrHz)
        assertEquals(0xdeadbeefL, result.crc32)
        assertEquals(52UL, result.acknowledged)
        val bad = bb.array()
        bad[0] = 3
        assertThrows(IllegalArgumentException::class.java) { V4Wire.readStatus(bad) }
    }

    @Test fun v4FragmentRejectsTruncationAndPreservesRaw() {
        val bb = ByteBuffer.allocate(46).order(ByteOrder.LITTLE_ENDIAN)
        bb.putLong(5).putLong(0).putLong(0).putInt(120).putInt(31)
        bb.putInt(100).putInt(140).putShort(4).put(byteArrayOf(0x8c.toByte(), 1, 2, 3))
        val result = V4Wire.readFragment(bb.array())
        assertArrayEquals(byteArrayOf(0x8c.toByte(), 1, 2, 3), result.raw)
        assertEquals(31L, result.tick24)
        assertThrows(IllegalArgumentException::class.java) {
            V4Wire.readFragment(bb.array().copyOf(45))
        }
    }

    @Test fun v4AckHasExactLittleEndianWireShape() {
        val ack = V4Wire.ackOrResume('A', 0x01020304UL, 52UL)
        assertEquals(17, ack.size)
        assertEquals('A'.code.toByte(), ack[0])
        assertEquals(4.toByte(), ack[1])
        assertEquals(52.toByte(), ack[9])
    }

    @Test fun repOne0273MatchesKnownFieldUnits() {
        val b = ByteBuffer.allocate(22).order(ByteOrder.LITTLE_ENDIAN)
        intArrayOf(7, 3, 432, 475, 850, 300, 1290, 15, 0xffff, 0xffff, 0xffff)
            .forEach { b.putShort(it.toShort()) }
        val r = RepOneWire.readSummary(b.array())
        assertEquals(7, r.deviceRepId)
        assertEquals(3, r.repNumber)
        assertEquals(0.432, r.meanVelocityMs, 1e-9)
        assertEquals(0.850, r.peakVelocityMs, 1e-9)
        assertNull(r.linear3dMeanRaw)
        assertThrows(IllegalArgumentException::class.java) {
            RepOneWire.readSummary(ByteArray(21))
        }
    }

    @Test fun repOne0274PreservesSignedAxes() {
        val b = ByteBuffer.allocate(14).order(ByteOrder.LITTLE_ENDIAN)
        b.putShort(7).putShort(2).putInt(99500).putShort(-14).putShort(20).putShort(0)
        val r = RepOneWire.readBulk(b.array())
        assertEquals(99500L, r.timeUs)
        assertEquals((-14).toShort(), r.xTenthsMm)
        assertEquals(20.toShort(), r.yTenthsMm)
    }
}
