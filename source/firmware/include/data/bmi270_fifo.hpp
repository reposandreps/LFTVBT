#pragma once
#include <cstdint>
#include <M5Unified.h>
namespace vbt {
class Bmi270Fifo {
public:
  bool begin(uint8_t odr_code); // 0x0A 400Hz, 0x0B 800Hz, 0x0C 1600Hz
  // Each FIFO transaction is anchored to the BMI270 24-bit sensor clock,
  // separately bracketed by ESP32 micros() readings. These anchors DO NOT
  // assert exact sample times, which must be estimated and validated offline.
  struct ReadAnchor {
    uint32_t fifo_read_end_us;
    uint32_t sensor_read_start_us;
    uint32_t sensor_read_end_us;
    uint32_t sensor_tick24;
  };
  using RawSink=void (*)(void*,const uint8_t*,uint16_t,const ReadAnchor&);
  void drainRaw(RawSink cb,void* ctx);
  // Optional die-temperature sample (raw BMI270 TEMPERATURE_0/1). This is
  // called only from sensorTask, which exclusively owns all BMI270 I2C.
  // Raw 0x8000 is Bosch's invalid-temperature sentinel.
  bool readTemperatureRaw(int16_t& sample);
  uint16_t odrHz() const { return odr_hz_; }
  uint32_t busErrors() const { return bus_errors_; }
  uint16_t peakFifoBytes() const { return peak_bytes_; }
private:
  m5::IMU_Base* dev_=nullptr;
  uint16_t odr_hz_=0,peak_bytes_=0;
  uint32_t bus_errors_=0;
};
} // namespace vbt