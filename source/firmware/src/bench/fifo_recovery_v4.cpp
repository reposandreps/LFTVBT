#include <Arduino.h>
#include <M5Unified.h>
#include <NimBLEDevice.h>
#include <WiFi.h>
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <atomic>
#include <algorithm>
#include <cstring>
#include "data/bmi270_fifo.hpp"
#include "data/fifo_recovery_cache.hpp"
#include "ui/capture_status_v4.hpp"
#include "ui/raw_collector_display.hpp"
#include "data/capture_session_v4.hpp"
#include <esp_mac.h>

// EXPERIMENTAL, PSRAM-only v4 sender. Separate build target; v3 is untouched.
// Source offsets identify immutable FIFO bytes irrespective of ATT MTU.
// No flash logging, rep processing or alternate IMU polling.
namespace {
constexpr char SERVICE[]="137a4b00-42a6-44d6-987e-b310174d0001";
constexpr char DATA[]   ="137a4b00-42a6-44d6-987e-b310174d0002";
constexpr char CONTROL[]="137a4b00-42a6-44d6-987e-b310174d0003";
constexpr char STATUS[] ="137a4b00-42a6-44d6-987e-b310174d0004";
constexpr char CAL_CAPS[]="137a4b00-42a6-44d6-987e-b310174d0005";
constexpr unsigned kMaxPayload = 480;
constexpr unsigned kLockTimeoutMs = 10;
constexpr unsigned kNotifyBudgetMs = 250;
#ifndef VBT_FIFO_ODR_CODE
#define VBT_FIFO_ODR_CODE 0x0B
#endif

// Packet = session, raw-byte offset, FIFO block start, immutable read
// anchor, payload bytes. Replays retain the SAME offsets and anchor.
// v3 parsers reject protocol 4 based on the versioned STATUS record.
struct __attribute__((packed)) DataV4 {
  uint64_t session, offset, block_start;
  uint32_t fifo_end_us, sensor_tick24, sensor_start_us, sensor_end_us;
  uint16_t length;
};
struct __attribute__((packed)) StatusV4 {
  uint8_t protocol, mode; // 0 ready,1 recording,2 draining,3 error,4 lost,5 done
  uint16_t odr_hz;
  uint64_t session, oldest, produced, acknowledged;
  uint32_t raw_crc32, dropped_bytes, bus_errors, notify_errors, replay_bytes;
  uint32_t command_errors;
  uint16_t peer_mtu, retained_records;
};
// Separate read-only, optional metadata characteristic. Do not append to
// 13-byte FIFO records, the 64-byte v4 STATUS, or the ACK/replay contract.
struct __attribute__((packed)) TemperatureV4 {
  uint8_t version,flags;
  uint16_t reserved;
  uint64_t session;
  int16_t before_raw,after_raw;
};
static_assert(sizeof(TemperatureV4)==16,"temperature metadata size changed");
struct ControlMsg {
  char code;
  uint16_t from_handle;
  uint32_t from_link_generation;
  uint64_t session, offset;
};
static_assert(sizeof(DataV4)==42 && sizeof(StatusV4)==64,
              "v4 wire layout changed");

vbt::Bmi270Fifo fifo;
vbt::FifoRecoveryCache cache;
SemaphoreHandle_t cacheMutex=nullptr;
// Serializes idle-only peripheral work and the START boundary, not BLE sends.
SemaphoreHandle_t sensorBoundary=nullptr;
QueueHandle_t controlQueue=nullptr;
NimBLECharacteristic *dataChar=nullptr, *statusChar=nullptr;
// Independent, optional BLE Battery Service. Nothing about raw v4 DATA,
// STATUS (still 64 bytes), session, replay or ACK changes here.
NimBLECharacteristic *batteryChar=nullptr,*temperatureChar=nullptr;
// Only sensorTask reads BMI270 die temperature. The GATT thread sees atomics.
constexpr int32_t kNoTemperature=INT16_MIN;
std::atomic<int32_t> temperatureIdle{kNoTemperature},
                     temperatureBefore{kNoTemperature},temperatureAfter{kNoTemperature};
std::atomic<int> cachedBatteryPercent{-1};
std::atomic<bool> cachedCharging{false}; // PMIC charger status, not voltage inference.
std::atomic<bool> sensorReady{false};
std::atomic<bool> calibrationAccepted{false};
vbt::CaptureBusErrors sessionBusErrors;
char deviceId[7]="------";
char deviceName[16]="LFTVBT-------";
M5Canvas lcd(&M5.Display);
bool lcdReady=false;
uint32_t bootMs=0;
constexpr uint8_t kCueConnect=1,kCueDisconnect=2,kCueStart=4,kCueStop=8;
std::atomic<uint8_t> audioCues{0};
// Speaker enable/disable touches ES8311 and M5PM1 via I2C. Only do so
// before capture while sensorBoundary is held; playback is asynchronous.
bool audioReady=false;
uint32_t audioLastMs=0;
void refreshBatteryIfIdle(bool firstRead=false);
void prepareAudio() {
  if(audioReady)return;
  audioReady=M5.Speaker.begin();
  if(audioReady)M5.Speaker.setVolume(64);
  else { M5.Speaker.end();Serial.println("V4_AUDIO_UNAVAILABLE"); }
}
void serviceAudio(uint8_t current) {
  uint8_t cues=audioCues.exchange(0);
  if(cues) {
    if(!audioReady && (current==0||current==5))prepareAudio();
    if(audioReady) {
      const float hz=(cues&kCueStop)?740:(cues&kCueStart)?1050:(cues&kCueDisconnect)?430:880;
      M5.Speaker.tone(hz,75,0,true);
      audioLastMs=millis();
    }
  }
  if(audioReady && (current==0||current==5) && !M5.Speaker.isPlaying() &&
     uint32_t(millis()-audioLastMs)>=250) {
    M5.Speaker.end();audioReady=false;
  }
}
uint32_t lastBatteryReadMs=0, lastChargeReadMs=0;
std::atomic<uint16_t> handle{BLE_HS_CONN_HANDLE_NONE},peerMtu{23};
std::atomic<bool> connected{false},subscribed{false},recording{false};
std::atomic<bool> calibrationSession{false};
std::atomic<bool> stopRequested{false},sendEnabled{false};
std::atomic<uint8_t> mode{0};
std::atomic<uint32_t> epoch{0},cursorRevision{0},linkGeneration{0};
std::atomic<uint64_t> sendCursor{0},highestSentEnd{0};
std::atomic<uint32_t> notifyErrors{0},replayedBytes{0},commandDrops{0},sourceDroppedBytes{0};

bool lockCache() {
  return xSemaphoreTake(cacheMutex,pdMS_TO_TICKS(kLockTimeoutMs))==pdTRUE;
}
void unlockCache(){xSemaphoreGive(cacheMutex);}
uint64_t randomSession(){
  uint64_t n=(uint64_t(esp_random())<<32) | esp_random();
  return n ? n : 1;
}
// Same single active collector policy as the proven v4 baseline.
// Device ID distinguishes nearby M5s. No pairing, address pinning, or
// authentication: permit ordinary reconnects, including private addresses.
class ServerCb final : public NimBLEServerCallbacks {
 void onConnect(NimBLEServer* s,NimBLEConnInfo& info) override {
  if(handle.load()!=BLE_HS_CONN_HANDLE_NONE) {
    s->disconnect(info.getConnHandle());
    return;
  }
  linkGeneration.fetch_add(1);
  handle.store(info.getConnHandle());
  subscribed.store(false);
  peerMtu.store(s->getPeerMTU(info.getConnHandle()));
  sendEnabled.store(false);cursorRevision.fetch_add(1);
  connected.store(true);audioCues.fetch_or(kCueConnect);
 }
 void onMTUChange(uint16_t mtu,NimBLEConnInfo& info) override {
  if(handle.load()==info.getConnHandle())peerMtu.store(mtu);
 }
 void onDisconnect(NimBLEServer*,NimBLEConnInfo& info,int) override {
  if(handle.load()==info.getConnHandle()) {
    sendEnabled.store(false);cursorRevision.fetch_add(1);
    linkGeneration.fetch_add(1);
    if(connected.exchange(false))audioCues.fetch_or(kCueDisconnect);
    subscribed.store(false);
    handle.store(BLE_HS_CONN_HANDLE_NONE);peerMtu.store(23);
    // Retain recording, PSRAM and session for explicit same-session resume.
  }
  if(handle.load()==BLE_HS_CONN_HANDLE_NONE)NimBLEDevice::startAdvertising();
 }
};
class DataCb final : public NimBLECharacteristicCallbacks {
 void onSubscribe(NimBLECharacteristic*,NimBLEConnInfo& info,uint16_t flags) override {
  if(info.getConnHandle()==handle.load()) {
    subscribed.store((flags&1u)!=0);
    if(!(flags&1u)) {
      sendEnabled.store(false);cursorRevision.fetch_add(1);
    }
  }
 }
};
class ControlCb final : public NimBLECharacteristicCallbacks {
 void onWrite(NimBLECharacteristic* chr,NimBLEConnInfo& info) override {
  if(info.getConnHandle()!=handle.load()||!connected.load())return;
  auto v=chr->getValue();
  ControlMsg msg{};
  msg.from_handle=info.getConnHandle();
  msg.from_link_generation=linkGeneration.load();
  if(v.size()==1 && (v[0]=='S'||v[0]=='C'||v[0]=='X')) msg.code=char(v[0]);
  else if(v.size()==17 && (v[0]=='A'||v[0]=='R'||v[0]=='D'||v[0]=='Q')) {
    msg.code=char(v[0]);
    std::memcpy(&msg.session,v.data()+1,8);
    std::memcpy(&msg.offset,v.data()+9,8);
  } else {commandDrops.fetch_add(1);return;}
  if(xQueueSend(controlQueue,&msg,0)!=pdTRUE)commandDrops.fetch_add(1);
 }
};
ServerCb serverCb;
DataCb dataCb;
ControlCb controlCb;

struct Gate {uint32_t epoch;bool enabled;};
void onRawRead(void* context,const uint8_t* bytes,uint16_t n,
               const vbt::Bmi270Fifo::ReadAnchor& anchor) {
 const auto& gate=*static_cast<const Gate*>(context);
 if(!gate.enabled || !recording.load() || epoch.load()!=gate.epoch)return;
 if(!lockCache()) {
   sourceDroppedBytes.fetch_add(n);recording.store(false);mode.store(4);
   return;
 }
 if(epoch.load()==gate.epoch && recording.load()) {
   vbt::FifoRecoveryCache::Anchor timestamp{};
   timestamp.fifo_read_end_us=anchor.fifo_read_end_us;
   timestamp.sensor_tick24=anchor.sensor_tick24;
   timestamp.sensor_read_start_us=anchor.sensor_read_start_us;
   timestamp.sensor_read_end_us=anchor.sensor_read_end_us;
   if(!cache.append(bytes,n,timestamp)) {
     recording.store(false);mode.store(4); // irreversible overflow verdict
   }
 }
 unlockCache();
}
void sensorTask(void*) {
 if(!fifo.begin(VBT_FIFO_ODR_CODE)) {
   mode.store(3);Serial.println("V4_FIFO_DRIVER_INIT_FAILED");
   vTaskDelete(nullptr);return;
 }
 // The BMI270 register read belongs to this task alone, never another
 // I2C client or a BLE callback, and never while raw data is capturing.
 int16_t temp=0;
 if(fifo.readTemperatureRaw(temp))temperatureIdle.store(temp);
 uint32_t lastIdleTempMs=millis();
 sensorReady.store(true);
 while(true) {
   xSemaphoreTake(sensorBoundary,portMAX_DELAY);
   // Drain the 800 Hz FIFO while idle to avoid stale pre-start frames.
   // Idle IMU suspend needs separate wake/flush timing qualification.
   Gate gate{epoch.load(),recording.load()};
   const uint32_t errorsBefore=fifo.busErrors();
   fifo.drainRaw(onRawRead,&gate);
   sessionBusErrors.recordDrain(gate.enabled,errorsBefore,fifo.busErrors());
   // STOP completes at the end of an entire I2C read, never mid-record.
   if(stopRequested.exchange(false)) {
     recording.store(false);
     if(mode.load()==1) {
       mode.store(2);
       audioCues.fetch_or(kCueStop);
     }
     // STOP now owns a complete last FIFO read; take one post-trial die
     // temperature reading before allowing the receiver to finalize.
     temperatureAfter.store(fifo.readTemperatureRaw(temp) ? temp : kNoTemperature);
   }
   const uint8_t current=mode.load();
   if((current==0 || current==5) && uint32_t(millis()-lastIdleTempMs)>=5000) {
     // Idle-only cache sampled at most every 5s. START copies this latest
     // reading: there are NO temperature transactions during continuous FIFO.
     lastIdleTempMs=millis();
     temperatureIdle.store(fifo.readTemperatureRaw(temp) ? temp : kNoTemperature);
   }
   refreshBatteryIfIdle();
   serviceAudio(current);
   xSemaphoreGive(sensorBoundary);
   vTaskDelay(pdMS_TO_TICKS(30));
 }
}

void bleTask(void*) {
 uint8_t bytes[kMaxPayload]{};
 uint8_t packet[sizeof(DataV4)+kMaxPayload]{};
 while(true) {
   if(!connected.load()||!subscribed.load()||!sendEnabled.load()) {
     vTaskDelay(pdMS_TO_TICKS(6));continue;
   }
   const uint16_t mtu=peerMtu.load(), h=handle.load();
   if(h==BLE_HS_CONN_HANDLE_NONE || mtu<=sizeof(DataV4)+3) {
     // Too-small MTU never causes unacknowledged FIFO bytes to be skipped.
     vTaskDelay(pdMS_TO_TICKS(30));continue;
   }
   const unsigned limit=std::min<unsigned>(kMaxPayload,mtu-3-sizeof(DataV4));
   // Read the revision before AND after the cursor. If RESUME or START
   // moved the cursor between them, never send a stale byte offset as if
   // it came from the new epoch. The control path also disables sends
   // throughout the revision/cursor mutation.
   const uint32_t revisionBefore=cursorRevision.load();
   uint64_t start=sendCursor.load();
   const uint32_t revision=cursorRevision.load();
   if(revisionBefore!=revision)continue;
   vbt::FifoRecoveryCache::Fragment frag{};
   vbt::FifoRecoveryCache::Snapshot state{};
   bool found=false;
   if(lockCache()) {
     state=cache.snapshot();
     if(start>=state.oldest && start<state.produced && !state.overflow)
       found=cache.read(state.session,start,limit,bytes,frag);
     unlockCache();
   }
   if(!found) {
     // The host may ACK an offset newer than our current send cursor
     // (for example after a reconnect). ACKed records are no longer held.
     if(start<state.oldest && cursorRevision.load()==revision) {
       uint64_t expected=start;
       sendCursor.compare_exchange_strong(expected,state.oldest);
     }
     vTaskDelay(pdMS_TO_TICKS(5));continue;
   }
   const DataV4 header{state.session,frag.start,frag.record_start,
     frag.anchor.fifo_read_end_us,frag.anchor.sensor_tick24,
     frag.anchor.sensor_read_start_us,frag.anchor.sensor_read_end_us,frag.length};
   std::memcpy(packet,&header,sizeof(header));
   std::memcpy(packet+sizeof(header),bytes,frag.length);
   bool accepted=false;
   const uint32_t began=millis();
   unsigned delayMs=6;
   while(connected.load()&&subscribed.load()&&sendEnabled.load()&&
         handle.load()==h && cursorRevision.load()==revision &&
         uint32_t(millis()-began)<kNotifyBudgetMs) {
     if(dataChar->notify(packet,sizeof(header)+frag.length,h)) {
       accepted=true;break;
     }
     vTaskDelay(pdMS_TO_TICKS(delayMs));
     delayMs=std::min<unsigned>(40,delayMs*2);
   }
   if(accepted) {
     if(start<highestSentEnd.load())replayedBytes.fetch_add(frag.length);
     const uint64_t end=start+frag.length;
     auto highest=highestSentEnd.load();
     while(highest<end&&!highestSentEnd.compare_exchange_weak(highest,end)){}
     // RESUME or disconnect can supersede an in-flight packet. The receiver
     // uses its immutable source offset to deduplicate it if delivered.
     if(cursorRevision.load()==revision){
       uint64_t expected=start;
       sendCursor.compare_exchange_strong(expected,end);
     }
   } else if(cursorRevision.load()==revision) {
     notifyErrors.fetch_add(1);
     sendEnabled.store(false); // await explicit RESUME; original data retained
   }
 }
}
// Read-only status projection in Arduino's loop task. Do not draw in BLE
// callbacks or sensor task; no FIFO lock, IMU polling, delays or BLE writes.
void renderCaptureScreen() {
 const uint32_t now=millis();
 const uint8_t currentMode=mode.load();
 const bool hasLink=connected.load(),calibrating=calibrationSession.load(),
            accepted=calibrationAccepted.load();
 const bool active=currentMode==1;
 const bool booting=!active && currentMode==0 && uint32_t(now-bootMs)<750;
 const int battery=cachedBatteryPercent.load();
 const bool charging=(currentMode==0||currentMode==5)&&cachedCharging.load();
 static uint8_t shownMode=255, shownBrightness=255;
 static bool shownLink=false,shownCal=false,shownAccepted=false,shownCharging=false,shownBoot=false;
 static int shownBattery=-2;
 static uint32_t lastWake=now,calStart=now,lastDraw=0;
 static bool buttonDown=false;
 // M5Unified's pinned StickS3 mapping: front A=GPIO11 active low,
 // B=GPIO12. Do not call M5.update() (can poll the PMIC power key).
 const bool pressed=digitalRead(11)==LOW;
 const bool changed=shownMode!=currentMode||shownLink!=hasLink||
     shownCal!=calibrating||shownAccepted!=accepted||shownCharging!=charging;
 if(changed||(!buttonDown&&pressed)||active)lastWake=now;
 buttonDown=pressed;
 if(currentMode==1 && shownMode!=1)calStart=now;
 const auto brightness=vbt::collectorBrightness(now-lastWake,active,booting);
 const bool redraw=changed||shownBattery!=battery||shownBrightness!=brightness||
     shownBoot!=booting||(brightness&&booting&&now-lastDraw>=30)||
     (brightness&&charging&&now-lastDraw>=260)||(active&&calibrating&&now-lastDraw>=760);
 if(!redraw)return;
 shownMode=currentMode;shownLink=hasLink;shownCal=calibrating;shownAccepted=accepted;
 shownCharging=charging;shownBattery=battery;shownBoot=booting;
 if(shownBrightness!=brightness)M5.Display.setBrightness(brightness);
 shownBrightness=brightness;
 if(!brightness)return;
 lastDraw=now;
 if(lcdReady) {
   vbt::drawCollectorFrame(lcd,currentMode,hasLink,calibrating,accepted,battery,
     charging,deviceId,fifo.odrHz(),booting,now-bootMs,now-calStart,now);
   lcd.pushSprite(0,0);
 } else {
   vbt::drawCollectorFrame(M5.Display,currentMode,hasLink,calibrating,accepted,
     battery,charging,deviceId,fifo.odrHz(),booting,now-bootMs,now-calStart,now);
 }
}
void updateStatus(){
 vbt::FifoRecoveryCache::Snapshot state{};
 if(!lockCache())return;
 state=cache.snapshot();
 unlockCache();
 const StatusV4 status{4,mode.load(),fifo.odrHz(),state.session,
   state.oldest,state.produced,state.acknowledged,state.crc32,
   state.dropped_bytes+sourceDroppedBytes.load(),sessionBusErrors.count(),
   notifyErrors.load(),replayedBytes.load(),commandDrops.load(),
   peerMtu.load(),uint16_t(state.records_used)};
 statusChar->setValue(reinterpret_cast<const uint8_t*>(&status),sizeof(status));
 if(temperatureChar && status.mode!=1) {
   const int32_t before=temperatureBefore.load(),after=temperatureAfter.load();
   const TemperatureV4 snap{1,uint8_t((before!=kNoTemperature?1:0)|
                                (after!=kNoTemperature?2:0)),0,
                            status.session,
                            int16_t(before),int16_t(after)};
   temperatureChar->setValue(reinterpret_cast<const uint8_t*>(&snap),sizeof(snap));
 }
}
void handleControl(const ControlMsg& m){
 // Reject commands queued by an old peer/connection; the session itself
 // is preserved through a disconnect, but its former control authority is not.
 if(!connected.load() || m.from_handle!=handle.load() ||
    m.from_link_generation!=linkGeneration.load())return;
 if(m.code=='S' || m.code=='C') {
   if(!connected.load()||!subscribed.load()||!sensorReady.load()||
       !(mode.load()==0 || mode.load()==5))return;
   if(xSemaphoreTake(sensorBoundary,pdMS_TO_TICKS(100))!=pdTRUE) {
     commandDrops.fetch_add(1);return;
   }
   // Revalidate the link after the idle bus boundary; no stale START.
   if(!connected.load()||m.from_handle!=handle.load()||
      m.from_link_generation!=linkGeneration.load()||!subscribed.load()||
      !(mode.load()==0||mode.load()==5)) {xSemaphoreGive(sensorBoundary);return;}
   prepareAudio(); // codec/PMIC I2C only while idle, before recording
   if(!connected.load()||m.from_handle!=handle.load()||
      m.from_link_generation!=linkGeneration.load()||!subscribed.load()) {
     xSemaphoreGive(sensorBoundary);return;
   }
   sendEnabled.store(false);cursorRevision.fetch_add(1);
   recording.store(false);
   epoch.fetch_add(1);
   if(!lockCache()) {
     mode.store(3); // fail visibly, never leave half-reset START
     xSemaphoreGive(sensorBoundary);return;
   }
   uint64_t next=randomSession();
   cache.start(next);
   unlockCache();
   sessionBusErrors.clear();
   notifyErrors.store(0);replayedBytes.store(0);sourceDroppedBytes.store(0);
   commandDrops.store(0);
   sendCursor.store(0);highestSentEnd.store(0);
   sendEnabled.store(false);cursorRevision.fetch_add(1);
   stopRequested.store(false);
   temperatureBefore.store(temperatureIdle.load());
   temperatureAfter.store(kNoTemperature);
   calibrationSession.store(m.code=='C');
   calibrationAccepted.store(false);
   recording.store(true);mode.store(1);
   audioCues.fetch_or(kCueStart);
   xSemaphoreGive(sensorBoundary);
   Serial.printf("V4_CAPTURE_STARTED sid=%llx\n",(unsigned long long)next);
 } else if(m.code=='X') {
   if(mode.load()==1)stopRequested.store(true);
 } else if(m.code=='A') {
   if(!lockCache())return;
   const bool valid=cache.acknowledge(m.session,m.offset);
   const auto state=cache.snapshot();
   unlockCache();
   if(!valid) {commandDrops.fetch_add(1);return;}
   if(mode.load()==2 && state.acknowledged==state.produced)
     mode.store(5); // host must still compare final CRC before reporting pass
 } else if(m.code=='D') {
   // Explicit terminal-invalid discard only; never recoverable STOPPED.
   if(mode.load()!=4)return;
   if(xSemaphoreTake(sensorBoundary,pdMS_TO_TICKS(100))!=pdTRUE)return;
   if(!connected.load()||m.from_handle!=handle.load()||
      m.from_link_generation!=linkGeneration.load()||mode.load()!=4||!lockCache()) {
     xSemaphoreGive(sensorBoundary);return;
   }
   const auto state=cache.snapshot();
   if(!vbt::canDiscardInvalid(mode.load(),state,m.session,m.offset,sourceDroppedBytes.load())) {
     unlockCache();xSemaphoreGive(sensorBoundary);commandDrops.fetch_add(1);return;
   }
   sendEnabled.store(false);cursorRevision.fetch_add(1);recording.store(false);
   epoch.fetch_add(1);cache.clear();unlockCache();
   sessionBusErrors.clear();
   notifyErrors.store(0);replayedBytes.store(0);sourceDroppedBytes.store(0);
   commandDrops.store(0);sendCursor.store(0);highestSentEnd.store(0);
   stopRequested.store(false);calibrationSession.store(false);calibrationAccepted.store(false);
   temperatureBefore.store(kNoTemperature);temperatureAfter.store(kNoTemperature);
   mode.store(0);xSemaphoreGive(sensorBoundary);
 } else if(m.code=='Q') {
   // Optional positive host calibration QC; a timer or device ACK alone
   // must never turn the calibration bars yellow.
   if(mode.load()!=5||!calibrationSession.load()||!lockCache())return;
   const auto state=cache.snapshot();unlockCache();
   if(vbt::canAcceptCalibration(mode.load(),calibrationSession.load(),state,
       m.session,m.offset,sessionBusErrors.count(),sourceDroppedBytes.load()))
      calibrationAccepted.store(true);
   else commandDrops.fetch_add(1);
 } else if(m.code=='R') {
   if(!connected.load()||!subscribed.load()||!lockCache())return;
   const bool valid=cache.canResume(m.session,m.offset);
   unlockCache();
   if(!valid) {commandDrops.fetch_add(1);return;}
   sendEnabled.store(false);
   cursorRevision.fetch_add(1);
   sendCursor.store(m.offset);
   cursorRevision.fetch_add(1); // close stale cursor/new revision race
   sendEnabled.store(true);
 }
}
// The sensor task owns idle PMIC sampling after setup. Only atomics
// cross to the GATT publisher; START holds sensorBoundary before capture.
void refreshBatteryIfIdle(bool firstRead) {
 const uint8_t current=mode.load();
 if(current!=0 && current!=5)return;
 const uint32_t now=millis();
 // USB charging is checked promptly when idle. Never claim charging based
 // merely on USB connectivity or a changing battery voltage estimate.
 if(firstRead || uint32_t(now-lastChargeReadMs)>=2000) {
   lastChargeReadMs=now;
   cachedCharging=M5.Power.isCharging();
 }
 if(!firstRead && uint32_t(now-lastBatteryReadMs)<30000)return;
 lastBatteryReadMs=now;
 const int level=M5.Power.getBatteryLevel(); // M5PM1 voltage-derived estimate
 cachedBatteryPercent=(level>=0 && level<=100) ? level : -1;
}
void publishBattery() {
 static int previous=-2;
 const int level=cachedBatteryPercent.load();
 if(batteryChar && level!=previous) {
   const uint8_t value=uint8_t(level<0?0:level);
   batteryChar->setValue(&value,level<0?0:1);previous=level;
 }
}
void setupBle(){
 NimBLEDevice::init(deviceName);
 NimBLEDevice::setMTU(517);
 auto* server=NimBLEDevice::createServer();
 server->setCallbacks(&serverCb,false);
 auto* service=server->createService(SERVICE);
 dataChar=service->createCharacteristic(DATA,NIMBLE_PROPERTY::NOTIFY);
 dataChar->setCallbacks(&dataCb);
 auto* control=service->createCharacteristic(
    CONTROL,NIMBLE_PROPERTY::WRITE|NIMBLE_PROPERTY::WRITE_NR);
 control->setCallbacks(&controlCb);
 statusChar=service->createCharacteristic(STATUS,NIMBLE_PROPERTY::READ);
 // Versioned optional temperature metadata, cached by the sole IMU task.
 temperatureChar=service->createCharacteristic(
   "137a4b00-42a6-44d6-987e-b310174d0006",NIMBLE_PROPERTY::READ);
 // Optional capability bit 0 = dedicated calibration-start command 'C'.
 // Legacy v4 hosts continue sending S; the fixed STATUS layout is intact.
 auto* calCaps=service->createCharacteristic(CAL_CAPS,NIMBLE_PROPERTY::READ);
 // bit 1 = session-fenced D discard; bit 2 = session-fenced Q host QC.
 const uint8_t capabilityFlags=1|2|4;
 calCaps->setValue(&capabilityFlags,1);
 // Standard read-only BLE Battery Service 0x180F / Level 0x2A19.
 // An empty value signals unavailable, rather than misreporting 0%.
 auto* batteryService=server->createService(NimBLEUUID(uint16_t(0x180F)));
 batteryChar=batteryService->createCharacteristic(
   NimBLEUUID(uint16_t(0x2A19)),NIMBLE_PROPERTY::READ);
 publishBattery();
 server->start();
 auto* adv=NimBLEDevice::getAdvertising();
 adv->addServiceUUID(SERVICE);
 // Keep the 128-bit UUID in the primary advertisement; the complete
 // human-readable name fits in scan response without truncating the UUID.
 NimBLEAdvertisementData response;
 response.setName(deviceName);
 adv->setScanResponseData(response);
 adv->enableScanResponse(true);
 adv->start();
}
} // namespace

