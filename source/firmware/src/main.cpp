#include <Arduino.h>
#include <M5Unified.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <WiFi.h>
#include <atomic>
#include <algorithm>
#include <cmath>
#include <cstring>

// Initial data-collection firmware. Acquisition deliberately uses M5Unified's
// data-ready register path, not the BMI270 FIFO. Measured output rate is TBD.
namespace {
constexpr char kService[] = "137a4a00-42a6-44d6-987e-b310174d0001";
constexpr char kData[]    = "137a4a00-42a6-44d6-987e-b310174d0002";
constexpr char kControl[] = "137a4a00-42a6-44d6-987e-b310174d0003";
constexpr char kStatus[]  = "137a4a00-42a6-44d6-987e-b310174d0004";
constexpr char kCal[]     = "137a4a00-42a6-44d6-987e-b310174d0005";

constexpr uint32_t kPollMs = 5; // 200 Hz POLLING only; not sensor ODR or verified output
constexpr uint32_t kDimAfterMs = 7000;
constexpr uint32_t kUiPeriodMs = 250;
constexpr uint32_t kCalibrationTimeoutMs = 10000;
constexpr uint16_t kCalibrationFrames = 128;

enum Mode : uint8_t { READY = 0, RECORDING = 1, CALIBRATING = 2, ERROR = 3 };

// Wire format is little-endian on the ESP32-S3. Units are BMI270 register
// counts in the native CHIP axes; no filtering, offsets, or gravity subtraction.
struct __attribute__((packed)) Sample {
  uint32_t sequence;
  uint32_t host_read_us; // micros() immediately AFTER sensor register read, wraps
  int16_t axes[6];       // ax,ay,az,gx,gy,gz
};
struct __attribute__((packed)) Status {
  uint8_t protocol;
  uint8_t mode;
  uint16_t poll_target_hz;
  uint32_t next_sequence;
  uint32_t queue_drops;
  uint32_t notify_failures;
  uint32_t uptime_ms;
  uint16_t peer_mtu;
  uint8_t calibration_result;  // 0 none, 1 running, 2 success, 3 motion, 4 timeout
  uint8_t last_control;        // ASCII S, X, C (0 until first command)
  uint32_t calibration_attempts;
  uint32_t calibration_frames;
};
struct __attribute__((packed)) Calibration {
  uint8_t version;
  uint8_t valid;
  int16_t stationary_reference[6];
};
static_assert(sizeof(Sample) == 20 && sizeof(Status) == 32 && sizeof(Calibration) == 14,
              "BLE wire layout changed");

std::atomic<bool> connected{false};
std::atomic<bool> dataSubscribed{false};
std::atomic<uint16_t> peerMtu{23};
std::atomic<uint8_t> calibrationResult{0};
std::atomic<uint8_t> lastControl{0};
std::atomic<uint32_t> calibrationAttempts{0};
std::atomic<uint32_t> calibrationFrames{0};
std::atomic<bool> stopRequested{false};
std::atomic<char> remoteCommand{0};
std::atomic<Mode> mode{READY};
std::atomic<uint32_t> nextSequence{0};
std::atomic<uint32_t> queueDrops{0};
std::atomic<uint32_t> notifyFailures{0};
std::atomic<bool> calDone{false};
std::atomic<bool> calFailed{false};

QueueHandle_t sampleQueue = nullptr;
NimBLECharacteristic *dataCharacteristic = nullptr;
NimBLECharacteristic *statusCharacteristic = nullptr;
NimBLECharacteristic *calCharacteristic = nullptr;
Calibration calibration = {1, 0, {}};
bool displayOn = true;
int cachedBattery = -1;
bool beepActive = false;
uint32_t beepEndsAt = 0;
uint32_t screenLastTouched = 0;
uint32_t calStartedAt = 0;

void publishCalibration() {
  calCharacteristic->setValue(reinterpret_cast<const uint8_t*>(&calibration),
                              sizeof(calibration));
}

void sound(uint16_t frequency) {
  // The speaker is disabled between tones. Keep volume low on battery.
  if (beepActive) M5.Speaker.end();
  if (M5.Speaker.begin()) {
    M5.Speaker.setVolume(40);
    M5.Speaker.tone(frequency, 80);
    beepActive = true;
    beepEndsAt = millis() + 150;
  }
}

void wakeDisplay() {
  screenLastTouched = millis();
  if (!displayOn) {
    M5.Display.setBrightness(70);
    displayOn = true;
  }
}

class ServerCallbacks final : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer* server, NimBLEConnInfo& info) override {
    peerMtu.store(server->getPeerMTU(info.getConnHandle()));
    connected.store(true);
  }
  void onMTUChange(uint16_t mtu, NimBLEConnInfo&) override {
    peerMtu.store(mtu);
  }
  void onDisconnect(NimBLEServer*, NimBLEConnInfo&, int) override {
    connected.store(false);
    dataSubscribed.store(false);
    peerMtu.store(23);
    stopRequested.store(true); // never pretend a disconnected session is intact
    NimBLEDevice::startAdvertising();
  }
};
class DataCallbacks final : public NimBLECharacteristicCallbacks {
  void onSubscribe(NimBLECharacteristic*, NimBLEConnInfo&, uint16_t subValue) override {
    dataSubscribed.store((subValue & 0x01u) != 0);
  }
};
class ControlCallbacks final : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* characteristic, NimBLEConnInfo&) override {
    const auto value = characteristic->getValue();
    if (value.size() == 1) {
      const char cmd = static_cast<char>(value[0]);
      if (cmd == 'S' || cmd == 'X' || cmd == 'C') {
        lastControl.store(static_cast<uint8_t>(cmd));
        remoteCommand.store(cmd);
      }
    }
  }
};
ServerCallbacks serverCallbacks;
DataCallbacks dataCallbacks;
ControlCallbacks controlCallbacks;

