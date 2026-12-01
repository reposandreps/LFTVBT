@preconcurrency import CoreBluetooth
import Foundation
import Combine

@MainActor
final class M5Bluetooth: NSObject, ObservableObject, CBCentralManagerDelegate, CBPeripheralDelegate, V4Link {
    struct Device: Identifiable, Equatable {
        let id: UUID
        let name: String
        let rssi: Int
    }

    @Published private(set) var devices: [Device] = []
    @Published private(set) var ready = false
    @Published private(set) var scanning = false
    @Published private(set) var connecting = false
    @Published private(set) var connectionText = "Bluetooth unavailable"
    @Published private(set) var deviceName: String?
    @Published private(set) var battery: Int?
    @Published private(set) var rememberedID: UUID?

    private var central: CBCentralManager!
    private var target: CBPeripheral?
    private var discovered: [UUID: CBPeripheral] = [:]
    private var dataChar, controlChar, statusChar, temperatureChar, batteryChar: CBCharacteristic?
    private let serviceID = CBUUID(string: V4Wire.service)
    private let batteryServiceID = CBUUID(string: "180F")
    private let batteryID = CBUUID(string: "2A19")
    private var discoveryPending = Set<CBUUID>()
    private var generation = 0
    private var scanGeneration = 0
    private var disconnecting: UUID?
    private var restorationPending = false
    @Published private(set) var restoredConnection = false

    private enum Operation: Equatable { case read, write, notify }
    private struct Pending {
        let operation: Operation
        let characteristic: CBUUID
        let id: UUID
        let continuation: CheckedContinuation<Data, Error>
    }
    private var pending: Pending?
    private var operationTimeout: Task<Void,Never>?
    private var packetWaiter: (UUID, CheckedContinuation<Data?, Error>)?
    private var packetTimeout: Task<Void,Never>?
    private var packets: [Data] = []
    private var head = 0
    private(set) var overflowed = false
    var connected: Bool {
        target?.state == .connected && dataChar != nil && controlChar != nil && statusChar != nil
    }

    override init() {
        super.init()
        if let previous = UserDefaults.standard.string(forKey: "lastM5Identifier") {
            rememberedID = UUID(uuidString: previous)
        }
        #if os(iOS)
        central = CBCentralManager(delegate: self, queue: .main, options: [
            CBCentralManagerOptionRestoreIdentifierKey: "org.lftvbt.collector.m5.central"
        ])
        #else
        central = CBCentralManager(delegate: self, queue: .main)
        #endif
    }

    // Reattach the same known peripheral only. The durable receiver decides
    // whether its source can be recovered; restoration never issues START.
    func centralManager(_ central: CBCentralManager, willRestoreState dict: [String : Any]) {
        let restored = dict[CBCentralManagerRestoredStatePeripheralsKey] as? [CBPeripheral] ?? []
        guard let p = restored.first(where: { $0.identifier == rememberedID }) else { return }
        generation += 1
        target = p; p.delegate = self
        ready = false; connecting = true; deviceName = p.name
        connectionText = "Restoring M5 connection"
        // Reuse the normal discovery/STATUS qualification, including a
        // previously subscribed DATA characteristic.
        restoredConnection = true; restorationPending = true
        armConnectionTimeout()
        continueRestoration()
    }

    private func continueRestoration() {
        guard restorationPending, let p = target, central.state == .poweredOn else { return }
        restorationPending = false
        if p.state == .connected { p.discoverServices([serviceID,batteryServiceID]) }
        else if p.state == .disconnected { central.connect(p) }
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state == .poweredOn {
            if restorationPending { continueRestoration() }
            else if !ready && !connecting { connectionText = "Disconnected" }
        } else if central.state != .unknown {
            scanGeneration += 1
            scanning = false
            disconnecting = nil
            clearConnection(message: central.state == .unauthorized ? "Bluetooth permission required" :
                            central.state == .poweredOff ? "Bluetooth is off" : "Bluetooth unavailable")
        }
    }

