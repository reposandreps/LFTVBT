#include "data/bmi270_fifo.hpp"
#include <cassert>
#include <cstdio>
#include <vector>
#include <cstdint>
#include <algorithm>

SerialMock Serial;
M5Stub M5;

struct Captured {
 std::vector<uint8_t> bytes;
 vbt::Bmi270Fifo::ReadAnchor anchor{};
 unsigned count=0;
};
void sink(void* context,const uint8_t* data,uint16_t n,
          const vbt::Bmi270Fifo::ReadAnchor& a) {
 auto& c=*static_cast<Captured*>(context);
 c.bytes.insert(c.bytes.end(),data,data+n);c.anchor=a;++c.count;
}
int main(){
 vbt::Bmi270Fifo fifo;
 assert(fifo.begin(0x0B));
 int16_t dieTemp=0;
 M5.Imu.dev.regs[0x22]=0x00;M5.Imu.dev.regs[0x23]=0x80;
 assert(!fifo.readTemperatureRaw(dieTemp)); // 0x8000 invalid
 M5.Imu.dev.regs[0x22]=0x00;M5.Imu.dev.regs[0x23]=0x04;
 assert(fifo.readTemperatureRaw(dieTemp) && dieTemp==1024); // 25°C

 auto& d=M5.Imu.dev;
 std::vector<uint8_t> sample(13);
 for(unsigned i=0;i<sample.size();i++)sample[i]=uint8_t(i);
 d.sensor_fifo=sample;
 Captured captured{};
 d.fail_next_time=true;
 fifo.drainRaw(sink,&captured);
#ifdef VBT_FIFO_SENSORTIME_BEFORE_DRAIN
 assert(d.fifo_reads==0 && d.sensor_fifo==sample);
 assert(captured.count==0 && fifo.busErrors()==1);
 fifo.drainRaw(sink,&captured);
 assert(d.fifo_reads==1 && captured.count==1);
 assert(captured.bytes==sample && d.sensor_fifo.empty());
 assert(captured.anchor.sensor_read_end_us<captured.anchor.fifo_read_end_us);
#else
 assert(d.fifo_reads==1 && d.sensor_fifo.empty());
 assert(captured.count==0 && fifo.busErrors()==1);
 d.sensor_fifo=sample;
 fifo.drainRaw(sink,&captured);
 assert(d.fifo_reads==2 && captured.count==1);
 assert(captured.anchor.sensor_read_start_us>captured.anchor.fifo_read_end_us);
#endif
 assert(captured.anchor.sensor_tick24==0xCCBBAA);
 const auto reads=d.fifo_reads;
 d.sensor_fifo.assign(2049,0xFA);
 fifo.drainRaw(sink,&captured);
 assert(d.fifo_reads==reads && d.sensor_fifo.size()==2049);
 assert(fifo.peakFifoBytes()==2049);
 assert(fifo.busErrors()==2);
 puts("BMI270 FIFO mock: clock/I2C failure, preserved v4 bytes, overlength bounds, v3 ordering PASS");
}