void setupBle() {
  NimBLEDevice::init("OpenVBT-S3");
  NimBLEDevice::setMTU(185);
  auto *server = NimBLEDevice::createServer();
  server->setCallbacks(&serverCallbacks, false);
  auto *service = server->createService(kService);
  dataCharacteristic = service->createCharacteristic(kData, NIMBLE_PROPERTY::NOTIFY);
  dataCharacteristic->setCallbacks(&dataCallbacks);
  auto *control = service->createCharacteristic(kControl,
       NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
  control->setCallbacks(&controlCallbacks);
  statusCharacteristic = service->createCharacteristic(kStatus,
       NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY);
  calCharacteristic = service->createCharacteristic(kCal, NIMBLE_PROPERTY::READ);
  publishCalibration();
  server->start();
  auto *advertising = NimBLEDevice::getAdvertising();
  advertising->addServiceUUID(kService);
  advertising->start();
}

void startRecording() {
  if (!connected.load() || !dataSubscribed.load() || mode.load() != READY) {
    sound(220);
    return;
  }
  xQueueReset(sampleQueue);
  queueDrops.store(0);
  notifyFailures.store(0);
  nextSequence.store(0);
  wakeDisplay();
  sound(1100);
  delay(180); // avoid recording speaker vibration/noise as motion
  M5.Speaker.end();
  beepActive = false;
  if (!connected.load()) return;
  mode.store(RECORDING);
}
void stopRecording() {
  if (mode.load() != RECORDING) return;
  mode.store(READY);
  wakeDisplay();
  sound(580);
}
void beginCalibration() {
  if (mode.load() != READY) return;
  wakeDisplay();
  sound(770);
  delay(180); // begin stationary window after the confirmation tone
  M5.Speaker.end();
  beepActive = false;
  calStartedAt = millis();
  calibrationAttempts.fetch_add(1);
  calibrationFrames.store(0);
  calibrationResult.store(1);
  mode.store(CALIBRATING);
}

void acquisitionTask(void*) {
  double sums[6] = {};
  double squares[6] = {};
  uint16_t calCount = 0;
  bool accumulating = false;
  TickType_t next = xTaskGetTickCount();

  while (true) {
    const Mode state = mode.load();
    if (state == READY || state == ERROR) {
      accumulating = false;
      vTaskDelay(pdMS_TO_TICKS(30));
      next = xTaskGetTickCount();
      continue;
    }
    if (state == CALIBRATING && !accumulating) {
      memset(sums, 0, sizeof(sums));
      memset(squares, 0, sizeof(squares));
      calCount = 0;
      accumulating = true;
    }
    const auto fresh = M5.Imu.update();
    const auto mask = m5::IMU_Class::sensor_mask_accel | m5::IMU_Class::sensor_mask_gyro;
    if ((fresh & mask) == mask) {
      Sample sample{};
      sample.host_read_us = micros();
      for (int i = 0; i < 6; ++i) sample.axes[i] = M5.Imu.getRawData(i);

      if (state == RECORDING) {
        sample.sequence = nextSequence.fetch_add(1);
        if (xQueueSend(sampleQueue, &sample, 0) != pdTRUE)
          queueDrops.fetch_add(1);
      } else if (state == CALIBRATING) {
        for (int i = 0; i < 6; ++i) {
          sums[i] += sample.axes[i];
          squares[i] += double(sample.axes[i]) * sample.axes[i];
        }
        calibrationFrames.store(++calCount);
        if (calCount >= kCalibrationFrames) {
          bool still = true;
          Calibration candidate = {1, 1, {}};
          for (int i = 0; i < 6; ++i) {
            const double mean = sums[i] / calCount;
            const double variance = fmax(0.0, squares[i] / calCount - mean * mean);
            const double limit = i < 3 ? 120.0 : 35.0; // raw-count stability gate
            if (sqrt(variance) > limit) still = false;
            candidate.stationary_reference[i] = int16_t(lround(mean));
          }
          if (still) {
            calibration = candidate; // only written while NOT recording
            Preferences prefs;
            if (prefs.begin("openvbt", false)) {
              prefs.putBytes("cal_v1", &calibration, sizeof(calibration));
              prefs.end();
            }
            calibrationResult.store(2);
            calDone.store(true);
          } else {
            calibrationResult.store(3);
            calFailed.store(true);
          }
          mode.store(READY);
          accumulating = false;
        }
      }
    }
    vTaskDelayUntil(&next, pdMS_TO_TICKS(kPollMs));
  }
}

void notifyTask(void*) {
  // Keep the 20-byte raw sample format but send multiple samples per GATT
  // notification. Negotiated MTU determines the safe maximum payload.
  // Batching drastically reduces BLE stack overhead at high sample rates.
  Sample batch[8]{};
  while (true) {
    if (xQueueReceive(sampleQueue, &batch[0], pdMS_TO_TICKS(30)) != pdTRUE)
      continue;
    const uint16_t mtu = peerMtu.load();
    const uint8_t capacity = uint8_t(std::min<unsigned>(8,
       std::max<unsigned>(1, (mtu > 3 ? (mtu - 3) : 20) / sizeof(Sample))));
    uint8_t count = 1;
    const uint32_t startedAt = millis();
    while (count < capacity && millis() - startedAt < 40) {
      const uint32_t remaining = 40 - (millis() - startedAt);
      if (xQueueReceive(sampleQueue, &batch[count],
                        pdMS_TO_TICKS(remaining)) == pdTRUE) {
        ++count;
      } else {
        break;
      }
    }
    if (!connected.load() || !dataSubscribed.load()) {
      notifyFailures.fetch_add(1);
      continue;
    }
    bool sent = false;
    for (int attempt = 0; attempt < 4; ++attempt) {
      if (dataCharacteristic->notify(reinterpret_cast<const uint8_t*>(batch),
                                     count * sizeof(Sample))) {
        sent = true;
        break;
      }
      vTaskDelay(pdMS_TO_TICKS(8));
      if (!connected.load()) break;
    }
    if (!sent) notifyFailures.fetch_add(1);
  }
}

void publishStatus() {
  const Status s{2, static_cast<uint8_t>(mode.load()), uint16_t(1000 / kPollMs),
                 nextSequence.load(), queueDrops.load(), notifyFailures.load(), millis(),
                 peerMtu.load(), calibrationResult.load(), lastControl.load(),
                 calibrationAttempts.load(), calibrationFrames.load()};
  statusCharacteristic->setValue(reinterpret_cast<const uint8_t*>(&s), sizeof(s));
  if (connected.load()) statusCharacteristic->notify();
}

void drawUi() {
  if (!displayOn) return;
  M5.Display.fillScreen(0x0000);
  M5.Display.setTextColor(0x7BFF);
  M5.Display.setTextSize(2);
  M5.Display.setCursor(9, 7);
  M5.Display.print("OpenVBT");
  M5.Display.setTextColor(0xFFFF);
  M5.Display.setCursor(9, 36);
  const auto s = mode.load();
  M5.Display.print(s == RECORDING ? "RECORDING" :
                   s == CALIBRATING ? "ZEROING" : s == ERROR ? "IMU ERROR" : "READY");
  M5.Display.setTextSize(1);
  M5.Display.setCursor(9, 71);
  M5.Display.printf("BLE: %s   BAT: %d%%", connected.load() ? "LINK" : "WAIT",
                    cachedBattery);
  M5.Display.setCursor(9, 87);
  M5.Display.printf("RAW seq: %lu  drops: %lu",
                    (unsigned long)nextSequence.load(),
                    (unsigned long)queueDrops.load());
  M5.Display.setCursor(9, 100);
  M5.Display.printf("Zero ref: %s", calibration.valid ? "saved" : "none");
  M5.Display.setCursor(9, 119);
  M5.Display.print("A: Start/Stop    B: Zero");
}

} // namespace

