#include <Arduino.h>
#include <M5Unified.h>
#include <NimBLEDevice.h>
#include <WiFi.h>
#include <atomic>
#include <algorithm>
#include <cstring>
#include "data/bmi270_fifo.hpp"

// Headless-only raw FIFO transport. No UI/UX code or interpreted motion.
// Hardware FIFO bytes including 0x44 sensor-time/0x40 skip control frames
// must be preserved for offline extraction and validation.
namespace {
constexpr char SERVICE[]="137a4b00-42a6-44d6-987e-b310174d0001";
constexpr char DATA[]   ="137a4b00-42a6-44d6-987e-b310174d0002";
constexpr char CONTROL[]="137a4b00-42a6-44d6-987e-b310174d0003";
constexpr char STATUS[] ="137a4b00-42a6-44d6-987e-b310174d0004";
constexpr char DIAG[]   ="137a4b00-42a6-44d6-987e-b310174d0005";
constexpr uint32_t MAX_NOTIFY_RETRY_MS=350; // bounded to avoid FIFO backpressure
#ifndef VBT_FIFO_ODR_CODE
#define VBT_FIFO_ODR_CODE 0x0B
#endif

// BLE protocol v3: timing anchors are metadata, never modifications of FIFO
// bytes. Preserve raw FIFO stream and detect notification discontinuities.
struct __attribute__((packed)) WireHeader {
 uint32_t packet_sequence;
 uint32_t fifo_read_end_us;    // host micros immediately after FIFO read
 uint32_t sensor_tick24;       // BMI270 SENSORTIME_0..2 (39.0625us/tick)
 uint32_t sensor_read_start_us;// host micros immediately before tick read
 uint32_t sensor_read_end_us;  // host micros immediately after tick read
 uint16_t payload_length;
};
struct __attribute__((packed)) StatusWire {
 uint8_t protocol,mode;
 uint16_t configured_odr_hz;
 uint32_t captured_bytes,sent_bytes,packets_attempted,notify_failures;
 uint32_t queue_drops,bus_errors,peak_fifo_bytes,uptime_ms;
 uint16_t peer_mtu,queued_blocks;
};
// Additive diagnostic characteristic; v3 DATA and 40-byte STATUS are unchanged.
struct __attribute__((packed)) DiagnosticWire {
 uint8_t version,mode;
 uint16_t reserved;
 uint32_t retries,skipped_packets,skipped_bytes,async_tx_errors;
 uint32_t last_failed_seq,last_failed_uptime_ms,terminal_failures;
};
static_assert(sizeof(WireHeader)==22 && sizeof(StatusWire)==40 &&
              sizeof(DiagnosticWire)==32,"wire format mismatch");

struct FifoBlock {
 uint32_t generation; // never transmit an old session after reconnect/restart
 vbt::Bmi270Fifo::ReadAnchor anchor{};
 uint16_t length;
 uint8_t bytes[512];
};
QueueHandle_t queue=nullptr;
vbt::Bmi270Fifo fifo;
NimBLECharacteristic* datac=nullptr;
NimBLECharacteristic* statusc=nullptr;
NimBLECharacteristic* diagc=nullptr;
std::atomic<uint16_t> peerHandle{BLE_HS_CONN_HANDLE_NONE};
std::atomic<uint32_t> generation{0};
std::atomic<bool> connected{false},subscribed{false},recording{false};
std::atomic<char> command{0};
std::atomic<uint16_t> mtu{23};
std::atomic<uint8_t> mode{0}; // 0 ready,1 recording,3 driver error,4 transport abort
std::atomic<uint32_t> captured{0},sent{0},packetSeq{0},failures{0},queueDrops{0};
std::atomic<uint32_t> busErrors{0},peakBytes{0};
std::atomic<uint32_t> retries{0},skippedPackets{0},skippedBytes{0};
std::atomic<uint32_t> asyncTxErrors{0},lastFailedSeq{0xFFFFFFFFu},lastFailedMs{0};

class ServerCb : public NimBLEServerCallbacks {
 void onConnect(NimBLEServer* s,NimBLEConnInfo& i) override {
  peerHandle.store(i.getConnHandle());
  connected.store(true);mtu.store(s->getPeerMTU(i.getConnHandle()));
 }
 void onMTUChange(uint16_t m,NimBLEConnInfo& i) override {
  if(peerHandle.load()==i.getConnHandle())mtu.store(m);
 }
 void onDisconnect(NimBLEServer*,NimBLEConnInfo& i,int) override {
  if(peerHandle.load()==i.getConnHandle()) {
   recording.store(false);mode.store(0);connected.store(false);
   subscribed.store(false);mtu.store(23);
   peerHandle.store(BLE_HS_CONN_HANDLE_NONE);
   generation.fetch_add(1); // stale queued blocks cannot leak into reconnect
  }
  NimBLEDevice::startAdvertising();
 }
};
class DataCb : public NimBLECharacteristicCallbacks {
 void onSubscribe(NimBLECharacteristic*,NimBLEConnInfo& i,uint16_t flags) override {
  if(peerHandle.load()==i.getConnHandle())subscribed.store((flags&1u)!=0);
 }
 void onStatus(NimBLECharacteristic*,NimBLEConnInfo&,int code) override {
  if(code!=0)asyncTxErrors.fetch_add(1);
 }
};
class ControlCb : public NimBLECharacteristicCallbacks {
 void onWrite(NimBLECharacteristic* c,NimBLEConnInfo& i) override {
  if(peerHandle.load()!=i.getConnHandle())return;
  const auto v=c->getValue();
  if(v.size()==1 && (v[0]=='S'||v[0]=='X'))command.store(char(v[0]));
 }
};
ServerCb serverCb;
DataCb dataCb;
ControlCb controlCb;

// Freeze the capture epoch BEFORE the sensor FIFO drain starts, so a
// callback straddling disconnect/restart cannot stamp old bytes as new.
struct CaptureGate {
 uint32_t generation;
 bool enabled;
};
void onRawRead(void* ctx,const uint8_t* raw,uint16_t len,
               const vbt::Bmi270Fifo::ReadAnchor& anchor) {
 const auto& gate=*static_cast<const CaptureGate*>(ctx);
 if(!gate.enabled || !recording.load() ||
    generation.load()!=gate.generation)return;
 FifoBlock block{};
 block.generation=gate.generation;
 block.anchor=anchor;
 block.length=len;
 memcpy(block.bytes,raw,len);
 const bool queued=xQueueSend(queue,&block,0)==pdTRUE;
 // Do not pollute the new session's counters when a disconnect/restart
 // races with an old FIFO callback. The stamped queue block is rejected
 // by bleTask if its epoch is now stale.
 if(generation.load()!=gate.generation)return;
 if(!queued)queueDrops.fetch_add(1);
 else captured.fetch_add(len);
}

void sensorTask(void*) {
 if(!fifo.begin(VBT_FIFO_ODR_CODE)) {
  mode.store(3);
  Serial.println("RAW_FIFO_DRIVER_INIT_FAILED");
  vTaskDelete(nullptr);
 }
 Serial.printf("RAW_FIFO_ODR=%u\n",fifo.odrHz());
 while(true) {
  CaptureGate gate{generation.load(),recording.load()};
  fifo.drainRaw(onRawRead,&gate);
  busErrors.store(fifo.busErrors());
  peakBytes.store(fifo.peakFifoBytes());
  // No UI calls or register polling outside this sensor task.
  // ~30ms after the full FIFO transaction, usually one GATT notification
  // per drain at 800Hz. Monitor FIFO occupancy and radio backpressure.
  vTaskDelay(pdMS_TO_TICKS(30));
 }
}

void noteSkipped(uint32_t epoch,uint32_t bytes,uint32_t packets) {
 if(epoch!=generation.load())return; // belongs to the previous capture
 skippedBytes.fetch_add(bytes);
 skippedPackets.fetch_add(packets);
}

void bleTask(void*) {
 FifoBlock block{};
 uint8_t packet[sizeof(WireHeader)+512]{};
 while(true) {
  if(xQueueReceive(queue,&block,pdMS_TO_TICKS(40))!=pdTRUE)continue;
  if(block.generation!=generation.load())continue;
  if(mode.load()==4) {
   noteSkipped(block.generation,block.length,0);
   continue;
  }
  unsigned index=0;
  while(index<block.length) {
   // A new capture or disconnect invalidates the whole prior FIFO block.
   if(block.generation!=generation.load())break;
   if(mode.load()==4) {
    noteSkipped(block.generation,block.length-index,0);
    break;
   }
   const unsigned peer=mtu.load();
   const unsigned maxPayload=(peer>sizeof(WireHeader)+3)
        ? peer-3-sizeof(WireHeader) : 1;
   const unsigned n=std::min<unsigned>(block.length-index,
                               std::min<unsigned>(512,maxPayload));
   const auto& a=block.anchor;
   const uint32_t seq=packetSeq.fetch_add(1);
   const WireHeader hdr{seq,a.fifo_read_end_us,
                        a.sensor_tick24,a.sensor_read_start_us,
                        a.sensor_read_end_us,uint16_t(n)};
   memcpy(packet,&hdr,sizeof(hdr));
   memcpy(packet+sizeof(hdr),block.bytes+index,n);
   index+=n;
   const uint16_t handle=peerHandle.load();
   if(!connected.load()||!subscribed.load()||
      handle==BLE_HS_CONN_HANDLE_NONE) {
    noteSkipped(block.generation,n,1);
    continue;
   }

   // notify() only confirms local stack acceptance, never peer delivery.
   // Retain this exact sequence/payload through temporary stack congestion.
   bool ok=false;
   uint32_t pauseMs=8;
   const uint32_t beganMs=millis();
   while(connected.load()&&subscribed.load()&&peerHandle.load()==handle &&
         block.generation==generation.load()) {
    if(datac->notify(packet,sizeof(hdr)+n,handle)) {ok=true;break;}
    retries.fetch_add(1);
    if(uint32_t(millis()-beganMs)>=MAX_NOTIFY_RETRY_MS)break;
    vTaskDelay(pdMS_TO_TICKS(pauseMs));
    pauseMs=std::min<uint32_t>(40,pauseMs*2);
   }
   if(ok) {
    if(block.generation==generation.load())sent.fetch_add(n);
   } else if(!connected.load()||!subscribed.load()||
             peerHandle.load()!=handle||block.generation!=generation.load()) {
    // The in-flight packet and the rest of this old block were not sent.
    noteSkipped(block.generation,n+block.length-index,1);
    break;
   } else {
    // Never silently continue a run after a permanent local send failure.
    noteSkipped(block.generation,n+block.length-index,1);
    failures.fetch_add(1);
    lastFailedSeq.store(seq);lastFailedMs.store(millis());
    recording.store(false);mode.store(4); // transport failure, requires fresh S
    Serial.printf("RAW_BLE_TRANSPORT_ABORT seq=%lu retries=%lu\n",
                  (unsigned long)seq,(unsigned long)retries.load());
    break;
   }
  }
 }
}

void setStatus() {
 const StatusWire s{3,mode.load(),fifo.odrHz(),
                   captured.load(),sent.load(),packetSeq.load(),failures.load(),
                   queueDrops.load(),busErrors.load(),peakBytes.load(),millis(),
                   mtu.load(),uint16_t(uxQueueMessagesWaiting(queue))};
 statusc->setValue(reinterpret_cast<const uint8_t*>(&s),sizeof(s));
 const DiagnosticWire d{1,mode.load(),0,retries.load(),skippedPackets.load(),
                        skippedBytes.load(),asyncTxErrors.load(),
                        lastFailedSeq.load(),lastFailedMs.load(),failures.load()};
 diagc->setValue(reinterpret_cast<const uint8_t*>(&d),sizeof(d));
}
void setupBle() {
 NimBLEDevice::init("OpenVBT-FIFO-RAW");
 NimBLEDevice::setMTU(517);
 auto* server=NimBLEDevice::createServer();
 server->setCallbacks(&serverCb,false);
 auto* svc=server->createService(SERVICE);
 datac=svc->createCharacteristic(DATA,NIMBLE_PROPERTY::NOTIFY);
 datac->setCallbacks(&dataCb);
 auto* control=svc->createCharacteristic(CONTROL,
    NIMBLE_PROPERTY::WRITE|NIMBLE_PROPERTY::WRITE_NR);
 control->setCallbacks(&controlCb);
 statusc=svc->createCharacteristic(STATUS,NIMBLE_PROPERTY::READ);
 diagc=svc->createCharacteristic(DIAG,NIMBLE_PROPERTY::READ);
 server->start();
 auto* advert=NimBLEDevice::getAdvertising();
 advert->addServiceUUID(SERVICE);
 advert->start();
}
} // namespace

