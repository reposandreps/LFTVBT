package org.lftvbt.collector

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

/**
 * RepOne's own BLE session. It never uses the M5 GATT client, sends a vendor
 * command, reads the potentially stateful 0282 scalar, or acknowledges 0274.
 * 0273 notifications remain a reference, NOT independent truth or raw trajectory.
 */
internal data class RepOneNotification(
    val payload: ByteArray, val timeUnixNs: Long, val timeMonotonicNs: Long
)

internal interface RepOneConnection : AutoCloseable {
    val connected: Boolean
    val overflowed: Boolean
    suspend fun subscribeSummary()
    suspend fun nextSummary(waitMs: Long): RepOneNotification?
    fun discardBeforeStart()
}

@SuppressLint("MissingPermission")
internal object RepOneDiscovery {
    data class Candidate(val address: String, val name: String)
    suspend fun scan(context: Context, timeoutMs: Long = 10_000): List<Candidate> {
        val adapter = context.getSystemService(BluetoothManager::class.java).adapter
        require(adapter?.isEnabled == true) { "Turn on Bluetooth first" }
        val scanner = requireNotNull(adapter.bluetoothLeScanner) { "BLE scanner unavailable" }
        val found = linkedMapOf<String, Candidate>()
        val failed = AtomicBoolean(false)
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                synchronized(found) {
                    found[result.device.address] = Candidate(
                        result.device.address,
                        result.device.name ?: result.scanRecord?.deviceName ?: "RepOne Tether"
                    )
                }
            }
            override fun onScanFailed(errorCode: Int) { failed.set(true) }
        }
        scanner.startScan(
            listOf(ScanFilter.Builder().setServiceUuid(ParcelUuid(RepOneWire.service)).build()),
            ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(),
            callback
        )
        try { delay(timeoutMs) } finally { runCatching { scanner.stopScan(callback) } }
        check(!failed.get()) { "RepOne BLE scan failed" }
        return synchronized(found) { found.values.toList() }
    }
}

