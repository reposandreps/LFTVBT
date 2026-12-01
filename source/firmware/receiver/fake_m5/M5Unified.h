#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
#include <array>

inline void delay(unsigned){}
inline uint32_t micros(){static uint32_t us=100;return us+=50;}
struct SerialMock {
  template<typename ...Args> void printf(const char*,Args...) {}
};
extern SerialMock Serial;
namespace m5 {
enum imu_type {imu_bmi270};
struct IMU_Base {
  std::array<uint8_t,256> regs{};
  std::vector<uint8_t> sensor_fifo;
  unsigned fifo_reads=0,time_reads=0;
  bool fail_next_time=false;
  uint8_t readRegister8(uint8_t addr) {return addr==0?0x24:regs[addr];}
  bool writeRegister8(uint8_t addr,uint8_t val){
    regs[addr]=val;
    if(addr==0x7E && val==0xB0) sensor_fifo.clear();
    return true;
  }
  bool readRegister(uint8_t addr,uint8_t* data,uint32_t length) {
    if(addr==0x24 && length==2) {
      const auto size=uint16_t(sensor_fifo.size());
      data[0]=uint8_t(size);data[1]=uint8_t(size>>8);return true;
    }
    if(addr==0x22 && length==2){
      data[0]=regs[0x22]; data[1]=regs[0x23]; return true;
    }
    if(addr==0x18 && length==3){
      ++time_reads;
      if(fail_next_time){fail_next_time=false;return false;}
      data[0]=0xAA;data[1]=0xBB;data[2]=0xCC;return true;
    }
    if(addr==0x26 && length==sensor_fifo.size()){
      ++fifo_reads;
      std::memcpy(data,sensor_fifo.data(),length);
      sensor_fifo.clear();return true;
    }
    return false;
  }
};
}
struct ImuStub {
  m5::IMU_Base dev{};
  m5::imu_type getType()const{return m5::imu_bmi270;}
  m5::IMU_Base* getImuInstancePtr(int){return &dev;}
};
struct M5Stub {ImuStub Imu{};};
extern M5Stub M5;
