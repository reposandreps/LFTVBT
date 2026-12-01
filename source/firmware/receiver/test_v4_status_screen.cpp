#include "ui/capture_status_v4.hpp"
#include <cassert>
#include <cstring>
#include <initializer_list>
int main() {
  using namespace vbt;
  using L=CaptureLayout;
  for(unsigned mode=0;mode<8;mode++)
    for(bool linked:{false,true}) {
      auto v=captureStatusView(mode,linked);
      assert(v.headline && v.detail && v.size>0 && v.size<=61);
    }
  assert(!std::strcmp(captureStatusView(0,false).headline,"WAITING"));
  assert(captureStatusView(0,true).size==52);
  assert(captureStatusView(1,true).layout==L::Stream && captureStatusView(1,true).size==61);
  assert(captureStatusView(1,false,true).layout==L::Calibration);
  assert(!std::strcmp(captureStatusView(1,true,true).headline,"HOLD STILL"));
  assert(!std::strcmp(captureStatusView(2,true).headline,"FINALIZING"));
  assert(!std::strcmp(captureStatusView(3,true).headline,"IMU ERROR"));
  assert(!std::strcmp(captureStatusView(4,false).headline,"DATA LOST"));
  assert(!std::strcmp(captureStatusView(5,true,true,false).detail,"BYTES ACKED"));
  assert(captureStatusView(5,true,true,true).layout==L::CalibrationAccepted);
  assert(collectorBrightness(59999,false,false)==14);
  assert(collectorBrightness(60000,false,false)==5);
  assert(collectorBrightness(180000,false,false)==0);
  assert(collectorBrightness(200000,true,false)==22);
  assert(collectorBrightness(200000,false,true)==14);
}
