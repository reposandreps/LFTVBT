package org.lftvbt.collector

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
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

/** No BLE operations are attempted before the Activity grants runtime permissions. */
@SuppressLint("MissingPermission")
internal object M5Discovery {
    data class Candidate(val address: String, val name: String)
    suspend fun scan(context: Context, timeoutMs: Long = 10_000): List<Candidate> {
        val manager = context.getSystemService(BluetoothManager::class.java)
        require(manager.adapter?.isEnabled == true) { "Turn on Bluetooth first" }
        val scanner = requireNotNull(manager.adapter.bluetoothLeScanner) { "BLE scanner unavailable" }
        val candidates = linkedMapOf<String, Candidate>()
        val failure = AtomicBoolean(false)
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val device = result.device
                synchronized(candidates) {
                    candidates[device.address] = Candidate(
                        device.address, device.name ?: result.scanRecord?.deviceName ?: "M5StickS3"
                    )
                }
            }
            override fun onScanFailed(errorCode: Int) { failure.set(true) }
        }
        val filters = listOf(ScanFilter.Builder()
            .setServiceUuid(ParcelUuid(V4Wire.service)).build())
        scanner.startScan(filters,
            ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback)
        try {
            delay(timeoutMs)
        } finally {
            runCatching { scanner.stopScan(callback) }
        }
        require(!failure.get()) { "BLE scan failed" }
        return synchronized(candidates) { candidates.values.toList() }
    }
}

/**
 * One M5StickS3 GATT link. Android's BLE callbacks only enqueue packet copies
 * or complete a pending GATT operation; they never touch disk or the UI.
 * Operations are serialized to prevent overlapping Android GATT requests.
 */
