package org.lftvbt.collector

/** Pure presentation policy, shared across both device cards. */
internal object DeviceControl {
    fun label(connection: String, scanning: Boolean, known: Boolean): String = when {
        scanning -> "Scanning…"
        connection == "Connecting" -> "Connecting…"
        connection == "Connected" -> "Disconnect"
        known -> "Reconnect"
        else -> "Connect"
    }

    fun calibrationGuidance(connected: Boolean, active: Boolean, busy: Boolean,
                            complete: Boolean, message: String): String = when {
        !connected -> if (active) "Reconnect M5 in Session to continue" else "Connect M5 in Session"
        busy || active || complete -> message
        message.startsWith("Connect", ignoreCase = true) -> ""
        else -> message
    }
}