@SuppressLint("MissingPermission")
internal class AndroidRepOneBle private constructor(
    private val context: Context,
    private val peripheral: BluetoothDevice
) : RepOneConnection {
    companion object {
        private val CCCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        suspend fun open(context: Context, peripheral: BluetoothDevice): AndroidRepOneBle {
            val link = AndroidRepOneBle(context.applicationContext, peripheral)
            try { link.connect(); return link }
            catch (ex: Exception) { link.close(); throw ex }
        }
    }

    private val ops = Mutex()
    private val ready = CompletableDeferred<BluetoothGatt>()
    private val mtuResult = CompletableDeferred<Int>()
    private val summaryPackets = Channel<RepOneNotification>(capacity = 256)
    private val lostPackets = AtomicBoolean(false)
    @Volatile private var gatt: BluetoothGatt? = null
    private val lifetime = BleLinkLifetime()
    @Volatile private var subscribed = false
    @Volatile private var pendingDescriptor: CompletableDeferred<Unit>? = null
    @Volatile private var pendingBattery: CompletableDeferred<ByteArray>? = null

    override val connected: Boolean get() = lifetime.connected

    fun refreshPlatformLink(): Boolean {
        if (!connected) return false
        val alive = runCatching {
            val manager = context.getSystemService(BluetoothManager::class.java)
            lifetime.reconcile(manager.adapter?.isEnabled == true,
                manager.getConnectionState(peripheral, BluetoothProfile.GATT) == BluetoothProfile.STATE_CONNECTED)
        }.getOrDefault(false)
        if (!alive) close()
        return alive
    }
    override val overflowed: Boolean get() = lostPackets.get()

    private val callback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (lifetime.closed) { runCatching { g.close() }; return }
            if (status == BluetoothGatt.GATT_SUCCESS && newState == BluetoothProfile.STATE_CONNECTED) {
                if (!g.discoverServices()) {
                    ready.completeExceptionally(IllegalStateException("RepOne service discovery rejected"))
                }
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED ||
                status != BluetoothGatt.GATT_SUCCESS) {
                lifetime.retire()
                val error = IllegalStateException("RepOne BLE disconnected ($status)")
                if (!ready.isCompleted) ready.completeExceptionally(error)
                if (!mtuResult.isCompleted) mtuResult.completeExceptionally(error)
                pendingDescriptor?.completeExceptionally(error)
                pendingBattery?.completeExceptionally(error)
                close()
            }
        }
        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            if (lifetime.closed) return
            val service = if (status == BluetoothGatt.GATT_SUCCESS)
                g.getService(RepOneWire.service) else null
            val summary = service?.getCharacteristic(RepOneWire.summary)
            if (summary == null ||
                summary.properties and BluetoothGattCharacteristic.PROPERTY_NOTIFY == 0) {
                ready.completeExceptionally(
                    IllegalStateException("RepOne 0273 summary notifications unavailable"))
            } else {
                if (lifetime.markReady()) ready.complete(g)
            }
        }
        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            if (status == BluetoothGatt.GATT_SUCCESS) mtuResult.complete(mtu)
            else mtuResult.completeExceptionally(
                IllegalStateException("RepOne MTU negotiation failed ($status)"))
        }
        override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic,
                                          value: ByteArray, status: Int) {
            if (c.uuid == DeviceTelemetry.batteryLevel) {
                val reply = pendingBattery ?: return
                if (status == BluetoothGatt.GATT_SUCCESS) reply.complete(value.copyOf())
                else reply.completeExceptionally(IllegalStateException("Battery read failed $status"))
            }
        }
        @Suppress("DEPRECATION")
        override fun onCharacteristicRead(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) {
            if (Build.VERSION.SDK_INT < 33) onCharacteristicRead(g, c, c.value ?: ByteArray(0), status)
        }
        override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, status: Int) {
            val operation = pendingDescriptor
            if (operation != null) {
                if (status == BluetoothGatt.GATT_SUCCESS) operation.complete(Unit)
                else operation.completeExceptionally(
                    IllegalStateException("RepOne CCCD write failed ($status)"))
            }
        }
        override fun onCharacteristicChanged(
            g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray
        ) {
            if (!lifetime.closed && c.uuid == RepOneWire.summary && subscribed) {
                val item = RepOneNotification(
                    value.copyOf(), System.currentTimeMillis() * 1_000_000L, System.nanoTime()
                )
                if (summaryPackets.trySend(item).isFailure) lostPackets.set(true)
            }
        }
        @Suppress("DEPRECATION")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            if (Build.VERSION.SDK_INT < 33)
                onCharacteristicChanged(g, c, c.value ?: ByteArray(0))
        }
    }

    private suspend fun connect() {
        gatt = peripheral.connectGatt(context, false, callback, BluetoothDevice.TRANSPORT_LE)
        val connection = withTimeout(20_000) { ready.await() }
        check(connection.requestMtu(185)) { "RepOne MTU request rejected" }
        val mtu = withTimeout(10_000) { mtuResult.await() }
        require(mtu >= RepOneWire.SUMMARY_BYTES + 3) {
            "RepOne MTU $mtu cannot carry a 22-byte summary"
        }
    }

    suspend fun batteryLevel(): Int? = ops.withLock {
        val connection = gatt ?: return@withLock null
        val ch = connection.getService(DeviceTelemetry.batteryService)
            ?.getCharacteristic(DeviceTelemetry.batteryLevel) ?: return@withLock null
        if (!connected || ch.properties and BluetoothGattCharacteristic.PROPERTY_READ == 0)
            return@withLock null
        val reply = CompletableDeferred<ByteArray>()
        pendingBattery = reply
        try {
            check(connection.readCharacteristic(ch))
            DeviceTelemetry.battery(withTimeout(2_000) { reply.await() })
        } finally { pendingBattery = null }
    }

    override suspend fun subscribeSummary() = ops.withLock {
        if (subscribed) return@withLock
        check(connected) { "RepOne link disconnected" }
        val connection = checkNotNull(gatt)
        val ch = checkNotNull(
            connection.getService(RepOneWire.service)?.getCharacteristic(RepOneWire.summary))
        val cccd = checkNotNull(ch.getDescriptor(CCCD)) { "No RepOne 0273 CCCD" }
        check(connection.setCharacteristicNotification(ch, true)) {
            "Cannot enable RepOne summary callbacks"
        }
        val result = CompletableDeferred<Unit>()
        pendingDescriptor = result
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                check(connection.writeDescriptor(
                    cccd, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                ) == BluetoothStatusCodes.SUCCESS) { "RepOne CCCD request rejected" }
            } else {
                @Suppress("DEPRECATION")
                cccd.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                @Suppress("DEPRECATION")
                check(connection.writeDescriptor(cccd)) { "RepOne CCCD request rejected" }
            }
            withTimeout(10_000) { result.await() }
            subscribed = true
        } finally { pendingDescriptor = null }
    }

    override fun discardBeforeStart() {
        while (summaryPackets.tryReceive().getOrNull() != null) { /* pretrial packets */ }
    }

    override suspend fun nextSummary(waitMs: Long): RepOneNotification? {
        if (waitMs <= 0) return summaryPackets.tryReceive().getOrNull()
        return withTimeoutOrNull(waitMs) { summaryPackets.receiveCatching().getOrNull() }
    }

    @Synchronized override fun close() {
        lifetime.retire()
        subscribed = false
        val error = IllegalStateException("RepOne link closed")
        ready.completeExceptionally(error)
        mtuResult.completeExceptionally(error)
        pendingDescriptor?.completeExceptionally(error)
        pendingBattery?.completeExceptionally(error)
        summaryPackets.close()
        runCatching { gatt?.close() }
        gatt = null
    }
}