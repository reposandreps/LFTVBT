#include "data/bmi270_fifo.hpp"
#include <algorithm>

// Reuse M5Unified's already initialized Bosch BMI270 config, then take
// EXCLUSIVE ownership of the FIFO. No concurrent M5.Imu.update() calls.
namespace vbt {
bool Bmi270Fifo::begin(uint8_t odr) {
  if(M5.Imu.getType()!=m5::imu_bmi270 || odr<0x0A || odr>0x0C)return false;
  dev_=M5.Imu.getImuInstancePtr(0);
  if(!dev_ || dev_->readRegister8(0x00)!=0x24)return false;
  odr_hz_=odr==0x0A?400:(odr==0x0B?800:1600);
  bus_errors_=peak_bytes_=0;
  if(!dev_->writeRegister8(0x49,0x10))return false; // disable FIFO
  if(!dev_->writeRegister8(0x7E,0xB0))return false; // flush
  delay(5);
  const uint8_t acc=dev_->readRegister8(0x40);
  const uint8_t gyr=dev_->readRegister8(0x42);
  if(!dev_->writeRegister8(0x40,uint8_t((acc&0xF0)|odr)))return false;
  if(!dev_->writeRegister8(0x42,uint8_t((gyr&0xF0)|odr)))return false;
  if(!dev_->writeRegister8(0x45,0x88))return false; // FILTERED gyro+accel FIFO, no decimation
  if(!dev_->writeRegister8(0x48,0x02))return false; // FIFO sensor-time frame
  if(!dev_->writeRegister8(0x49,0xD0))return false; // hdr+acc+gyro
  delay(20);
  if((dev_->readRegister8(0x40)&15)!=odr ||
     (dev_->readRegister8(0x42)&15)!=odr ||
     dev_->readRegister8(0x45)!=0x88 ||
     dev_->readRegister8(0x49)!=0xD0)return false;
  if(!dev_->writeRegister8(0x7E,0xB0))return false;
  delay(5);
  Serial.printf("BMI270_CONFIG acc=%02X gyr=%02X fifo0=%02X fifo1=%02X pwr=%02X\n",
     dev_->readRegister8(0x40),dev_->readRegister8(0x42),
     dev_->readRegister8(0x48),dev_->readRegister8(0x49),
     dev_->readRegister8(0x7D));
  return true;
}
bool Bmi270Fifo::readTemperatureRaw(int16_t& sample) {
  if(!dev_)return false;
  uint8_t bytes[2]{};
  if(!dev_->readRegister(0x22,bytes,2))return false;
  const uint16_t bits=uint16_t(bytes[0]) | (uint16_t(bytes[1])<<8);
  if(bits==0x8000)return false; // Bosch indicates no temperature sample
  sample=int16_t(bits);
  return true;
}
void Bmi270Fifo::drainRaw(RawSink cb,void* ctx) {
  if(!dev_)return;
  // Bosch BMI270 FIFO protocol: a frame partially read at the end of an
  // I2C transaction repeats IN FULL on the next transaction. Therefore
  // NEVER split the sensor FIFO read at an arbitrary byte boundary.
  // Read all currently available FIFO bytes in ONE sensor transaction,
  // then segment the immutable resulting buffer for BLE transfer.
  uint8_t raw[2052]{};
  uint8_t len[2]{};
  if(!dev_->readRegister(0x24,len,2)) { ++bus_errors_;return; }
  const uint16_t available=(uint16_t(len[0])|(uint16_t(len[1])<<8))&0x3FFF;
  if(!available)return;
  peak_bytes_=std::max(peak_bytes_,available);
  if(available>2048){++bus_errors_;return;}
  // Read EXACTLY the available FIFO bytes, never the old +4 over-read.
  // v4 pre-reads SENSORTIME so a failed clock-anchor read cannot
  // consume data from the sensor FIFO. Legacy v3 ordering is unchanged.
  const uint16_t n=available;
  uint8_t ticks[3]{};
  uint32_t sensorStartUs=0,sensorEndUs=0;
#if defined(VBT_FIFO_SENSORTIME_BEFORE_DRAIN)
  sensorStartUs=micros();
  const bool timeOk=dev_->readRegister(0x18,ticks,3);
  sensorEndUs=micros();
  if(!timeOk){++bus_errors_;return;}
#endif
  if(!dev_->readRegister(0x26,raw,n)){++bus_errors_;return;}
  const uint32_t fifoEndUs=micros();
#if !defined(VBT_FIFO_SENSORTIME_BEFORE_DRAIN)
  sensorStartUs=micros();
  const bool timeOk=dev_->readRegister(0x18,ticks,3);
  sensorEndUs=micros();
  if(!timeOk){++bus_errors_;return;}
#endif
  // Sensor clock is a 24-bit hardware tick, not an individual frame
  // timestamp. For v4 its host bracket precedes FIFO read-end time.
  const ReadAnchor anchor{fifoEndUs,sensorStartUs,sensorEndUs,
    uint32_t(ticks[0])|(uint32_t(ticks[1])<<8)|(uint32_t(ticks[2])<<16)};
  for(uint16_t off=0;off<n;) {
    const uint16_t part=std::min<uint16_t>(480,n-off);
    if(cb)cb(ctx,raw+off,part,anchor);
    off+=part;
  }
}
} // namespace vbt
