#include "data/fifo_recovery_cache.hpp"
#include "data/capture_session_v4.hpp"
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>

using C = vbt::FifoRecoveryCache;
int main() {
  std::vector<uint8_t> memory(C::kBytes);
  std::vector<C::Record> index(C::kRecords);
  C c;
  assert(c.bind(memory.data(), memory.size(), index.data(), index.size()));
  assert(!c.start(0));
  assert(c.start(0x1234567800000001ULL));
  const uint64_t sid = c.snapshot().session;
  C::Anchor a{}, b{};
  a.fifo_read_end_us=111; a.sensor_tick24=0xFFFFFE;
  a.sensor_read_start_us=100; a.sensor_read_end_us=110;
  b.fifo_read_end_us=222; b.sensor_tick24=0x000002;
  b.sensor_read_start_us=210; b.sensor_read_end_us=220;
  const uint8_t p1[]{1,2,3,4,5}, p2[]{6,7,8,9};
  assert(c.append(p1,5,a) && c.append(p2,4,b));
  C::Fragment f{};
  uint8_t got[32]{};
  assert(c.read(sid,0,2,got,f) && f.length==2 && f.record_start==0 && got[0]==1 && got[1]==2);
  assert(c.read(sid,2,9,got,f) && f.length==3 && f.record_start==0 && got[0]==3 && got[2]==5);
  assert(c.read(sid,5,4,got,f) && f.length==4 && f.record_start==5 && got[0]==6 && got[3]==9 && f.anchor.sensor_tick24==2);
  assert(!c.read(sid+1,0,1,got,f));
  assert(!c.acknowledge(sid+1,5));
  assert(!c.acknowledge(sid,10));
  assert(c.acknowledge(sid,3)); // partial first block cannot free it
  assert(c.snapshot().oldest==0);
  assert(c.acknowledge(sid,5)); // first complete block reclaimed
  assert(c.snapshot().oldest==5);
  assert(!c.canResume(sid,4));
  assert(c.canResume(sid,5));
  assert(c.acknowledge(sid,5)); // idempotent
  assert(!c.acknowledge(sid,4)); // rewind
  assert(c.acknowledge(sid,9) && c.snapshot().bytes_used==0);
  assert(!c.read(sid,9,1,got,f));
  // Known standard CRC32 for raw stream "123456789" using a fresh session.
  assert(c.start(88));
  const uint8_t digits[]={'1','2','3','4','5','6','7','8','9'};
  assert(c.append(digits,9,a));
  assert(c.snapshot().crc32==0xcbf43926u);
  // Fill and reclaim part of the byte ring while retaining the original
  // offset identity across ACK/append boundaries.
  assert(c.start(99));
  std::vector<uint8_t> block(300);
  for (unsigned i=0;i<block.size();++i)block[i]=uint8_t(i);
  for(unsigned i=0;i<3000;++i)assert(c.append(block.data(),block.size(),a));
  assert(c.snapshot().produced==900000 && !c.snapshot().overflow);
  assert(c.acknowledge(99,600000));
  for(unsigned i=0;i<1000;++i)assert(c.append(block.data(),block.size(),b));
  assert(c.snapshot().produced==1200000 && c.snapshot().oldest==600000);
  assert(c.read(99,1199850,16,got,f) && f.length==16 && got[0]==150);
  assert(c.read(99,600000,4,got,f) && got[0]==0);
  // Exhaust capacity without ACK: explicit sticky overflow, never overwrite.
  while(c.snapshot().bytes_used + block.size() <= C::kBytes &&
        c.snapshot().records_used < C::kRecords) {
    assert(c.append(block.data(),block.size(),b));
  }
  const auto before=c.snapshot();
  assert(!c.append(block.data(),block.size(),b));
  assert(c.snapshot().produced==before.produced && c.snapshot().overflow && c.snapshot().dropped_bytes==300);
  assert(!c.canResume(99,before.oldest));
  assert(c.start(100) && !c.snapshot().overflow && !c.canResume(99,0));
  // Retain ~200 seconds of 32-frame FIFO blocks without any ACK.
  static_assert(C::kBytes == (2u << 20), "candidate byte capacity");
  static_assert(C::kRecords == 8192, "candidate timing-index capacity");
  assert(c.start(101));
  constexpr unsigned n = 5000, width = 416;
  std::vector<uint8_t> longBlock(width), replay(width);
  auto appendBlock = [&](unsigned i) {
    for (unsigned j=0;j<width;++j) longBlock[j]=uint8_t(i*17u+j);
    C::Anchor anchor{};
    anchor.fifo_read_end_us = i*40000u;
    anchor.sensor_tick24 = (i*1024u)&0xFFFFFFu;
    assert(c.append(longBlock.data(), width, anchor));
  };
  auto verifyReplay = [&](uint64_t first, uint64_t end) {
    for (uint64_t pos=first;pos<end;pos+=width) {
      const unsigned i=unsigned(pos/width);
      assert(c.read(101,pos,width,replay.data(),f));
      assert(f.length==width && f.record_start==pos);
      assert(f.anchor.fifo_read_end_us==i*40000u);
      assert(f.anchor.sensor_tick24==((i*1024u)&0xFFFFFFu));
      for (unsigned j=0;j<width;++j) assert(replay[j]==uint8_t(i*17u+j));
    }
  };
  for (unsigned i=0;i<n;++i) appendBlock(i);
  const auto retained=c.snapshot();
  assert(retained.produced==uint64_t(n)*width && retained.acknowledged==0);
  assert(retained.bytes_used==uint64_t(n)*width && retained.records_used==n);
  assert(!retained.overflow && c.canResume(101,0));
  assert(retained.crc32==0xeb42503eu); // independent zlib reference
  verifyReplay(0,retained.produced);
  assert(c.acknowledge(101,3000u*width));
  for (unsigned i=n;i<10000;++i) {
    // Rolling durable ACK leaves headroom and wraps both physical rings.
    if (i>=7900) assert(c.acknowledge(101,uint64_t(i-4000)*width));
    appendBlock(i);
  }
  const auto replayState=c.snapshot();
  assert(replayState.crc32==0x4d8961edu);
  verifyReplay(replayState.oldest,replayState.produced);
  assert(c.acknowledge(101,replayState.produced) && c.snapshot().bytes_used==0);
  // Index exhaustion must fail closed even with raw byte space available.
  assert(c.start(102));
  const uint8_t frame[13]{};
  for (size_t i=0;i<C::kRecords;++i) assert(c.append(frame,sizeof(frame),a));
  assert(!c.append(frame,sizeof(frame),a) && c.snapshot().overflow);
  assert(!c.canResume(102,0));
  c.clear();
  assert(c.snapshot().session==0 && c.snapshot().bytes_used==0);
  assert(c.snapshot().produced==0 && !c.snapshot().overflow);
  assert(!c.acknowledge(102,0) && !c.acknowledge(0,0));
  assert(!c.canResume(102,0) && !c.canResume(0,0));
  assert(c.start(103) && c.append(frame,sizeof(frame),a));
  assert(!c.acknowledge(102,sizeof(frame)));
  assert(c.read(103,0,sizeof(frame),got,f) && f.length==sizeof(frame));
  // Lifetime I2C errors from idle or previous sessions must not poison a
  // new capture; errors during capture remain visible until explicit reset.
  vbt::CaptureBusErrors errors;
  errors.recordDrain(false,0,1);
  assert(errors.count()==0);
  errors.recordDrain(true,1,2);
  assert(errors.count()==1);
  errors.recordDrain(false,2,3);
  assert(errors.count()==1);
  errors.clear();
  errors.recordDrain(true,3,3);
  assert(errors.count()==0);
  assert(c.acknowledge(103,sizeof(frame)));
  const auto done=c.snapshot();
  assert(vbt::canAcceptCalibration(5,true,done,103,done.produced,errors.count(),0));
  errors.recordDrain(true,3,4);
  assert(!vbt::canAcceptCalibration(5,true,done,103,done.produced,errors.count(),0));
  assert(!vbt::canDiscardInvalid(2,done,103,done.produced,0));
  assert(!vbt::canDiscardInvalid(3,done,103,done.produced,1));
  assert(!vbt::canDiscardInvalid(4,done,103,done.produced,0));
  assert(vbt::canDiscardInvalid(4,done,103,done.produced,1));
  assert(!vbt::canDiscardInvalid(4,done,102,done.produced,1));
  assert(!vbt::canDiscardInvalid(4,done,103,done.produced-1,1));
  assert(c.start(104));
  for(size_t i=0;i<C::kRecords;++i) assert(c.append(frame,sizeof(frame),a));
  assert(!c.append(frame,sizeof(frame),a));
  const auto lost=c.snapshot();
  assert(vbt::canDiscardInvalid(4,lost,104,lost.produced,0));
  assert(!vbt::canDiscardInvalid(2,lost,104,lost.produced,0));
  assert(!vbt::canAcceptCalibration(5,true,lost,104,lost.produced,0,0));
  c.clear();errors.clear();
  assert(!vbt::canDiscardInvalid(4,c.snapshot(),104,lost.produced,1));
  assert(c.start(105) && errors.count()==0);
  std::puts("PSRAM cache: session identity, CRC32, fragmented reads, ACK/rewind guards, wrap and overflow PASS");
}