void setup() {
  Serial.begin(115200);
  auto config = M5.config();
  M5.begin(config);
  M5.Display.setRotation(3);
  M5.Display.setBrightness(70);
  M5.Mic.end();
  M5.Speaker.end();
  M5.Power.setExtOutput(false);
  cachedBattery = M5.Power.getBatteryLevel();
  WiFi.mode(WIFI_OFF); // Leave BLE controller enabled; no Wi-Fi association.
  // M5Unified auto-calibration affects converted values; NEVER modify raw readings.
  M5.Imu.setCalibration(0, 0, 0);

  Preferences prefs;
  if (prefs.begin("openvbt", true)) {
    if (prefs.getBytesLength("cal_v1") == sizeof(calibration)) {
      prefs.getBytes("cal_v1", &calibration, sizeof(calibration));
    }
    prefs.end();
  }

  sampleQueue = xQueueCreate(256, sizeof(Sample));
  if (!sampleQueue || !M5.Imu.isEnabled()) mode.store(ERROR);
  setupBle();
  if (mode.load() != ERROR) {
    xTaskCreatePinnedToCore(acquisitionTask, "imu-raw", 8192, nullptr, 4, nullptr, 1);
    xTaskCreatePinnedToCore(notifyTask, "ble-notify", 4096, nullptr, 2, nullptr, 0);
  }
  screenLastTouched = millis();
  drawUi();
}

