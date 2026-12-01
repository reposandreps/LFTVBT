package org.lftvbt.collector

import org.junit.Assert.*
import org.junit.Test

class BleLinkLifetimeTest {
    @Test fun adapterOffPermanentlyRetiresBothKindsOfConnection() {
        val m5 = BleLinkLifetime()
        val reference = BleLinkLifetime()
        for (link in listOf(m5, reference)) {
            assertTrue(link.markReady())
            assertTrue(link.reconcile(true, true))
            assertFalse(link.reconcile(false, true))
            assertFalse(link.reconcile(true, true))
            assertFalse(link.markReady()) // stale callback after adapter ON
        }
        assertTrue(BleLinkLifetime().markReady()) // new connection may succeed
    }

    @Test fun missedGattCallbackIsDetectedByPlatformState() {
        val link = BleLinkLifetime()
        assertTrue(link.markReady())
        assertFalse(link.reconcile(true, false))
        assertFalse(link.connected)
        assertFalse(link.markReady())
    }

    @Test fun lateServiceDiscoveryCannotResurrectRetiredAttempt() {
        val link = BleLinkLifetime()
        link.retire()
        assertFalse(link.markReady())
        assertFalse(link.connected)
    }
}