void setup() {
 Serial.begin(115200);
 M5.begin(M5.config());
 M5.Display.setBrightness(0);
 M5.Mic.end();M5.Speaker.end();
 M5.Power.setExtOutput(false);
 WiFi.mode(WIFI_OFF);
 M5.Imu.setCalibration(0,0,0);
 queue=xQueueCreate(128,sizeof(FifoBlock));
 if(!queue||M5.Imu.getType()!=m5::imu_bmi270) {
  mode.store(3);Serial.println("MISSING_BMI270_OR_QUEUE");return;
 }
 setupBle();
 xTaskCreatePinnedToCore(sensorTask,"raw-imu",8192,nullptr,4,nullptr,1);
 xTaskCreatePinnedToCore(bleTask,"raw-ble",6144,nullptr,2,nullptr,0);
 Serial.println("RAW_FIFO_TRANSPORT_BOOT");
}
void loop() {
 const char cmd=command.exchange(0);
 if(cmd=='S' && (mode.load()==0 || mode.load()==4) &&
    connected.load() && subscribed.load()) {
  recording.store(false);generation.fetch_add(1);xQueueReset(queue);
  captured.store(0);sent.store(0);packetSeq.store(0);
  failures.store(0);queueDrops.store(0);retries.store(0);
  skippedPackets.store(0);skippedBytes.store(0);asyncTxErrors.store(0);
  lastFailedSeq.store(0xFFFFFFFFu);lastFailedMs.store(0);
  recording.store(true);mode.store(1);
  Serial.println("RAW_CAPTURE_STARTED");
 } else if(cmd=='X') {
  recording.store(false);
  if(mode.load()!=4)mode.store(0);
  Serial.println("RAW_CAPTURE_STOPPED");
 }
 static uint32_t last=0;
 if(millis()-last>1000) {
  last=millis();setStatus();
  Serial.printf("RAW_FIFO hz=%u captured=%lu sent=%lu pkts=%lu fails=%lu drop=%lu bus=%lu max=%lu\n",
   fifo.odrHz(),(unsigned long)captured.load(),(unsigned long)sent.load(),
   (unsigned long)packetSeq.load(),(unsigned long)failures.load(),
   (unsigned long)queueDrops.load(),(unsigned long)busErrors.load(),
   (unsigned long)peakBytes.load());
 }
 delay(5);
}