@SuppressLint("MissingPermission")
internal class AndroidV4Ble private constructor(
    private val context: Context,
    private val device: BluetoothDevice
) : V4Connection {
    companion object {
        private val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        suspend fun open(context: Context, device: BluetoothDevice): AndroidV4Ble {
            val link = AndroidV4Ble(context.applicationContext, device)
            try {
                link.connect()
                return link
            } catch (ex: Exception) {
                link.close()
                throw ex
            }
        }
    }

    private val gate = Mutex()
    private val ready = CompletableDeferred<BluetoothGatt>()
    private val negotiatedMtu = CompletableDeferred<Int>()
    private val packetQueue = Channel<ByteArray>(capacity = 512)
    private val overflowFlag = AtomicBoolean(false)
    @Volatile private var notificationsEnabled = false
    @Volatile private var pending: Pending? = null
    @Volatile private var gatt: BluetoothGatt? = null
    private val lifetime = BleLinkLifetime()
    override val connected: Boolean get() = lifetime.connected

    fun refreshPlatformLink(): Boolean {
        if (!connected) return false
        val alive = runCatching {
            val manager = context.getSystemService(BluetoothManager::class.java)
            lifetime.reconcile(manager.adapter?.isEnabled == true,
                manager.getConnectionState(device, BluetoothProfile.GATT) == BluetoothProfile.STATE_CONNECTED)
        }.getOrDefault(false)
        if (!alive) close()
        return alive
    }
    override val overflowed: Boolean get() = overflowFlag.get()

    private sealed interface Pending {
        fun abort(ex: Exception)
        data class Read(val uuid: UUID, val reply: CompletableDeferred<ByteArray>) : Pending {
            override fun abort(ex: Exception) { reply.completeExceptionally(ex) }
        }
        data class Write(val uuid: UUID, val reply: CompletableDeferred<Unit>) : Pending {
            override fun abort(ex: Exception) { reply.completeExceptionally(ex) }
        }
        data class Descriptor(val reply: CompletableDeferred<Unit>) : Pending {
            override fun abort(ex: Exception) { reply.completeExceptionally(ex) }
        }
    }

    private val callback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (lifetime.closed) { runCatching { g.close() }; return }
            if (status == BluetoothGatt.GATT_SUCCESS && newState == BluetoothProfile.STATE_CONNECTED) {
                if (!g.discoverServices()) {
                    ready.completeExceptionally(IllegalStateException("Service discovery could not start"))
                }
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED ||
                status != BluetoothGatt.GATT_SUCCESS) {
                lifetime.retire()
                notificationsEnabled = false
                val ex = IllegalStateException("M5 GATT disconnected (status $status)")
                if (!ready.isCompleted) ready.completeExceptionally(ex)
                if (!negotiatedMtu.isCompleted) negotiatedMtu.completeExceptionally(ex)
                pending?.abort(ex)
                close()
            }
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            if (lifetime.closed) return
            if (status != BluetoothGatt.GATT_SUCCESS) {
                ready.completeExceptionally(IllegalStateException("M5 service discovery failed: $status"))
                return
            }
            val service = g.getService(V4Wire.service)
            if (service == null ||
                listOf(V4Wire.data, V4Wire.control, V4Wire.status).any {
                    service.getCharacteristic(it) == null
                }) {
                ready.completeExceptionally(IllegalStateException("M5 v4 GATT service incomplete"))
                return
            }
            if (lifetime.markReady()) ready.complete(g)
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            if (status == BluetoothGatt.GATT_SUCCESS) negotiatedMtu.complete(mtu)
            else negotiatedMtu.completeExceptionally(IllegalStateException("GATT MTU negotiation failed: $status"))
        }

        override fun onCharacteristicRead(
            g: BluetoothGatt, characteristic: BluetoothGattCharacteristic,
            value: ByteArray, status: Int
        ) {
            val p = pending
            if (p is Pending.Read && p.uuid == characteristic.uuid) {
                if (status == BluetoothGatt.GATT_SUCCESS) p.reply.complete(value.copyOf())
                else p.reply.completeExceptionally(IllegalStateException("GATT read failed $status"))
            }
        }

        @Suppress("DEPRECATION")
        override fun onCharacteristicRead(
            g: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int
        ) {
            if (Build.VERSION.SDK_INT < 33) {
                onCharacteristicRead(g, characteristic, characteristic.value ?: ByteArray(0), status)
            }
        }

        override fun onCharacteristicWrite(
            g: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int
        ) {
            val p = pending
            if (p is Pending.Write && p.uuid == characteristic.uuid) {
                if (status == BluetoothGatt.GATT_SUCCESS) p.reply.complete(Unit)
                else p.reply.completeExceptionally(IllegalStateException("GATT write failed $status"))
            }
        }

        override fun onDescriptorWrite(g: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) {
            val p = pending
            if (p is Pending.Descriptor) {
                if (status == BluetoothGatt.GATT_SUCCESS) p.reply.complete(Unit)
                else p.reply.completeExceptionally(IllegalStateException("CCCD write failed $status"))
            }
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray
        ) {
            if (!lifetime.closed && characteristic.uuid == V4Wire.data) {
                if (packetQueue.trySend(value.copyOf()).isFailure) overflowFlag.set(true)
            }
        }

        @Suppress("DEPRECATION")
        override fun onCharacteristicChanged(
            g: BluetoothGatt, characteristic: BluetoothGattCharacteristic
        ) {
            if (Build.VERSION.SDK_INT < 33) {
                onCharacteristicChanged(g, characteristic, characteristic.value ?: ByteArray(0))
            }
        }
    }

    private suspend fun connect() {
        gatt = device.connectGatt(context, false, callback, BluetoothDevice.TRANSPORT_LE)
        val connection = withTimeout(20_000) { ready.await() }
        // Firmware v4 headers alone are 42 bytes. Android defaults to ATT MTU 23,
        // which cannot carry a single fragment and leaves the source in PSRAM.
        check(connection.requestMtu(185)) { "BLE MTU request was rejected" }
        val mtu = withTimeout(10_000) { negotiatedMtu.await() }
        require(mtu >= V4Wire.fragmentHeaderBytes + 4) {
            "BLE MTU $mtu is too small for a v4 FIFO fragment"
        }
    }

    private fun characteristic(uuid: UUID): BluetoothGattCharacteristic {
        val connection = checkNotNull(gatt) { "No GATT link" }
        check(connected) { "M5 disconnected" }
        return checkNotNull(connection.getService(V4Wire.service)?.getCharacteristic(uuid)) {
            "Missing v4 characteristic $uuid"
        }
    }

    private suspend fun read(uuid: UUID, service: UUID = V4Wire.service): ByteArray = gate.withLock {
        val d = CompletableDeferred<ByteArray>()
        val ch = if (service == V4Wire.service) characteristic(uuid) else
            checkNotNull(gatt?.getService(service)?.getCharacteristic(uuid)) { "Optional characteristic unavailable" }
        pending = Pending.Read(uuid, d)
        try {
            check(checkNotNull(gatt).readCharacteristic(ch)) { "GATT read not accepted" }
            withTimeout(10_000) { d.await() }
        } finally { pending = null }
    }

    private suspend fun write(uuid: UUID, value: ByteArray) = gate.withLock {
        val d = CompletableDeferred<Unit>()
        val ch = characteristic(uuid)
        pending = Pending.Write(uuid, d)
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                check(checkNotNull(gatt).writeCharacteristic(
                    ch, value, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                ) == BluetoothStatusCodes.SUCCESS) { "GATT write not accepted" }
            } else {
                @Suppress("DEPRECATION")
                ch.value = value
                @Suppress("DEPRECATION")
                check(checkNotNull(gatt).writeCharacteristic(ch)) { "GATT write not accepted" }
            }
            withTimeout(10_000) { d.await() }
        } finally { pending = null }
    }

    suspend fun batteryLevel(): Int? = if (gatt?.getService(DeviceTelemetry.batteryService)
        ?.getCharacteristic(DeviceTelemetry.batteryLevel) == null) null else
        DeviceTelemetry.battery(read(DeviceTelemetry.batteryLevel, DeviceTelemetry.batteryService))

    override suspend fun temperature(): ByteArray? =
        if (gatt?.getService(V4Wire.service)?.getCharacteristic(V4Wire.temperature) == null) null
        else read(V4Wire.temperature)

    override suspend fun status(): V4Wire.Status = V4Wire.readStatus(read(V4Wire.status))
    override suspend fun writeControl(value: ByteArray) = write(V4Wire.control, value)

    private suspend fun notifications(enabled: Boolean) = gate.withLock {
        if (notificationsEnabled == enabled) return@withLock
        val connection = checkNotNull(gatt)
        val characteristic = characteristic(V4Wire.data)
        val descriptor = checkNotNull(characteristic.getDescriptor(CCCD)) { "No v4 notify CCCD" }
        if (enabled) {
            check(connection.setCharacteristicNotification(characteristic, true)) {
                "Cannot enable Android notification routing"
            }
        }
        val reply = CompletableDeferred<Unit>()
        pending = Pending.Descriptor(reply)
        try {
            val bytes = if (enabled) BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                else BluetoothGattDescriptor.DISABLE_NOTIFICATION_VALUE
            if (Build.VERSION.SDK_INT >= 33) {
                check(connection.writeDescriptor(descriptor, bytes) == BluetoothStatusCodes.SUCCESS) {
                    "CCCD write not accepted"
                }
            } else {
                @Suppress("DEPRECATION")
                descriptor.value = bytes
                @Suppress("DEPRECATION")
                check(connection.writeDescriptor(descriptor)) { "CCCD write not accepted" }
            }
            withTimeout(10_000) { reply.await() }
            if (!enabled) connection.setCharacteristicNotification(characteristic, false)
            notificationsEnabled = enabled
        } finally { pending = null }
    }

    override suspend fun subscribe() = notifications(true)
    override suspend fun unsubscribe() = notifications(false)

    override suspend fun nextPacket(waitMs: Long): ByteArray? {
        if (waitMs <= 0) return packetQueue.tryReceive().getOrNull()
        return withTimeoutOrNull(waitMs) { packetQueue.receiveCatching().getOrNull() }
    }

    @Synchronized override fun close() {
        lifetime.retire()
        notificationsEnabled = false
        val error = IllegalStateException("M5 GATT link closed")
        ready.completeExceptionally(error)
        negotiatedMtu.completeExceptionally(error)
        pending?.abort(error)
        packetQueue.close()
        runCatching { gatt?.close() }
        gatt = null
    }
}