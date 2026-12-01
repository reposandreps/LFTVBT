/* Decorative device only: play the existing 750 ms splash once, then settle. */
(function () {
'use strict';
const host=document.getElementById('decorative-preview');
const device=host.querySelector('.device');
const canvas=host.querySelector('canvas');
const ctx=canvas.getContext('2d',{alpha:false});
if (!ctx || !window.LFTVBTPreview) return;
const {drawSplash,SPLASH_WAVE_DURATION}=LFTVBTPreview.createDrawingHelpers();
function fit(){device.style.setProperty('--scale',String(Math.min(.78,host.clientWidth/466)));}
fit();
if ('ResizeObserver' in window) new ResizeObserver(fit).observe(host);
else window.addEventListener('resize',fit);
const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
if (reduced.matches){drawSplash(ctx);return;}
const start=performance.now();
function frame(now){
  const age=Math.max(0,now-start);
  drawSplash(ctx,reduced.matches || age>=SPLASH_WAVE_DURATION ? Infinity : age);
  if (!reduced.matches && age<SPLASH_WAVE_DURATION) requestAnimationFrame(frame);
}
drawSplash(ctx,0);
requestAnimationFrame(frame);
})();