void loop() {
  M5.update();
  if (stopRequested.exchange(false)) stopRecording();
  const char command = remoteCommand.exchange(0);

  const bool a = M5.BtnA.wasClicked();
  const bool b = M5.BtnB.wasClicked();
  if ((a || b) && !displayOn) {
    wakeDisplay(); // first click wakes ONLY; avoids accidental recording
  } else {
    if (a || command == 'S') {
      if (mode.load() == RECORDING) stopRecording();
      else startRecording();
    }
    if (command == 'X') stopRecording();
    if (b || command == 'C') beginCalibration();
    if (a || b) wakeDisplay();
  }

  // Take time after commands that update calStartedAt or screenLastTouched.
  // Capturing it earlier causes unsigned underflow and instant timeouts.
  const uint32_t now = millis();
  if (mode.load() == CALIBRATING &&
      now - calStartedAt > kCalibrationTimeoutMs) {
    mode.store(READY);
    calibrationResult.store(4);
    calFailed.store(true);
  }
  if (calDone.exchange(false)) { publishCalibration(); sound(1260); wakeDisplay(); }
  if (calFailed.exchange(false)) { sound(250); wakeDisplay(); }
  if (beepActive && (int32_t)(now - beepEndsAt) >= 0) {
    M5.Speaker.end();
    beepActive = false;
  }
  if (displayOn && now - screenLastTouched >= kDimAfterMs) {
    M5.Display.setBrightness(0);
    displayOn = false;
  }
  // Avoid polling the shared I2C power IC during sensor recording/zeroing.
  static uint32_t lastBattery = 0;
  if (mode.load() == READY && now - lastBattery > 10000) {
    cachedBattery = M5.Power.getBatteryLevel();
    lastBattery = now;
  }
  static uint32_t lastUi = 0, lastStatus = 0;
  if (now - lastStatus >= 1000) { publishStatus(); lastStatus = now; }
  if (displayOn && now - lastUi >= kUiPeriodMs) { drawUi(); lastUi = now; }
  delay(10);
}