void setup(){
 Serial.begin(115200);
 // Only BMI270 and BLE are sampled/streamed. LCD and PMIC remain
 // necessary for visible connection status and hardware power control.
 // Avoid default power/audio/RTC initialization before disabling them.
 auto config=M5.config();
 config.output_power=false;
 config.internal_mic=false;
 config.internal_spk=true;
 config.internal_rtc=false;
 M5.begin(config);
 M5.Display.setRotation(1); // landscape, blue front button on right as in approved preview
 M5.Display.setBrightness(14);
 M5.Mic.end();M5.Speaker.end(); // codec remains off until a cue/start
 M5.Power.setExtOutput(false); // no Grove/Hat/IR 5V output
 WiFi.mode(WIFI_OFF); // BLE remains enabled
 M5.Imu.setCalibration(0,0,0); // match v3 raw FIFO setup
 pinMode(11,INPUT_PULLUP);
 uint8_t mac[6]{};
 if(esp_read_mac(mac,ESP_MAC_BT)!=ESP_OK) {
   Serial.println("V4_FATAL_DEVICE_ID");mode.store(3);return;
 }
 std::snprintf(deviceId,sizeof deviceId,"%02X%02X%02X",unsigned(mac[3]),unsigned(mac[4]),unsigned(mac[5])); 
 std::snprintf(deviceName,sizeof deviceName,"LFTVBT-%s",deviceId);
 // Pre-BLE baseline on the same PMIC initialization, before acquisition tasks.
 refreshBatteryIfIdle(true);
 const auto freeBefore=heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
 const auto largestBefore=heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM);
 auto* bytes=static_cast<uint8_t*>(
    heap_caps_malloc(vbt::FifoRecoveryCache::kBytes,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT));
 auto* records=static_cast<vbt::FifoRecoveryCache::Record*>(
    heap_caps_malloc(sizeof(vbt::FifoRecoveryCache::Record)*
      vbt::FifoRecoveryCache::kRecords,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT));
 cacheMutex=xSemaphoreCreateMutex();
 sensorBoundary=xSemaphoreCreateMutex();
 controlQueue=xQueueCreate(16,sizeof(ControlMsg));
 lcd.setColorDepth(16);lcd.setPsram(true);
 lcdReady=lcd.createSprite(240,135)!=nullptr;
 if(!bytes||!records||!cacheMutex||!sensorBoundary||!controlQueue||
    !cache.bind(bytes,vbt::FifoRecoveryCache::kBytes,
                records,vbt::FifoRecoveryCache::kRecords)||
    M5.Imu.getType()!=m5::imu_bmi270) {
   Serial.println("V4_FATAL_PSRAM_OR_FIFO_UNAVAILABLE");mode.store(3);return;
 }
 Serial.printf("V4_PSRAM before=%lu largest_before=%lu after=%lu largest_after=%lu reserved=%lu sprite=%d\n",
  (unsigned long)freeBefore,(unsigned long)largestBefore,
  (unsigned long)heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
  (unsigned long)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM),
  (unsigned long)(vbt::FifoRecoveryCache::kBytes+
     sizeof(vbt::FifoRecoveryCache::Record)*vbt::FifoRecoveryCache::kRecords),int(lcdReady));
 setupBle();
 if(xTaskCreatePinnedToCore(sensorTask,"v4-imu",8192,nullptr,4,nullptr,1)!=pdPASS ||
    xTaskCreatePinnedToCore(bleTask,"v4-ble",6144,nullptr,2,nullptr,0)!=pdPASS) {
   mode.store(3);Serial.println("V4_FATAL_TASK_CREATE");return;
 }
 bootMs=millis();
 Serial.println("V4_PSRAM_ONLY_BOOT");
}
void loop(){
 publishBattery();
 renderCaptureScreen();
 // Allocation/task failures must not dereference a partially initialized service.
 if (!controlQueue||!cacheMutex||!sensorBoundary||!statusChar) {delay(250);return;}
 ControlMsg m{};
 while(xQueueReceive(controlQueue,&m,0)==pdTRUE)handleControl(m);
 static uint32_t last=0;
 if(uint32_t(millis()-last)>=200){
   last=millis();updateStatus();
 }
 if(mode.load()==2 && lockCache()) {
   const auto state=cache.snapshot();
   unlockCache();
   if(state.session && state.acknowledged==state.produced)mode.store(5);
 }
 delay(3);
}