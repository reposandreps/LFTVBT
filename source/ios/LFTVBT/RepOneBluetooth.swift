import Foundation
import Combine
@preconcurrency import CoreBluetooth

@MainActor
final class RepOneBluetooth: NSObject, ObservableObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    struct Device: Identifiable { let id: UUID; let name: String }
    @Published private(set) var devices: [Device] = []
    @Published private(set) var ready = false
    @Published private(set) var connecting = false
    @Published private(set) var scanning = false
    @Published private(set) var battery: Int?
    @Published private(set) var rememberedID: UUID?
    @Published private(set) var connectionText = "RepOne disconnected"
    @Published private(set) var summaryCount = 0
    private var central: CBCentralManager!
    private var found: [UUID: CBPeripheral] = [:]
    private var peripheral: CBPeripheral?
    private var evidence: RepOneEvidence?
    private var generation = UUID()
    private var restorationPending = false
    private let service = CBUUID(string: RepOneWire.service)
    private let summary = CBUUID(string: RepOneWire.summary)
    override init() {
        super.init()
        if let value = UserDefaults.standard.string(forKey: "repone-peripheral-v1") { rememberedID = UUID(uuidString: value) }
        #if os(iOS)
        central = CBCentralManager(delegate: self, queue: .main, options: [
            CBCentralManagerOptionRestoreIdentifierKey: "org.lftvbt.collector.repone.central"
        ])
        #else
        central = CBCentralManager(delegate: self, queue: .main)
        #endif
    }
    func centralManager(_ central: CBCentralManager, willRestoreState dict: [String : Any]) {
        let restored = dict[CBCentralManagerRestoredStatePeripheralsKey] as? [CBPeripheral] ?? []
        guard let p = restored.first(where: { $0.identifier == rememberedID }) else { return }
        peripheral = p; p.delegate = self; connecting = true; ready = false
        connectionText = "Restoring RepOne connection"
        // Old summaries cannot be reconstructed after process death. Do not
        // attach them to a new evidence file or claim complete reference data.
        restorationPending = true
        continueRestoration()
    }
    private func continueRestoration() {
        guard restorationPending, let p = peripheral, central.state == .poweredOn else { return }
        restorationPending = false
        if p.state == .connected { p.discoverServices([service,CBUUID(string:"180F")]) }
        else if p.state == .disconnected { central.connect(p) }
    }
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state == .poweredOn {
            continueRestoration()
        } else if central.state != .unknown {
            evidence?.markFailure("Bluetooth unavailable")
            clear("Bluetooth unavailable")
        }
    }
    func scan() {
        guard central.state == .poweredOn, !connecting, !ready else { return }
        devices = []; found = [:]; scanning = true; connectionText = "Scanning for RepOne Tether"
        central.scanForPeripherals(withServices: [service], options: nil)
        let token = UUID(); generation = token
        Task { try? await Task.sleep(nanoseconds: 7_000_000_000)
            if generation == token && scanning { stopScan(); connectionText = devices.isEmpty ? "No RepOne found · pull cord once to wake" : "Choose RepOne Tether" }
        }
    }
    private func stopScan() { central.stopScan(); scanning = false }
    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        found[peripheral.identifier] = peripheral
        if !devices.contains(where: { $0.id == peripheral.identifier }) {
            devices.append(Device(id: peripheral.identifier, name: peripheral.name ?? "RepOne Tether"))
        }
    }
    func reconnect() {
        guard let id = rememberedID else { scan(); return }
        if let p = central.retrievePeripherals(withIdentifiers: [id]).first { found[id] = p; connectTo(id) }
        else { scan() }
    }
    func connectTo(_ id: UUID) {
        guard central.state == .poweredOn, !ready, !connecting, let p = found[id] else { return }
        stopScan(); peripheral = p; connecting = true; connectionText = "Connecting RepOne"
        p.delegate = self; central.connect(p)
        let token = UUID(); generation = token
        Task { try? await Task.sleep(nanoseconds: 12_000_000_000)
            if generation == token && connecting { disconnect(); connectionText = "RepOne connection timed out · wake tether and reconnect" }
        }
    }
    func disconnect() {
        if let p = peripheral { central.cancelPeripheralConnection(p) }
        evidence?.markFailure("RepOne disconnected during capture")
        clear("RepOne disconnected")
    }
    private func clear(_ message: String) {
        generation = UUID(); restorationPending = false; stopScan(); peripheral = nil; ready = false; connecting = false; battery = nil; connectionText = message
    }
    func centralManager(_ central: CBCentralManager, didConnect p: CBPeripheral) {
        guard p === peripheral else { return }
        p.discoverServices([service, CBUUID(string:"180F")])
    }
    func centralManager(_ central: CBCentralManager, didFailToConnect p: CBPeripheral, error: Error?) {
        guard p === peripheral else { return }; clear(error?.localizedDescription ?? "RepOne connection failed")
    }
    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral p: CBPeripheral, error: Error?) {
        guard p === peripheral else { return }
        evidence?.markFailure(error?.localizedDescription ?? "RepOne disconnected during capture")
        clear("RepOne disconnected")
    }
    func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        guard p === peripheral else { return }
        guard error == nil, let target = p.services?.first(where: { $0.uuid == service }) else { disconnect(); connectionText = "RepOne service missing"; return }
        p.discoverCharacteristics([summary], for: target)
        if let batteryService = p.services?.first(where: { $0.uuid == CBUUID(string:"180F") }) {
            p.discoverCharacteristics([CBUUID(string:"2A19")], for: batteryService)
        }
    }
    func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor svc: CBService, error: Error?) {
        guard p === peripheral else { return }
        if svc.uuid == service {
            guard error == nil, let c = svc.characteristics?.first(where: { $0.uuid == summary }), c.properties.contains(.notify) else {
                disconnect(); connectionText = "RepOne summary notifications unavailable"; return
            }
            if c.isNotifying { self.peripheral(p, didUpdateNotificationStateFor:c,error:nil) }
            else { p.setNotifyValue(true, for: c) }
        } else if let c = svc.characteristics?.first(where: { $0.uuid == CBUUID(string:"2A19") }), c.properties.contains(.read) {
            p.readValue(for: c)
        }
    }
    func peripheral(_ p: CBPeripheral, didUpdateNotificationStateFor c: CBCharacteristic, error: Error?) {
        guard p === peripheral, c.uuid == summary else { return }
        guard error == nil, c.isNotifying else { disconnect(); connectionText = "RepOne subscription failed"; return }
        ready = true; connecting = false; connectionText = "RepOne connected"
        rememberedID = p.identifier; UserDefaults.standard.set(p.identifier.uuidString, forKey: "repone-peripheral-v1")
    }
    func peripheral(_ p: CBPeripheral, didUpdateValueFor c: CBCharacteristic, error: Error?) {
        guard p === peripheral else { return }
        if c.uuid == summary {
            let clock = hostClocks()
            guard error == nil, let data = c.value else { evidence?.markFailure("RepOne notification error"); return }
            evidence?.accept(data, unix: clock.0, mono: clock.1)
            summaryCount = evidence?.count ?? summaryCount
        } else if c.uuid == CBUUID(string:"2A19"), let data = c.value, data.count == 1,
                  let value = data.first, value <= 100 { battery = Int(value) }
    }
    func begin(directory: URL, prefix: String, expected: Int?) throws {
        try requireV4(ready && evidence == nil && peripheral != nil, "RepOne unavailable")
        guard let p = peripheral else { throw V4Error.invalid("RepOne disconnected") }
        evidence = try RepOneEvidence(directory: directory, prefix: prefix, identifier: p.identifier.uuidString, expected: expected)
        summaryCount = 0
    }
    func finish() throws {
        let current = evidence; evidence = nil
        try current?.finish()
    }
}