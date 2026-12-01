#pragma once
#include <M5Unified.h>
#include <cmath>
#include <algorithm>
#include <cstdio>
#include "ui/capture_status_v4.hpp"

// 240x135 logical coordinates from the reviewed raw-collector V4.1 HTML.
// FreeSans Bold is the available embedded sans font, not the browser's Arial.
// Fit text to its approved region without introducing cards or navigation.
namespace vbt {
template<class G> void collectorFont(G& g, float size) {
  g.setFont(size>=32 ? &fonts::FreeSansBold24pt7b :
            size>=18 ? &fonts::FreeSansBold12pt7b : &fonts::FreeSansBold9pt7b);
  g.setTextDatum(textdatum_t::top_left);
  g.setTextSize(1);
  const float scale=size/std::max(1,int(g.fontHeight()));
  g.setTextSize(scale);
}
template<class G> void collectorText(G& g,const char* s,int x,int y,float size,
                                     uint16_t color,int maxWidth=0) {
  collectorFont(g,size);
  if(maxWidth>0 && g.textWidth(s)>maxWidth) {
     g.setTextSize(1);
    const float sy=size/std::max(1,int(g.fontHeight()));
    g.setTextSize(sy*std::min(1.0f,float(maxWidth)/(std::max(1,int(g.textWidth(s)))*sy)),sy);
  }
  g.setTextColor(color);
  g.drawString(s,x,y);
}
template<class G> void cutBox(G& g,int x,int y,int w,int h,uint16_t c,int cut=2) {
  for(int i=0;i<h;i++) {
    const int inset=i<cut?cut-i:i>=h-cut?i-(h-cut)+1:0;
    g.drawFastHLine(x+inset,y+i,w-2*inset,c);
  }
}
template<class G> void drawCollectorStatus(G& g,bool link,int battery,bool charging,
                                           const char* id,uint32_t now) {
  const uint16_t ble=link?kCyan:kYellow;
  g.drawLine(16,4,16,20,ble);
  g.drawLine(16,4,21,9,ble);g.drawLine(21,9,12,16,ble);
  g.drawLine(16,20,21,15,ble);g.drawLine(21,15,12,8,ble);
  if(!link)g.drawLine(10,20,22,4,kYellow);
  const uint16_t c=charging?kCyan:battery<0?kMuted:battery<20?kYellow:kCyan;
  g.fillRect(31,8,1,10,c);g.fillRect(32,7,16,1,c);
  g.fillRect(32,18,16,1,c);g.fillRect(48,8,1,10,c);g.fillRect(49,11,2,5,c);
  int fill=charging?int(((now%3000)*12+1500)/3000):battery<0?0:(battery*12+50)/100;
  if(fill>0)g.fillRect(34,10,std::min(12,fill),6,c);
  if(charging) {
    g.fillTriangle(55,7,52,13,55,13,kYellow);
    g.fillTriangle(55,7,55,13,59,7,kYellow);
    g.fillTriangle(55,13,53,19,60,11,kYellow);
    g.fillTriangle(55,13,60,11,56,11,kYellow);
  }
  char percentage[8];
  if(battery<0)std::snprintf(percentage,sizeof percentage,"--");
  else std::snprintf(percentage,sizeof percentage,"%d%%",battery);
  collectorText(g,percentage,64,6,10,c);
  collectorFont(g,12);
  collectorText(g,id,228-g.textWidth(id),5,12,kMuted);
}
template<class G> void drawCollectorSplash(G& g,uint32_t age) {
  constexpr int heights[]={15,23,30,35,28,20};
  for(int i=0;i<6;i++) {
    const int phase=int(age)-i*65;
    const int wave=phase>0&&phase<355?int(std::lround(8*std::sin(3.14159265*phase/355))):0;
    const int h=heights[i]+wave;
    cutBox(g,42+i*27,54-h,21,h,i==5?kYellow:kCyan);
  }
  collectorFont(g,36);
  const int a=g.textWidth("LFT"), b=g.textWidth("VBT"), x=(240-a-b)/2;
  collectorText(g,"LFT",x,60,36,kCyan);
  collectorText(g,"VBT",x+a,60,36,kYellow);
  collectorFont(g,10);
  collectorText(g,"BY LIFTALYTICS",(240-g.textWidth("BY LIFTALYTICS"))/2,108,10,kMuted);
}
template<class G> void drawCollectorFrame(G& g,uint8_t mode,bool link,bool calibration,
    bool accepted,int battery,bool charging,const char* id,uint16_t odr,
    bool booting,uint32_t bootAge,uint32_t calAge,uint32_t now) {
  g.fillScreen(kNavy);
  if(booting)drawCollectorSplash(g,bootAge);
  else {
    const auto v=captureStatusView(mode,link,calibration,accepted);
    if(v.layout==CaptureLayout::Stream) {
      collectorText(g,"RECORDING",13,28,13,v.accent);
      char hz[8];std::snprintf(hz,sizeof hz,"%u",unsigned(odr));
      collectorText(g,hz,10,49,61,kWhite,136);
      collectorText(g,"Hz",150,85,20,kCyan);
      collectorText(g,v.detail,13,118,10,link?kMuted:kYellow,220);
    } else if(v.layout==CaptureLayout::Calibration||v.layout==CaptureLayout::CalibrationAccepted) {
      constexpr int steps[7][6]={{30,48,28,59,40,34},{42,24,55,34,61,44},
        {55,35,44,25,49,38},{38,58,29,53,33,55},{47,35,52,34,45,39},
        {31,43,37,45,34,42},{40,37,44,36,40,37}};
      const bool done=v.layout==CaptureLayout::CalibrationAccepted;
      collectorText(g,v.headline,13,28,23,done?kYellow:kWhite,220);
      for(int i=0;i<6;i++) {
        int h=done?48:((steps[std::min(6u,unsigned(calAge/760))][i]+2)/4)*4;
        const int x=11+i*34;
        cutBox(g,x,111-h,27,h,done?kYellow:kCyan);
        g.drawFastHLine(x,113,27,kStroke);
      }
      collectorText(g,v.detail,14,119,10,done||!link?kYellow:kMuted,220);
    } else {
      collectorText(g,v.headline,12,32,v.size,v.accent==kRed?kRed:kWhite,216);
      cutBox(g,14,105,8,8,v.accent);
      collectorText(g,v.detail,30,102,14,v.accent,198);
    }
  }
  drawCollectorStatus(g,link,battery,charging,id,now);
}
}
