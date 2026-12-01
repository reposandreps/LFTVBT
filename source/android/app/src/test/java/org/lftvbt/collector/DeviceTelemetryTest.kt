package org.lftvbt.collector
import org.junit.Test
import org.junit.Assert.*
import java.nio.ByteBuffer
import java.nio.ByteOrder
class DeviceTelemetryTest {
    @Test fun validatesBattery() {
        assertEquals(78, DeviceTelemetry.battery(byteArrayOf(78)))
        assertThrows(IllegalArgumentException::class.java) { DeviceTelemetry.battery(byteArrayOf(101)) }
        assertEquals("—", DeviceTelemetry.batteryLabel("Disconnected", 78, 0, 0))
        assertEquals("~78%", DeviceTelemetry.batteryLabel("Connected", 78, 0, 121_000))
    }
    @Test fun exactSessionAndOptionalTemperatures() {
        val s = ULong.MAX_VALUE - 1UL
        val b = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN)
            .put(1.toByte()).put(3.toByte()).putShort(0.toShort()).putLong(s.toLong()).putShort(1024.toShort()).putShort(1280.toShort()).array()
        val r = DeviceTelemetry.temperature(b, s)
        assertEquals(25.0, r.getDouble("start_c"), 0.0001)
        assertEquals(25.5, r.getDouble("end_c"), 0.0001)
        assertThrows(IllegalArgumentException::class.java) { DeviceTelemetry.temperature(b, s + 1UL) }
        b[1] = 1
        assertTrue(DeviceTelemetry.temperature(b,s).isNull("end_c"))
    }
}
