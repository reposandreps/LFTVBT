package org.lftvbt.collector

/**
 * One GATT connection attempt is never resurrected by a late callback or by
 * the adapter being enabled again. A fresh connection owns a fresh lifetime.
 * The service observes Android platform connection state outside the hot FIFO loop.
 */
internal class BleLinkLifetime {
    @Volatile private var ready = false
    @Volatile var closed = false
        private set
    val connected: Boolean get() = ready && !closed

    @Synchronized fun markReady(): Boolean {
        if (closed) return false
        ready = true
        return true
    }

    @Synchronized fun retire() {
        closed = true
        ready = false
    }

    fun reconcile(adapterEnabled: Boolean, gattConnected: Boolean): Boolean {
        if (!adapterEnabled || !gattConnected) retire()
        return connected
    }
}