    func scan() {
        guard central.state == .poweredOn, !ready, !connecting, disconnecting == nil else { return }
        scanGeneration += 1
        let token = scanGeneration
        devices = []; discovered = [:]; scanning = true
        connectionText = "Scanning for LFTVBT devices"
        central.scanForPeripherals(withServices: [serviceID], options: nil)
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 10_000_000_000)
            guard let self, self.scanGeneration == token, self.scanning else { return }
            self.stopScan()
            self.connectionText = self.devices.isEmpty ? "No LFTVBT device found" : "Select the matching device ID"
        }
    }

    private func stopScan() {
        scanGeneration += 1
        central.stopScan(); scanning = false
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        guard scanning else { return }
        let name = (advertisementData[CBAdvertisementDataLocalNameKey] as? String) ??
            peripheral.name ?? "LFTVBT device"
        discovered[peripheral.identifier] = peripheral
        let device = Device(id: peripheral.identifier, name: name, rssi: RSSI.intValue)
        if let index = devices.firstIndex(where: { $0.id == device.id }) { devices[index] = device }
        else { devices.append(device) }
    }

    func connectTo(_ id: UUID) {
        guard central.state == .poweredOn, !ready, !connecting, disconnecting == nil else { return }
        guard let peripheral = discovered[id] ?? central.retrievePeripherals(withIdentifiers: [id]).first else {
            scan(); return
        }
        stopScan()
        generation += 1
        target = peripheral; peripheral.delegate = self
        restoredConnection = false; restorationPending = false
        connecting = true; ready = false
        deviceName = devices.first(where: { $0.id == id })?.name ?? peripheral.name
        connectionText = "Connecting"
        resetPackets()
        central.connect(peripheral, options: nil)
        armConnectionTimeout()
    }

    // Both restored and ordinary links must leave Connecting if discovery or
    // STATUS qualification never completes; generation rejects stale timers.
    private func armConnectionTimeout() {
        let token = generation
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 15_000_000_000)
            guard let self, self.generation == token, self.connecting else { return }
            self.invalidate("Connection timed out; reconnect")
        }
    }

    func reconnect() {
        if let id = rememberedID { connectTo(id) }
        else { scan() }
    }

    func disconnect() {
        invalidate("Disconnected")
    }

    private func clearConnection(message: String) {
        generation += 1
        ready = false; connecting = false
        restorationPending = false; restoredConnection = false
        target = nil
        dataChar = nil; controlChar = nil; statusChar = nil; temperatureChar = nil; batteryChar = nil
        discoveryPending = []
        let op = pending; pending = nil
        operationTimeout?.cancel(); operationTimeout = nil
        op?.continuation.resume(throwing: V4Error.invalid(message))
        let waiter = packetWaiter; packetWaiter = nil
        packetTimeout?.cancel(); packetTimeout = nil
        waiter?.1.resume(throwing: V4Error.invalid(message))
        battery = nil
        connectionText = message
    }

    private func invalidate(_ message: String) {
        if let peripheral = target, peripheral.state != .disconnected {
            disconnecting = peripheral.identifier
            central.cancelPeripheralConnection(peripheral)
        }
        clearConnection(message: message)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        guard target === peripheral else { return }
        peripheral.discoverServices([serviceID, batteryServiceID])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        if disconnecting == peripheral.identifier { disconnecting = nil }
        guard target === peripheral else { return }
        clearConnection(message: error.map { V4Error.bluetooth($0, operation: "connect").localizedDescription } ?? "Connection failed")
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        if disconnecting == peripheral.identifier { disconnecting = nil }
        guard target === peripheral else { return }
        clearConnection(message: error.map { V4Error.bluetooth($0, operation: "disconnect").localizedDescription } ?? "Disconnected")
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard target === peripheral else { return }
        guard error == nil, let services = peripheral.services,
              services.contains(where: { $0.uuid == serviceID }) else {
            invalidate(error.map { V4Error.bluetooth($0, operation: "service discovery").localizedDescription } ?? "M5 v4 service unavailable"); return
        }
        discoveryPending = Set(services.filter { $0.uuid == serviceID || $0.uuid == batteryServiceID }.map { $0.uuid })
        for service in services {
            if service.uuid == serviceID {
                peripheral.discoverCharacteristics([CBUUID(string: V4Wire.data), CBUUID(string: V4Wire.control),
                    CBUUID(string: V4Wire.status), CBUUID(string: V4Wire.temperature)], for: service)
            } else if service.uuid == batteryServiceID {
                peripheral.discoverCharacteristics([batteryID], for: service)
            }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        guard target === peripheral, discoveryPending.contains(service.uuid) else { return }
        if service.uuid == serviceID {
            if let error { invalidate(V4Error.bluetooth(error, operation: "characteristic discovery").localizedDescription); return }
            for characteristic in service.characteristics ?? [] {
                switch characteristic.uuid {
                case CBUUID(string: V4Wire.data): dataChar = characteristic
                case CBUUID(string: V4Wire.control): controlChar = characteristic
                case CBUUID(string: V4Wire.status): statusChar = characteristic
                case CBUUID(string: V4Wire.temperature): temperatureChar = characteristic
                default: break
                }
            }
        } else if error == nil {
            batteryChar = service.characteristics?.first(where: { $0.uuid == batteryID })
        }
        discoveryPending.remove(service.uuid)
        guard discoveryPending.isEmpty else { return }
        guard connected, dataChar?.properties.contains(.notify) == true,
              statusChar?.properties.contains(.read) == true,
              controlChar?.properties.contains(.write) == true else {
            invalidate("Required v4 GATT characteristics missing"); return
        }
        let token = generation
        Task { [weak self] in
            guard let self else { return }
            do {
                _ = try await self.status()
                if let batteryChar = self.batteryChar,
                   let bytes = try? await self.perform(.read, batteryChar, value: nil),
                   bytes.count == 1, let level = bytes.first, level <= 100 {
                    self.battery = Int(level)
                }
                guard self.generation == token, self.connected else { return }
                self.ready = true; self.connecting = false; self.connectionText = "Connected"
                self.rememberedID = peripheral.identifier
                UserDefaults.standard.set(peripheral.identifier.uuidString, forKey: "lastM5Identifier")
            } catch {
                if self.generation == token { self.invalidate(error.localizedDescription) }
            }
        }
    }

    private func resolve(_ operation: Operation, _ characteristic: CBCharacteristic,
                         value: Data = Data(), error: Error?) {
        guard let op = pending, op.operation == operation, op.characteristic == characteristic.uuid else { return }
        pending = nil
        operationTimeout?.cancel(); operationTimeout = nil
        if let error { op.continuation.resume(throwing: V4Error.bluetooth(error, operation: "\(operation) \(characteristic.uuid.uuidString)")) }
        else { op.continuation.resume(returning: value) }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard target === peripheral else { return }
        if characteristic.uuid == dataChar?.uuid {
            guard error == nil, let packet = characteristic.value else {
                overflowed = true
                let waiter = packetWaiter; packetWaiter = nil
                packetTimeout?.cancel(); packetTimeout = nil
                waiter?.1.resume(throwing: error.map { V4Error.bluetooth($0, operation: "DATA notification") } ?? V4Error.invalid("DATA notification missing value"))
                return
            }
            // Wake the receiver directly from the CoreBluetooth delegate;
            // background scheduling need not keep a 10 ms polling loop alive.
            if let waiter = packetWaiter {
                packetWaiter = nil
                packetTimeout?.cancel(); packetTimeout = nil
                waiter.1.resume(returning: packet)
            } else {
                guard packets.count - head < 2048 else { overflowed = true; return }
                packets.append(packet)
            }
        } else {
            resolve(.read, characteristic, value: characteristic.value ?? Data(), error: error)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        guard target === peripheral else { return }
        resolve(.write, characteristic, error: error)
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic, error: Error?) {
        guard target === peripheral else { return }
        resolve(.notify, characteristic, value: Data([characteristic.isNotifying ? 1 : 0]), error: error)
    }

    private func perform(_ operation: Operation, _ characteristic: CBCharacteristic,
                         value: Data?) async throws -> Data {
        guard connected, let peripheral = target else { throw V4Error.invalid("M5 disconnected") }
        try requireV4(pending == nil, "Concurrent GATT operation refused")
        if operation == .write { try requireV4(value != nil, "Missing control bytes") }
        let id = UUID()
        return try await withCheckedThrowingContinuation { continuation in
            pending = Pending(operation: operation, characteristic: characteristic.uuid, id: id, continuation: continuation)
            switch operation {
            case .read: peripheral.readValue(for: characteristic)
            case .write: peripheral.writeValue(value!, for: characteristic, type: .withResponse)
            case .notify: peripheral.setNotifyValue(value == Data([1]), for: characteristic)
            }
            operationTimeout = Task { [weak self] in
                do { try await Task.sleep(nanoseconds: 8_000_000_000) } catch { return }
                guard let self, self.pending?.id == id else { return }
                // Retire the whole link before another request can confuse a
                // late callback with a newer ATT transaction.
                self.invalidate("Bluetooth \(operation) \(characteristic.uuid.uuidString) timed out; reconnect")
            }
        }
    }

    func status() async throws -> V4Wire.Status {
        guard let statusChar else { throw V4Error.invalid("STATUS unavailable") }
        return try await V4Wire.Status(perform(.read, statusChar, value: nil))
    }

    func subscribe() async throws {
        guard let dataChar else { throw V4Error.invalid("DATA unavailable") }
        if !dataChar.isNotifying {
            let reply = try await perform(.notify, dataChar, value: Data([1]))
            try requireV4(reply == Data([1]), "DATA subscription failed")
        }
    }

    func unsubscribe() async throws {
        guard let dataChar else { throw V4Error.invalid("DATA unavailable") }
        if dataChar.isNotifying {
            let reply = try await perform(.notify, dataChar, value: Data([0]))
            try requireV4(reply == Data([0]), "DATA unsubscribe failed")
        }
    }

    func writeControl(_ value: Data) async throws {
        guard let controlChar else { throw V4Error.invalid("CONTROL unavailable") }
        _ = try await perform(.write, controlChar, value: value)
    }

    func temperature() async throws -> Data? {
        guard let temperatureChar else { return nil }
        return try await perform(.read, temperatureChar, value: nil)
    }

    func resetPackets() {
        packets.removeAll(keepingCapacity: true); head = 0; overflowed = false
    }

    func nextPacket(wait: TimeInterval) async throws -> Data? {
        try requireV4(connected && !overflowed, "BLE disconnected or notification queue overflow")
        if head < packets.count {
            let packet = packets[head]; head += 1
            if head >= 256 || head == packets.count { packets.removeFirst(head); head = 0 }
            return packet
        }
        if wait <= 0 { return nil }
        try requireV4(packetWaiter == nil, "Concurrent DATA receiver refused")
        let id = UUID()
        return try await withCheckedThrowingContinuation { continuation in
            packetWaiter = (id, continuation)
            packetTimeout = Task { [weak self] in
                do { try await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000)) } catch { return }
                guard let self, let waiter = self.packetWaiter, waiter.0 == id else { return }
                self.packetWaiter = nil; self.packetTimeout = nil
                waiter.1.resume(returning: nil)
            }
        }
    }

    func reconnectForCapture() async throws {
        guard let id = rememberedID else { throw V4Error.invalid("No known M5 to reconnect") }
        // Same-device reconnect only. No scans or new START during an active capture.
        let deadline = ProcessInfo.processInfo.systemUptime + 20
        if connected && ready && overflowed {
            try await unsubscribe()
            resetPackets()
            return
        }
        if connected && ready { resetPackets(); return }
        while ProcessInfo.processInfo.systemUptime < deadline {
            if ready && connected {
                try requireV4(target?.identifier == id, "Wrong reconnect peripheral")
                resetPackets(); return
            }
            if !connecting && disconnecting == nil { connectTo(id) }
            try await Task.sleep(nanoseconds: 250_000_000)
        }
        throw V4Error.invalid("Same M5 did not reconnect within recovery window")
    }

}