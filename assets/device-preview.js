/* Shared canvas drawing functions; same native 240 × 135 splash as the interactive preview. */
(function () {
'use strict';
const C={bg:'#001c35',cyan:'#00b9f4',yellow:'#ffdf5a',white:'#f0f8ff',muted:'#96b7cb',panel:'#062b47',stroke:'#20516d',soft:'#4f819b'};
const SPLASH_WAVE_DURATION=750;
function createDrawingHelpers(getStatus=()=>({bleConnected:true,batteryPct:78,charging:false})) {
function box(g,x,y,w,h,fill,stroke=C.stroke,cut=3){
  x=Math.round(x);y=Math.round(y);w=Math.round(w);h=Math.round(h);cut=Math.round(cut);
  g.beginPath();g.moveTo(x+cut,y);g.lineTo(x+w-cut,y);g.lineTo(x+w,y+cut);g.lineTo(x+w,y+h-cut);g.lineTo(x+w-cut,y+h);g.lineTo(x+cut,y+h);g.lineTo(x,y+h-cut);g.lineTo(x,y+cut);g.closePath();g.fillStyle=fill;g.fill();
  if(stroke){g.strokeStyle=stroke;g.lineWidth=1;g.stroke();}
}
function line(g,x,y,w,color){g.fillStyle=color;g.fillRect(Math.round(x),Math.round(y),Math.round(w),1)}
function text(g,s,x,y,size=12,color=C.white,weight=600){g.textBaseline='top';g.font=`${weight} ${size}px Arial, Helvetica, sans-serif`;g.fillStyle=color;g.fillText(s,x,y)}
function status(g,now=performance.now()){
  const {bleConnected,batteryPct,charging}=getStatus();
  // A compact Bluetooth rune: narrower rear diagonal strokes keep its form clear.
  const col=bleConnected?C.cyan:C.yellow;
  g.save();g.strokeStyle=col;g.lineWidth=1.45;g.lineCap='square';g.lineJoin='miter';
  g.beginPath();
  g.moveTo(16,4);g.lineTo(16,20);
  g.moveTo(16,4);g.lineTo(21,9);g.lineTo(12,16);
  g.moveTo(16,20);g.lineTo(21,15);g.lineTo(12,8);
  g.stroke();
  if(!bleConnected){g.strokeStyle=C.yellow;g.lineWidth=1.7;g.beginPath();g.moveTo(10,20);g.lineTo(22,4);g.stroke()}
  g.restore();

  const color=batteryPct<20&&!charging?C.yellow:C.cyan;
  g.fillStyle=color;
  // 17 x 11 body + a 2px tip; no exact numerical percentage on screen.
  g.fillRect(31,8,1,10);g.fillRect(32,7,16,1);g.fillRect(32,18,16,1);g.fillRect(48,8,1,10);g.fillRect(49,11,2,5);
  const fillPct=charging?((now/3000)%1):batteryPct/100;
  const fillWidth=Math.max(0,Math.min(12,Math.round(fillPct*12)));
  if(fillWidth>0)g.fillRect(34,10,fillWidth,6);
  if(charging){
    // Tiny lightning accent, deliberately outside the battery case.
    g.fillStyle=C.yellow;
    g.beginPath();g.moveTo(55,7);g.lineTo(52,13);g.lineTo(55,13);g.lineTo(53,19);g.lineTo(60,11);g.lineTo(56,11);g.lineTo(59,7);g.closePath();g.fill();
  }
}
function nextButton(g,action='menu'){
  // Top side intentionally FLAT to meet the device screen edge. The bottom corners are pixel-cut.
  const x=218,y=0,w=22,h=19;
  g.fillStyle=C.cyan;
  g.beginPath();g.moveTo(x,y);g.lineTo(240,y);g.lineTo(240,y+16);g.lineTo(237,y+19);g.lineTo(x+3,y+19);g.lineTo(x,y+16);g.closePath();g.fill();
  g.fillStyle=C.bg;
  if(action==='menu'){
    for(let i=0;i<3;i++)g.fillRect(224,5+i*4,10,2);
  }else{
    // Same right-facing play/next motif as on the A control.
    g.beginPath();g.moveTo(226,4);g.lineTo(233,9.5);g.lineTo(226,15);g.closePath();g.fill();
  }
}
function chrome(g,action='menu'){
  g.fillStyle=C.bg;g.fillRect(0,0,240,135);
  status(g);nextButton(g,action);
}
function buttonA(g,kind='go'){
  // Narrow symbol-only strip with zero right margin, beside physical front A.
  // Icon language: triangle = go/select, square = stop, tick = confirm,
  // dot triplet = wait while calibration samples.
  const x=227,y=55,w=13,h=34;
  g.fillStyle=C.yellow;
  g.beginPath();g.moveTo(x+3,y);g.lineTo(240,y);g.lineTo(240,y+h);g.lineTo(x+3,y+h);g.lineTo(x,y+h-3);g.lineTo(x,y+3);g.closePath();g.fill();
  g.fillStyle=C.bg;
  if(kind==='stop')g.fillRect(230,68,8,8);
  else if(kind==='done'){
    g.strokeStyle=C.bg;g.lineWidth=2;g.lineCap='square';g.beginPath();g.moveTo(229,72);g.lineTo(232,75);g.lineTo(238,67);g.stroke();g.lineWidth=1;
  }else if(kind==='wait'){
    for(let j=0;j<3;j++)g.fillRect(232,64+j*6,4,3);
  }else{
    g.beginPath();g.moveTo(230,66);g.lineTo(238,72);g.lineTo(230,78);g.closePath();g.fill();
  }
}
function drawSplash(g,waveAge=Infinity){
  g.fillStyle=C.bg;g.fillRect(0,0,240,135);
  // Six 21px bars span roughly the width of the LFTVBT wordmark.
  // One travelling lift-and-settle wave; the base stays anchored at y=54.
  const heights=[15,23,30,35,28,20], width=21, gap=6, left=42, base=54;
  heights.forEach((rest,i)=>{
    const phase=waveAge-i*65;
    const wave=phase>0 && phase<355 ? Math.round(8*Math.sin(Math.PI*phase/355)) : 0;
    const h=rest+wave;
    box(g,left+i*(width+gap),base-h,width,h,i===5?C.yellow:C.cyan,null,2);
  });
  const sz=36;
  g.font=`800 ${sz}px Arial, Helvetica, sans-serif`;
  const lftWidth=g.measureText('LFT').width, vbtWidth=g.measureText('VBT').width;
  const x=(240-lftWidth-vbtWidth)/2, y=60;
  text(g,'LFT',x,y,sz,C.cyan,800);
  text(g,'VBT',x+lftWidth,y,sz,C.yellow,800);
  let sub='BY LIFTALYTICS';
  g.font='700 10px Arial, Helvetica, sans-serif';
  text(g,sub,(240-g.measureText(sub).width)/2,108,10,C.muted,700);
  status(g); nextButton(g,'menu'); buttonA(g,'go');
}
return {C,box,line,text,status,nextButton,chrome,buttonA,drawSplash,SPLASH_WAVE_DURATION};
}
window.LFTVBTPreview={createDrawingHelpers};
})();
