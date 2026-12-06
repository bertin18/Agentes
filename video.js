"use strict";
const VideoStudio = (() => {
  const colors = ["#c6b5fa", "#d5ef98", "#ffac91", "#b9dbea"];

  function dimensions(platform) {
    return platform === "YouTube" ? {width:1280,height:720} : {width:720,height:1280};
  }

  function wrap(ctx, text, width) {
    const rows = [];
    let line = "";
    for (const word of text.split(/\s+/)) {
      if (ctx.measureText(word).width > width) {
        if (line) rows.push(line);
        line = "";
        for (const letter of word) {
          if (ctx.measureText(line + letter).width > width) {rows.push(line); line = "";}
          line += letter;
        }
      } else if (line && ctx.measureText(line + " " + word).width > width) {
        rows.push(line);
        line = word;
      } else line = line ? line + " " + word : word;
    }
    if (line) rows.push(line);
    return rows;
  }

  function frame(ctx, lines, photo, t, seconds) {
    const {width:W,height:H}=ctx.canvas;
    const wide=W>H;
    const left=wide?100:66, textWidth=wide?940:550;
    const progress = Math.min(3.99999, 4*t/seconds);
    const i = Math.floor(progress), phase = progress-i;
    ctx.fillStyle = "#1f1d28"; ctx.fillRect(0,0,W,H);
    if (photo) {
      const scale = Math.max(W/photo.width,H/photo.height)*(1+.055*phase);
      const w = photo.width*scale, h = photo.height*scale;
      ctx.drawImage(photo,(W-w)/2,(H-h)/2,w,h);
      ctx.fillStyle = "rgba(13,12,20,.66)";ctx.fillRect(0,0,W,H);
    } else {
      ctx.save();ctx.translate(W*.82,H*.18);ctx.rotate(phase*.24+i*.47);
      for(let ring=0;ring<7;ring++) {
        ctx.strokeStyle = colors[i]; ctx.globalAlpha=.13; ctx.lineWidth=8;
        const size=125+ring*36;
        ctx.strokeRect(-size/2,-size/2,size,size);
      }
      ctx.restore();
    }
    ctx.fillStyle=colors[i];
    ctx.fillRect(left,wide?100:392,Math.min(110,45+phase*65),9);
    let font=66, rows;
    do {
      ctx.font="bold "+font+"px Arial, sans-serif";
      rows=wrap(ctx,lines[i],textWidth);
      if(rows.length*font*1.15<(wide?425:510) || font<=34) break;
      font-=2;
    } while(true);
    ctx.textBaseline="top";ctx.fillStyle="#fff";
    const height=font*1.15, top=H*.50-rows.length*height/2+12*Math.max(0,1-phase*7);
    rows.forEach((line,n)=>ctx.fillText(line,left,Math.max(wide?135:435,top)+height*n));
    const track=wide?232:133;
    for(let bar=0;bar<4;bar++) {
      ctx.fillStyle="#ffffff50";ctx.fillRect(left+bar*track,H*.80,track-13,5);
      ctx.fillStyle=colors[i];ctx.fillRect(left+bar*track,H*.80,(track-13)*(bar<i?1:bar===i?phase:0),5);
    }
  }

  async function render(job, lines, signal, onProgress) {
    if (!window.MediaRecorder || !HTMLCanvasElement.prototype.captureStream)
      throw Error("Use Chrome ou Edge atualizado para exportar o vídeo.");
    const mime=["video/mp4;codecs=avc1.42E01E","video/mp4","video/webm;codecs=vp9","video/webm;codecs=vp8"].find(t=>MediaRecorder.isTypeSupported(t));
    if(!mime) throw Error("Este navegador não oferece um codificador de vídeo compatível.");
    let photo;
    if(job.photo) {photo=new Image(); photo.src="/media/"+job.id+".jpg";await photo.decode();}
    if(signal.aborted) throw Error("Montagem interrompida.");
    const canvas=document.createElement("canvas");
    Object.assign(canvas,dimensions(job.platform));
    const ctx=canvas.getContext("2d",{alpha:false});
    frame(ctx,lines,photo,0,job.seconds);
    const stream=canvas.captureStream(24);
    try {
      const recorder=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:2400000});
      return await new Promise((resolve,reject)=>{
        let timer, cancelled=false;
        const chunks=[];
        const stop=()=>{cancelled=true; if(recorder.state!=="inactive") recorder.stop();};
        const hidden=()=>{if(document.hidden) stop();};
        function cleanup(){clearInterval(timer);signal.removeEventListener("abort",stop);document.removeEventListener("visibilitychange",hidden);}
        recorder.ondataavailable=e=>{if(e.data.size) chunks.push(e.data);};
        recorder.onerror=()=>{cleanup();reject(Error("O navegador encontrou um erro ao codificar o vídeo."));};
        recorder.onstop=()=>{cleanup();if(cancelled||!chunks.length)reject(Error("Montagem interrompida. Mantenha a aba visível e tente novamente."));else resolve(new Blob(chunks,{type:mime.split(";")[0]}));};
        const start=performance.now();
        recorder.start();
        signal.addEventListener("abort",stop,{once:true});document.addEventListener("visibilitychange",hidden);
        timer=setInterval(()=>{
          const t=(performance.now()-start)/1000;
          frame(ctx,lines,photo,t,job.seconds); onProgress(Math.min(100,Math.round(t/job.seconds*100)));
          if(t>=job.seconds && recorder.state!=="inactive")recorder.stop();
        },1000/24);
        if(document.hidden||signal.aborted)stop();
      });
    } finally {stream.getTracks().forEach(t=>t.stop());}
  }
  return {render,dimensions};
})();

