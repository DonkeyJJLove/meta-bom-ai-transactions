"use strict";

/* Orthographic projection of six process objects. Positions and camera angles
   describe a diagram; event order, field comparisons and ledger reads come
   from the frame supplied by the laboratory. */
window.MetaProcessScene = (() => {
  const TAU = 2 * Math.PI;
  const MINT = "#8ff2cf", AQUA = "#67cdd2", ICE = "#d7f4e9", AMBER = "#ffc27a";
  const muted = "#729eaa";
  const defaultLabels = ["Mandat", "Wniosek", "Dyspozycja", "Bramka M7", "Księga", "Świadek"];
  const wide = [[-3.54,.57,-.85],[-2.28,.48,.94],[-.86,.64,1.08],[.44,.70,-.33],[1.98,.47,.60],[3.14,.70,-1.20]];
  const narrow = [[-1.17,.46,-2.14],[1.05,.45,-2.08],[-1.15,.52,.04],[1.02,.60,.10],[-1.11,.42,2.25],[1.04,.66,2.21]];
  const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n));
  const pt = (o,x,y,z) => [o[0]+x,o[1]+y,o[2]+z];
  const lerp = (a,b,t) => a.map((v,i) => v+(b[i]-v)*t);
  const bezier = (a,b,c,d,t) => lerp(lerp(lerp(a,b,t),lerp(b,c,t),t),lerp(lerp(b,c,t),lerp(c,d,t),t),t);
  const rgba = (hex,a) => "rgba("+[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)).join(",")+","+a+")";
  const ring = (get,n=48) => Array.from({length:n+1},(_,i)=>get(TAU*i/n));

  function mount(canvas, options = {}) {
    const ctx = canvas.getContext("2d");
    const labels = Array.isArray(options.labels) && options.labels.length === 6
      && options.labels.every(label => typeof label === "string" && label.trim()) ? options.labels : defaultLabels;
    if (!ctx) return null;
    let width=0,height=0,dpr=1, small=false, positions=wide;
    let yaw=-.30, pitch=.57, zoom=1, view="iso";
    let scale=1, originX=0, originY=0, hits=[], raf=0, alive=true, inView=true;
    let frame = {step:0,focus:0,mode:"simulation",scenario:"approved"};
    let drag=null, animationStart=0;
    const reduced=matchMedia("(prefers-reduced-motion: reduce)");
    const palettes = [
      ["#316968","#153a43","#215454","#38776d"],
      ["#245164","#183b4c","#2f646a","#42858b"],
      ["#2c6d64","#164c4a","#30918a","#347e75"],
      ["#3c776e","#163c46","#245b5b","#467e76"],
      ["#355b68","#213f4b","#386a6f","#315963"],
      ["#376e74","#1b4352","#295f62","#357776"]
    ];

    function projected(p) {
      const c=Math.cos(yaw),s=Math.sin(yaw), cp=Math.cos(pitch),sp=Math.sin(pitch);
      const x=p[0]*c+p[2]*s, z=-p[0]*s+p[2]*c;
      return [x, z*sp-p[1]*cp, z*cp+p[1]*sp];
    }
    function pixel(p) {const [x,y]=projected(p);return [originX+x*scale,originY+y*scale];}
    function fit() {
      const marginX=small?21:35, marginY=small?18:22;
      const corners=positions.flatMap(p=>[-.44,.44].flatMap(x=>[-.55,.56].flatMap(y=>[-.44,.44].map(z=>projected(pt(p,x,y,z))))));
      const xs=corners.map(p=>p[0]),ys=corners.map(p=>p[1]);
      const l=Math.min(...xs),r=Math.max(...xs),t=Math.min(...ys),b=Math.max(...ys);
      scale=Math.min((width-2*marginX)/(r-l),(height-2*marginY-24)/(b-t),small?92:130)*zoom;
      originX=width/2-(l+r)*scale/2; originY=(height-8)/2-(t+b)*scale/2;
    }
    function stroke(points,color,weight=1,dash=[]) {
      if(points.length<2)return;
      ctx.beginPath();
      points.forEach((p,i)=>{const [x,y]=pixel(p);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});
      ctx.lineWidth=weight;ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([]);
    }
    function pane(points,fill,edge="transparent",weight=.85) {
      ctx.beginPath(); points.forEach((p,i)=>{const [x,y]=pixel(p);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});
      ctx.closePath();ctx.fillStyle=fill;ctx.fill();
      if(edge!=="transparent"){ctx.strokeStyle=edge;ctx.lineWidth=weight;ctx.stroke();}
    }
    function dot(p,r,color) {const [x,y]=pixel(p);circle(x,y,r,color);}
    function circle(x,y,r,color) {ctx.beginPath();ctx.arc(x,y,r,0,TAU);ctx.fillStyle=color;ctx.fill();}
    function halo(x,y,r,color,opacity) {
      const g=ctx.createRadialGradient(x,y,0,x,y,r);
      g.addColorStop(0,rgba(color,opacity));g.addColorStop(.48,rgba(color,opacity*.32));g.addColorStop(1,rgba(color,0));
      ctx.fillStyle=g;ctx.fillRect(x-r,y-r,r*2,r*2);
    }
    function sortFaces(faces) {
      return faces.sort((a,b)=>averageDepth(a.points)-averageDepth(b.points));
    }
    function averageDepth(points){return points.reduce((sum,p)=>sum+projected(p)[2],0)/points.length;}
    function hRing(p,r,y=0,n=50) {return ring(a=>pt(p,r*Math.cos(a),y,r*Math.sin(a)),n);}
    function prism(p,rx,rz,low,high,n,palette,edge,spin=Math.PI/4) {
      const shape=y=>Array.from({length:n},(_,i)=>pt(p,rx*Math.cos(spin+TAU*i/n),y,rz*Math.sin(spin+TAU*i/n)));
      const top=shape(high), bottom=shape(low);
      const faces=top.map((a,i)=>{const j=(i+1)%n;return {points:[a,top[j],bottom[j],bottom[i]],fill:palette[i%3]};});
      faces.push({points:top,fill:palette[3]});
      sortFaces(faces).forEach(f=>pane(f.points,f.fill,edge));
      return top;
    }
    function mandate(p,edge) {
      const palette=palettes[0];
      for(const y of [-.19,-.06,.08]){
        const top=prism(p,.48,.37,y,y+.055,4,palette,rgba(edge,.84));
        if(y>.01){
          stroke([lerp(top[0],top[1],.25),lerp(top[3],top[2],.25)],rgba(ICE,.85),1.35);
          for(const t of [.45,.60,.74])stroke([lerp(top[0],top[1],t),lerp(lerp(top[0],top[1],t),lerp(top[3],top[2],t),t===.74?.48:.76)],rgba(edge,.74),1.05);
        }
      }
    }
    function faceted(p,r,h,edge,palette,twist=.4) {
      const belt=Array.from({length:6},(_,i)=>pt(p,r*Math.cos(i*TAU/6+twist),0,r*Math.sin(i*TAU/6+twist)));
      const faces=[];
      for(let i=0;i<6;i++){
        const j=(i+1)%6;
        faces.push({points:[pt(p,0,h,0),belt[i],belt[j]],fill:palette[i%4]},
                   {points:[pt(p,0,-h,0),belt[i],belt[j]],fill:palette[(i+1)%3]});
      }
      sortFaces(faces).forEach(f=>pane(f.points,f.fill,rgba(edge,.65)));
    }
    function request(p,edge) {
      const center=pt(p,0,.075,0);
      const vertices=[pt(p,-.31,-.13,-.15),pt(p,.30,-.11,-.13),pt(p,-.06,-.11,.29),pt(p,.06,.26,.01)];
      for(let i=0;i<vertices.length;i++) {
        for(let j=0;j<i;j++)stroke([vertices[i],vertices[j]],rgba(edge,.55),1.1);
        stroke([center,vertices[i]],rgba(edge,.64));
      }
      faceted(center,.13,.16,edge,palettes[1]);
      vertices.sort((a,b)=>projected(a)[2]-projected(b)[2]).forEach(v=>{faceted(v,.075,.09,edge,palettes[1]);dot(v,1.5,ICE);});
    }
    function transfer(p,edge,mutated) {
      prism(p,.36,.34,-.23,-.18,6,palettes[2],rgba(edge,.50));
      const g=pt(p,0,.05,0);
      faceted(g,.26,.31,edge,mutated?["#6d5940","#4f4334","#8d714a","#a78558"]:palettes[2]);
      stroke(hRing(g,.33,0,6),rgba(edge,.84),1.25);
      if(mutated) {
        stroke([pt(g,.01,.19,.19),pt(g,-.085,.07,.245),pt(g,.04,0,.26),pt(g,-.025,-.12,.15)],"#ffe4b5",1.7);
      }
    }
    function gate(p,edge,blocked,held) {
      const outer=.43, inner=.32, sn=.52, cs=Math.sqrt(1-sn*sn);
      const at=(x,y,z)=>pt(p,cs*x-sn*z,y,sn*x+cs*z);
      const radial=(x,r,t)=>at(x,r*Math.cos(t),r*Math.sin(t));
      const rim=(x,r)=>ring(t=>radial(x,r,t));
      const face=projected(at(.1,0,0))[2]>projected(p)[2]?.095:-.095;
      const shell=[];
      for(let i=0;i<42;i++){
        const a=TAU*i/42,b=TAU*(i+1)/42;
        shell.push({points:[radial(-.095,outer,a),radial(-.095,outer,b),radial(.095,outer,b),radial(.095,outer,a)],fill:i%7===0?"#64877c":"#294c54"});
        shell.push({points:[radial(face,outer,a),radial(face,outer,b),radial(face,inner,b),radial(face,inner,a)],fill:i%7===0?"#95cbb6":"#406c69"});
      }
      sortFaces(shell).forEach(f=>pane(f.points,f.fill));
      for(const x of [-.095,.095])stroke(rim(x,outer),rgba(edge,.82),1.25);
      stroke(rim(face,inner),rgba(edge,1),1.5);
      pane(rim(face*.85,inner-.025),rgba(blocked?AMBER:AQUA,blocked?.24:.14));
      stroke([pt(p,0,-.42,0),pt(p,0,-.54,0)],rgba(edge,.7),2);
      if(held){
        for(const z of [-.075,.075])stroke([at(face,-.14,z),at(face,.14,z)],AMBER,2);
      } else if(blocked){
        for(const a of [-1,1])stroke([at(face,-.14,-a*.14),at(face,.14,a*.14)],AMBER,1.8);
      }
    }
    function ledger(p,edge) {
      for(const y of [-.22,-.09,.04]) {
        prism(p,.32,.32,y,y+.085,12,palettes[4],rgba(edge,.58),0);
        stroke(hRing(p,.31,y+.086,12),rgba(edge,.70),.9);
      }
      const col=Number.isInteger(frame.entries)&&frame.entries>0?MINT:edge;
      const a=pt(p,-.11,.132,-.12), b=pt(p,.15,.132,-.12);
      for(const z of [0,.09,.18])stroke([pt(a,0,0,z),pt(b,0,0,z)],rgba(col,.85),1.05);
    }
    function witness(p,edge) {
      const q=pt(p,0,.02,0),r=.29;
      for(const angle of [0,TAU/3,2*TAU/3])stroke([pt(p,.12*Math.cos(angle),-.19,.12*Math.sin(angle)),pt(p,.27*Math.cos(angle),-.37,.27*Math.sin(angle))],rgba(edge,.76),1.5);
      const [x,y]=pixel(q);circle(x,y,r*scale,"#143943");halo(x-r*scale*.22,y-r*scale*.28,r*scale*.96,edge,.23);
      for(const lat of [-.78,-.39,0,.39,.78]){
        stroke(hRing(q,Math.cos(lat)*r,Math.sin(lat)*r),rgba(edge,lat===0?.78:.4),.9);
      }
      for(let j=0;j<5;j++){
        const t=j*Math.PI/5;
        stroke(ring(a=>pt(q,r*Math.sin(a)*Math.cos(t),r*Math.cos(a),r*Math.sin(a)*Math.sin(t))),rgba(edge,.39),.8);
      }
      stroke(ring(a=>pt(q,r*1.27*Math.cos(a),r*.40*Math.sin(a),r*1.22*Math.sin(a))),rgba(edge,.9),1.16);
      dot(pt(q,0,.10,r*.93),2,ICE);
    }

    function background() {
      const grad=ctx.createLinearGradient(0,0,width*.75,height);
      grad.addColorStop(0,"#0b232d");grad.addColorStop(.55,"#0a2029");grad.addColorStop(1,"#0b1b25");
      ctx.fillStyle=grad;ctx.fillRect(0,0,width,height);
      halo(width*.52,height*.52,Math.max(width,height)*.52,"#28797b",.13);
      const span=small?[2.5,3.3]:[4.25,2.55];
      for(let i=-Math.floor(span[0]*4);i<=Math.floor(span[0]*4);i++){
        const x=i/4;stroke([[x,-.12,-span[1]],[x,-.12,span[1]]],rgba(AQUA,i%4===0?.125:.056),i%4===0?.8:.55);
      }
      for(let i=-Math.floor(span[1]*4);i<=Math.floor(span[1]*4);i++){
        const z=i/4;stroke([[-span[0],-.12,z],[span[0],-.12,z]],rgba(AQUA,i%4===0?.125:.056),i%4===0?.8:.55);
      }
      for(let a=-Math.floor(span[0]);a<=span[0];a++)for(let b=-Math.floor(span[1]);b<=span[1];b++)dot([a,-.12,b],1,rgba(AQUA,.27));
    }
    function route(a,b,lift) {
      const c=lerp(a,b,.29),d=lerp(a,b,.71);
      c[1]+=lift;d[1]+=lift;
      return t=>bezier(a,c,d,b,t);
    }
    function link(a,b,lift,color,dashed,active,clock,arrowAt=.66) {
      const at=route(a,b,lift),ps=Array.from({length:31},(_,i)=>at(i/30));
      stroke(ps,rgba(color,active?.21:.055),active?4.5:3);
      stroke(ps,rgba(color,active?.9:.34),active?1.7:1,dashed?[4,5]:[]);
      const [x,y]=pixel(at(arrowAt)),[ox,oy]=pixel(at(arrowAt-.02));
      const rot=Math.atan2(y-oy,x-ox),r=active?5:4;
      ctx.beginPath();ctx.moveTo(x,y);
      for(const angle of [rot+2.57,rot-2.57])ctx.lineTo(x+Math.cos(angle)*r,y+Math.sin(angle)*r);
      ctx.closePath();ctx.fillStyle=rgba(color,active?.94:.66);ctx.fill();
      if(active && !reduced.matches && clock<1){const [ux,uy]=pixel(at(.16+.65*clock));halo(ux,uy,6,color,.6);circle(ux,uy,2.15,color);}
    }
    function drawEvidenceLinks(point) {
      const styles = {
        comparison: [MINT, []],
        unresolved: [AMBER, [5, 5]],
        design: ["#9bd1fb", [2, 4]]
      };
      for (const [from, to, kind] of options.evidenceLinks) {
        const [color, dash] = styles[kind];
        const selected = frame.focus === from || frame.focus === to;
        const at = route(point(from), point(to), .13 + Math.abs(to - from) * .09);
        const path = Array.from({length: 31}, (_, i) => at(i / 30));
        stroke(path, rgba(color, selected ? .90 : .41), selected ? 1.9 : 1.1, dash);
      }
    }
    function drawLabels(nodes,issueStage,uncertain) {
      const boxes=[];
      const objects=nodes.map(n=>({x:n.x-scale*.27,y:n.y-scale*.25,w:scale*.54,h:scale*.5}));
      const overlaps=(a,b)=>Math.max(0,Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y));
      const font=small?11:width<650?12:13;
      ctx.font="600 "+font+"px system-ui, sans-serif";
      for(const n of nodes){
        const text=labels[n.i],tag=n.i===issueStage?(uncertain?"? ":"Δ "):"", word=tag+text;
        const w=Math.ceil(ctx.measureText(word).width)+16,h=font+9;
        const d=clamp(scale*(n.i===3?.43:.35),12,46), hGap=7;
        const directions=n.i===5||n.i===0||n.i===3?
          [[0,-1],[0,1],[.78,-.86],[-.78,-.86],[1,0],[-1,0]]:
          [[0,1],[0,-1],[.78,1],[-.78,1],[1,0],[-1,0]];
        let best=null,cost=Infinity;
        for(const [rank,[dx,dy]] of directions.entries()){
          for(const delta of [0,12,24]){
            const cx=n.x+dx*(w/2+d+delta),cy=n.y+dy*(h/2+d+hGap+delta);
            const rect={x:clamp(cx-w/2,4,width-w-4),y:clamp(cy-h/2,4,height-h-4),w,h};
            const penalty=boxes.reduce((s,b)=>s+overlaps(rect,b)*12,0)+objects.reduce((s,b)=>s+overlaps(rect,b)*2,0)+
              Math.abs(rect.x-(cx-w/2))+Math.abs(rect.y-(cy-h/2))+delta*.5+rank*.7;
            if(penalty<cost){best=rect;cost=penalty;}
          }
        }
        boxes.push({...best,x:best.x-3,y:best.y-2,w:best.w+6,h:best.h+4});
        const edgeX=clamp(n.x,best.x+4,best.x+w-4),edgeY=clamp(n.y,best.y+1,best.y+h-1);
        const col=n.i===issueStage?AMBER:n.i===frame.focus?MINT:ICE;
        ctx.beginPath();ctx.moveTo(n.x,n.y);ctx.lineTo(edgeX,edgeY);ctx.strokeStyle=rgba(col,.35);ctx.lineWidth=.8;ctx.stroke();
        ctx.beginPath();ctx.roundRect(best.x,best.y,w,h,4);ctx.fillStyle=n.i===frame.focus?"#153a3d":"#0a232c";ctx.fill();
        ctx.strokeStyle=rgba(col,n.i===frame.focus?.68:.25);ctx.lineWidth=.9;ctx.stroke();
        ctx.textBaseline="middle";ctx.fillStyle=col;ctx.fillText(word,best.x+8,best.y+h/2+.5);
        hits.push({i:n.i,cx:n.x,cy:n.y,r:Math.max(14,scale*.39),...best});
      }
    }
    function render(ts) {
      raf=0;
      if(!alive||!inView||document.hidden||width<5||height<5)return;
      fit();ctx.setTransform(dpr,0,0,dpr,0,0);ctx.lineCap="round";ctx.lineJoin="round";
      background();hits=[];
      const simulated=frame.mode==="simulation";
      const explicitDelta=Array.isArray(frame.changedFields) && frame.changedFields.length>0;
      const modeledDelta=simulated && !options.generic && frame.step>=2 && ["recipient","amount","combined"].includes(frame.scenario);
      const issueStage=[1,2].includes(frame.issueStage) ? frame.issueStage : (explicitDelta || modeledDelta ? 2 : -1);
      const uncertain=["missing","copy"].includes(frame.issueKind);
      const d=String(frame.decision||"").toUpperCase();
      const blocked=d==="DENY"||d==="BLOCKED"||d==="HOLD";
      const colors=positions.map((_,i)=>i===issueStage||i===3&&blocked?AMBER:i===frame.focus?MINT:i===0||i===5?AQUA:"#8cc4bb");
      const nodes=positions.map((p,i)=>{const [x,y]=pixel(p);return {p,i,x,y,depth:projected(p)[2]};});
      for(const n of nodes){
        const base=[n.p[0],-.105,n.p[2]],sel=n.i===frame.focus;
        pane(hRing(base,.44),rgba(colors[n.i],sel?.14:.045));
        stroke(hRing(base,sel?.46:.37),rgba(colors[n.i],sel?.74:.32),sel?1.45:.8);
        if(sel)stroke(hRing(base,.52),rgba(colors[n.i],.3),.8,[2,5]);
        stroke([pt(base,0,.02,0),pt(n.p,0,-.2,0)],rgba(colors[n.i],.33),1,[2,3]);
      }
      const clock=clamp((ts-animationStart)/1200,0,1);
      const point=(i)=>pt(positions[i],0,.02,0);
      if (options.evidenceLinks) {
        drawEvidenceLinks(point);
      } else {
        link(point(0),point(3),small?.27:.70,AQUA,true,frame.step===3,clock,.76);
        if(!options.generic && frame.step===5 && frame.verdict){
          link(point(0),point(5),small?.34:.44,"#9bd1fb",true,true,clock,.82);
        }
        for(let i=0;i<5;i++){
          const active=frame.step===i+1 && (i!==4 || Number.isInteger(frame.entries));
          let color=issueStage>=0&&(i===issueStage-1||i===issueStage)?AMBER:i===4?"#9bd1fb":MINT;
          // The ledger remains readable after a denial. The gate-to-ledger edge
          // represents an actual write only for a posted transaction.
          const write=i!==3||((d==="COMMITTED"||d==="ALLOW") && Number.isInteger(frame.entries) && frame.entries>0);
          if(i===3&&!write)color=muted;
          link(point(i),point(i+1),small?.17:.24,color,i===4||!write||color===AMBER,active&&write,clock);
        }
      }
      for(const n of nodes.sort((a,b)=>a.depth-b.depth)){
        const edge=colors[n.i];
        if(n.i===frame.focus)halo(n.x,n.y,Math.max(20,scale*.57),edge,.22);
        switch(n.i){
          case 0:mandate(n.p,edge);break;
          case 1:request(n.p,edge);break;
          case 2:transfer(n.p,edge,issueStage===2&&!uncertain);break;
          case 3:gate(n.p,edge,blocked,d==="HOLD");break;
          case 4:ledger(n.p,edge);break;
          case 5:witness(n.p,edge);break;
        }
      }
      drawLabels(nodes.sort((a,b)=>a.i-b.i),issueStage,uncertain);
      if(!options.evidenceLinks&&clock<1&&!reduced.matches)schedule();
    }
    function schedule(){if(alive&&inView&&!document.hidden&&!raf)raf=requestAnimationFrame(render);}
    function setView(name) {
      view=["top","front","iso"].includes(name)?name:"iso";zoom=1;
      [yaw,pitch]=view==="top"?[0,1.38]:view==="front"?[0,small?.62:.27]:small?[-.11,.86]:[-.32,.61];
      schedule();
    }
    function resize() {
      const box=canvas.getBoundingClientRect();width=box.width;height=box.height;
      const nextSmall=width<480;
      if(small!==nextSmall){small=nextSmall;positions=small?narrow:wide;if(view!=="free")setView(view);}
      dpr=Math.min(2,window.devicePixelRatio||1);
      const w=Math.max(1,Math.round(width*dpr)),h=Math.max(1,Math.round(height*dpr));
      if(canvas.width!==w)canvas.width=w;if(canvas.height!==h)canvas.height=h;
      schedule();
    }
    function local(e){const box=canvas.getBoundingClientRect();return [e.clientX-box.left,e.clientY-box.top];}
    function pick(x,y){
      const hit=hits.find(h=>x>=h.x&&y>=h.y&&x<=h.x+h.w&&y<=h.y+h.h)||
        hits.filter(h=>Math.hypot(x-h.cx,y-h.cy)<=h.r).sort((a,b)=>Math.hypot(x-a.cx,y-a.cy)-Math.hypot(x-b.cx,y-b.cy))[0];
      if(hit)options.onPick?.(hit.i);
    }
    function down(e){if(e.button!==0||!e.isPrimary)return;const [x,y]=local(e);drag={id:e.pointerId,x,y,yaw,pitch,moved:false};}
    function move(e){
      if(!drag||drag.id!==e.pointerId)return;
      const [x,y]=local(e),dx=x-drag.x,dy=y-drag.y;
      if(!drag.moved){
        if(Math.hypot(dx,dy)<5)return;
        if(e.pointerType==="touch"&&Math.abs(dy)>Math.abs(dx)){drag=null;return;}
        drag.moved=true;canvas.setPointerCapture(e.pointerId);view="free";options.onCamera?.("free");
      }
      yaw=drag.yaw+dx*.006;pitch=clamp(drag.pitch+dy*.005,.18,1.45);schedule();
    }
    function up(e){if(!drag||drag.id!==e.pointerId)return;if(!drag.moved)pick(...local(e));finish();}
    function finish(){if(drag&&canvas.hasPointerCapture(drag.id))canvas.releasePointerCapture(drag.id);drag=null;}
    function wheel(e){if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();zoom=clamp(zoom*Math.exp(-e.deltaY*.002),.76,1.24);schedule();}
    function visibility(){if(!document.hidden)schedule();}
    const events={pointerdown:down,pointermove:move,pointerup:up,pointercancel:finish,lostpointercapture:finish};
    for(const [name,fn] of Object.entries(events))canvas.addEventListener(name,fn);
    canvas.addEventListener("wheel",wheel,{passive:false});
    document.addEventListener("visibilitychange",visibility);reduced.addEventListener("change",schedule);
    const ro=new ResizeObserver(resize);ro.observe(canvas);
    const io=new IntersectionObserver(([entry])=>{inView=entry.isIntersecting;if(inView)schedule();});io.observe(canvas);
    resize();setView("iso");
    return {
      setFrame(update){frame={...frame,...update};animationStart=performance.now();schedule();},
      setView,
      dispose(){
        alive=false;cancelAnimationFrame(raf);ro.disconnect();io.disconnect();finish();
        for(const [name,fn] of Object.entries(events))canvas.removeEventListener(name,fn);
        canvas.removeEventListener("wheel",wheel);document.removeEventListener("visibilitychange",visibility);reduced.removeEventListener("change",schedule);
      }
    };
  }
  return {mount};
})();
