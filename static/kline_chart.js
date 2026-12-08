/* 股票投資日誌：不依賴 CDN 的原生 Canvas K 線圖。 */
(() => {
  'use strict';
  const section = document.getElementById('kline-section');
  if (!section) return;
  const canvas = document.getElementById('kline-canvas');
  const container = document.getElementById('kline-chart');
  const tooltip = document.getElementById('kline-tooltip');
  const status = document.getElementById('chart-status');
  const retry = document.getElementById('kline-retry');
  const buttons = [...section.querySelectorAll('[data-period]')];
  const symbol = section.dataset.symbol;
  const endpoint = section.dataset.endpoint;
  const ctx = canvas.getContext('2d');
  const periodName = { '1d': '日', '1wk': '週', '1mo': '月' };
  let interval = '1d';
  let rows = [];
  let pendingId = 0;
  let chartGeometry = null;

  function movingAverage(list, n) {
    const result = Array(list.length).fill(null);
    let total = 0;
    for (let i = 0; i < list.length; i++) {
      total += list[i].close;
      if (i >= n) total -= list[i-n].close;
      if (i >= n-1) result[i] = total / n;
    }
    return result;
  }
  function validated(raw) {
    if (!Array.isArray(raw)) return [];
    const dates = new Map();
    for (const row of raw) {
      const time = String(row.time || '').slice(0, 10);
      const open = Number(row.open), high = Number(row.high), low = Number(row.low), close = Number(row.close);
      if (/^\d{4}-\d{2}-\d{2}$/.test(time) && [open, high, low, close].every(v => Number.isFinite(v) && v > 0)
          && high >= Math.max(open,close,low) && low <= Math.min(open,close,high)) {
        dates.set(time, { time, open, high, low, close });
      }
    }
    return [...dates.values()].sort((a,b) => a.time.localeCompare(b.time));
  }
  function setupCanvas() {
    const w = Math.max(300, Math.round(container.clientWidth));
    const h = Math.max(260, Math.round(container.clientHeight));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return {w,h};
  }
  function draw() {
    if (!ctx) return;
    const {w,h} = setupCanvas();
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = '#141a29';ctx.fillRect(0,0,w,h);
    if (rows.length < 2) {chartGeometry=null;return;}
    const count = rows.length;
    const left = 56, right = 66, top = 26, bottom = 40;
    const plotWidth = Math.max(80, w-left-right);
    const plotHeight = Math.max(80, h-top-bottom);
    const visibles = Math.min(count, interval==='1d' ? (w < 550 ? 50 : 105) : interval==='1wk' ? 100 : 72);
    const offset = count-visibles;
    const shown = rows.slice(offset);
    const avg20 = movingAverage(rows,20).slice(offset);
    const avg60 = movingAverage(rows,60).slice(offset);
    const prices = shown.flatMap(d=>[d.low,d.high]);
    for(const item of [...avg20,...avg60]) if(item!==null) prices.push(item);
    const lo0 = Math.min(...prices),hi0 = Math.max(...prices);
    const margin = Math.max(.01,(hi0-lo0)*.11);
    const lo=lo0-margin, hi=hi0+margin, span=hi-lo;
    const y = value => top+(hi-value)/span*plotHeight;
    const x = i => left+(i+.5)*plotWidth/visibles;
    ctx.lineWidth=1;ctx.font='12px system-ui';ctx.textAlign='right';
    for(let i=0;i<=5;i++) {
      const price=hi-i*span/5,py=top+(plotHeight*i/5);
      ctx.strokeStyle='#2c3852';ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(w-right+4,py);ctx.stroke();
      ctx.fillStyle='#95a8c6';ctx.fillText(price.toFixed(2),left-8,py+4);
    }
    ctx.textAlign='center';
    for(let i=0;i<=5;i++) {
      const idx=Math.min(visibles-1,Math.round((visibles-1)*i/5)),px=x(idx);
      ctx.strokeStyle='#263248';ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,h-bottom);ctx.stroke();
      ctx.fillStyle='#94a7c6';ctx.fillText(shown[idx].time.slice(5),px,h-15);
    }
    const bar=Math.max(2,Math.min(12,(plotWidth/visibles)*.58));
    shown.forEach((d,i)=> {
      const cx=x(i),up=d.close>=d.open,color=up?'#ef555b':'#29bd93';
      ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=1.3;
      ctx.beginPath();ctx.moveTo(cx,y(d.high));ctx.lineTo(cx,y(d.low));ctx.stroke();
      const y1=y(Math.max(d.open,d.close)),y2=y(Math.min(d.open,d.close));
      ctx.fillRect(cx-bar/2,y1,bar,Math.max(2,y2-y1));
    });
    function line(data,color) {
      ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2;let started=false;
      data.forEach((v,i)=>{if(v===null) {started=false;return;}if(!started){ctx.moveTo(x(i),y(v));started=true;}else ctx.lineTo(x(i),y(v));});
      ctx.stroke();
    }
    line(avg20,'#4f96ff');line(avg60,'#eab308');
    chartGeometry={x,left,top,plotWidth,plotHeight,shown,visibles,w,h};
  }
  function showTip(evt) {
    const g=chartGeometry;
    if(!g){tooltip.style.display='none';return;}
    const rect=canvas.getBoundingClientRect(),mouseX=evt.clientX-rect.left;
    if(mouseX<g.left||mouseX>g.left+g.plotWidth){tooltip.style.display='none';return;}
    const index=Math.max(0,Math.min(g.visibles-1,Math.floor((mouseX-g.left)/g.plotWidth*g.visibles)));
    const d=g.shown[index];
    tooltip.textContent=`${d.time}  開 ${d.open.toFixed(2)}  高 ${d.high.toFixed(2)}  低 ${d.low.toFixed(2)}  收 ${d.close.toFixed(2)}`;
    tooltip.style.display='block';tooltip.style.top='10px';
    tooltip.style.left=Math.min(g.w-310, Math.max(8,mouseX-125))+'px';
  }
  async function load(force=false) {
    const id=++pendingId;
    status.textContent=`正在取得${periodName[interval]} K 線…`;
    buttons.forEach(b=>b.disabled=true);retry.disabled=true;
    try {
      const params=new URLSearchParams({symbol,interval});
      if(force)params.set('refresh','1');
      const resp=await fetch(`${endpoint}?${params}`,{cache:'no-store',credentials:'same-origin'});
      if(!resp.ok) throw new Error(`伺服器 HTTP ${resp.status}`);
      const payload=await resp.json();
      const data=validated(payload);
      if(id!==pendingId)return;
      rows=data;draw();
      if(!rows.length) {
        status.textContent='暫時抓不到這檔股票的歷史開高低收資料。請檢查網路後按「重新載入」；已有的快取仍會保留。';
      } else {
        const label=resp.headers.get('X-Kline-Source');
        const source=label==='cache'?'本機快取':label==='official'?'官方歷史股價':'Yahoo 歷史股價';
        const stale=resp.headers.get('X-Kline-Status')==='stale'?'（使用已保存的離線資料）':'';
        const note=rows.length<20?'｜資料不足 20 期，暫無均線':rows.length<60?'｜MA60 需至少 60 期':'';
        status.textContent=`已顯示 ${rows.length} 筆${periodName[interval]} K 線｜最近交易日 ${rows[rows.length-1].time}｜${source}${stale}${note}`;
      }
    } catch(err) {
      if(id!==pendingId)return;
      rows=[];draw();
      status.textContent=`歷史 K 線載入失敗：${err.message}。請檢查網路連線後按「重新載入」。`;
    } finally {
      if(id===pendingId){buttons.forEach(b=>b.disabled=false);retry.disabled=false;}
    }
  }
  buttons.forEach(button=>button.addEventListener('click',()=> {
    interval=button.dataset.period;
    buttons.forEach(b=>b.classList.toggle('active',b===button));
    load(false);
  }));
  retry.addEventListener('click',()=>load(true));
  canvas.addEventListener('mousemove',showTip);
  canvas.addEventListener('mouseleave',()=>tooltip.style.display='none');
  if(typeof ResizeObserver !== 'undefined') new ResizeObserver(()=>draw()).observe(container);
  else window.addEventListener('resize',draw);
  draw();load(false);
})();
