package org.lftvbt.collector

import org.junit.Assert.*
import org.junit.Test

class DeviceControlTest {
    @Test fun onePrimaryActionFollowsActualConnection() {
        assertEquals("Connect", DeviceControl.label("Disconnected", false, false))
        assertEquals("Reconnect", DeviceControl.label("Disconnected", false, true))
        assertEquals("Scanning…", DeviceControl.label("Disconnected", true, false))
        assertEquals("Connecting…", DeviceControl.label("Connecting", false, true))
        assertEquals("Disconnect", DeviceControl.label("Connected", false, true))
    }

    @Test fun connectedCalibrationDoesNotRepeatInitialConnectionPrompt() {
        assertEquals("", DeviceControl.calibrationGuidance(true, false, false, false,
            "Connect M5StickS3 on the Session tab"))
        assertEquals("Reconnect M5 in Session to continue", DeviceControl.calibrationGuidance(false, true, false, false, "Position device"))
        assertEquals("Pose accepted", DeviceControl.calibrationGuidance(true, true, false, false, "Pose accepted"))
        assertEquals("All poses accepted", DeviceControl.calibrationGuidance(true, false, false, true, "All poses accepted"))
    }
}
