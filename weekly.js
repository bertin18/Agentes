"use strict";
const $ = sel => document.querySelector(sel);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const labels = {writing:"Preparando roteiro",rendering:"Produzindo mídia",checking:"Verificando arquivos",review:"Para verificar",held:"Em espera",approved:"Aprovado para envio",uploading:"Enviando",private:"Privado confirmado",confirming:"Confirmando no YouTube",scheduled:"Agendado",published:"Publicado",upload_error:"Envio interrompido",adjustment:"Em ajuste"};
const names = {episodio:"Episódio",corte1:"Short 1",corte2:"Short 2"};
const label = key => labels[key] || (key.startsWith("failed_") ? "Produção interrompida" : key);
const money = n => Number(n).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});
const clock = s => Math.floor(s/60)+"min "+Math.floor(s%60)+"s";
const period = date => date.slice(8,10)+"/"+date.slice(5,7)+"/"+date.slice(0,4);
let summary, pack, opened = Date.now(), seq = 0, dirty=false;
async function api(path, data) {
  const options = data ? {method:"POST",headers:{"Content-Type":"application/json","X-Studio-Token":summary.token},body:JSON.stringify(data)} : {};
  const response = await fetch("/api/weekly"+path,{cache:"no-store",...options});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Falha ao carregar.");
  return body;
}
function showError(error) {
  const dest = $("#config").open ? $("#configError") : $("#feedback");
  dest.textContent = error.message;
  dest.scrollIntoView({block:"nearest"});
}
function card(item) {
  const url = "/pacotes/"+pack.id+"/r"+item.version+"/";
  const editable = ["review","held","private","approved"].includes(item.status);
  const input = editable ? "" : "disabled";
  return '<article class="panel piece" data-kind="'+item.kind+'"><div class="row"><h3>'+names[item.kind]+'</h3><span class="tag">'+esc(label(item.status))+'</span></div>'+
    '<video controls preload="metadata" playsinline '+(item.kind==="episodio"?'poster="'+url+'capa.jpg"':'')+' src="'+url+item.kind+'.mp4"></video>'+
    '<p class="meta">'+clock(item.origin.seconds)+' · r'+item.version+(item.kind==="episodio"?' · 16∶9':' · 9∶16 · origem '+clock(item.origin.start)+' a '+clock(item.origin.start+item.origin.seconds)+' (episódio r'+item.origin.version+')')+'</p>'+
    '<label>Título<input data-field="title" maxlength="100" value="'+esc(item.title)+'" '+input+'></label>'+
    '<label>Descrição<textarea data-field="description" maxlength="4900" '+input+'>'+esc(item.description)+'</textarea></label>'+
    '<label>Horário em São Paulo<input type="datetime-local" data-field="slot" value="'+esc(item.slot.slice(0,16))+'" '+input+'></label>'+
    (editable?'<label><input type="checkbox" data-select> Selecionar '+names[item.kind]+'</label>':'')+
    (item.remote?'<a class="link" href="https://studio.youtube.com/video/'+encodeURIComponent(item.remote)+'/edit" target="_blank" rel="noopener">Ver no YouTube Studio</a>':'')+
    (item.error?'<p class="error">'+esc(item.error)+'</p>'+(item.status==="upload_error"?'<button data-resume="'+item.kind+'">Retomar envio</button>':''):'')+'</article>';
}
function metrics() {
  const cost=(pack.elapsed+pack.review_seconds)*pack.channel.hourly_cost/3600;
  let html='<h3>Desempenho do pacote</h3><p>Custo de operação estimado '+money(cost)+' · '+clock(pack.elapsed)+' de produção e '+clock(pack.review_seconds)+' de revisão registrada.</p>';
  for (const days of [7,28]) {
    let revenue=0,count=0;
    const rows=pack.items.map(item=>{
      const r=item.metrics[days];
      if(!r) return "";
      const [views, minutes, avg]=r.totals[0] || [];
      if(r.revenueBRL!=null){revenue+=r.revenueBRL;count++;}
      const drops=(r.retention||[]).slice(1).map(([at,ratio],i)=>({at,drop:r.retention[i][1]-ratio})).sort((a,b)=>b.drop-a.drop);
      return '<li>'+names[item.kind]+' · '+(views??"—")+' visualizações · '+(minutes==null?"—":(minutes/60).toFixed(2))+' h assistidas · duração média '+(avg==null?"—":clock(avg))+(drops[0]?.drop>0?' · maior queda em '+clock(item.origin.seconds*drops[0].at):'')+'</li>';
    }).join("");
    html+='<h4>'+days+' dias</h4>'+(rows?'<ul>'+rows+'</ul>':'<p class="meta">Aguardando dados de publicação.</p>');
    if(count) html+='<p>Receita estimada '+money(revenue)+' ('+count+'/3 peças)'+(count===3?' · saldo após custo '+money(revenue-cost):'')+'</p>';
  }
  return html+'<p class="meta"><a href="https://studio.youtube.com/" target="_blank" rel="noopener">Consultar elegibilidade do canal no YouTube Studio</a> · <a href="https://adsense.google.com/" target="_blank" rel="noopener">Conferir pagamentos recebidos no AdSense</a></p>';
}
function renderPackage() {
  const spec=pack.spec, canReview=pack.phase==="review";
  const canAdjust=!!spec.blocks && (canReview || ["failed_rendering","failed_checking"].includes(pack.phase));
  $("#package").innerHTML='<div class="section"><p class="meta">'+esc(spec.profile.name)+' · Semana de '+period(spec.week)+' · revisão '+pack.version+'</p><h2 class="detailtitle">'+esc(spec.title)+'</h2><p>'+esc(spec.novelty)+'</p><span class="tag">'+esc(label(pack.phase))+'</span></div>'+
    (pack.sync?'<p class="meta">'+esc(pack.sync)+'</p>':'')+(pack.error?'<p class="error">'+esc(pack.error)+'</p><button data-retry>Retomar produção</button>':'')+
    (canReview?'<div class="weekly-pieces">'+pack.items.slice().sort((a,b)=>Object.keys(names).indexOf(a.kind)-Object.keys(names).indexOf(b.kind)).map(card).join("")+'</div>'+
     '<div class="panel"><h3>Decisão de publicação</h3><p>Destino: '+esc(pack.channel.destination_name||"Canal do YouTube ainda não conectado")+' '+esc(pack.channel.destination)+'</p><div class="actions"><button data-all>Selecionar todas</button><button data-mode="hold">Manter em espera</button><button data-mode="private" '+(!pack.channel.destination?'disabled':'')+'>Aprovar envio privado</button><button data-mode="schedule" class="primary" '+(!pack.channel.private_ok?'disabled':'')+'>Aprovar agendamento</button></div></div>'+
     '<details class="panel"><summary>Resultados e custos</summary>'+metrics()+'</details>':'')+
    (canAdjust?'<details class="panel"><summary>Roteiro e ajustes por rodada</summary><form id="adjust"><label>Rodada<select name="block">'+spec.blocks.map((b,i)=>'<option value="'+i+'">'+(i+1)+' · '+esc(b.game)+(pack.manifest.chapters?' · '+clock(pack.manifest.chapters[i].start):'')+'</option>').join("")+'</select></label><label>Fala<textarea name="speech" required maxlength="'+(spec.profile.format==="narrado"?2500:350)+'"></textarea></label><label>Pausa (segundos)<input name="pause" type="number" min=".5" max="3" step=".1" required></label><button>Produzir revisão da rodada</button></form></details>':'')+
    (spec.contexto?'<details class="panel"><summary>Contexto usado pelo roteirista</summary><p class="meta">Roteirista: '+esc(spec.contexto.modelo)+' · Fontes: '+esc(spec.contexto.fontes.join(", ")||"nenhum relatório ainda")+'</p>'+(spec.contexto.aviso?'<p class="error">'+esc(spec.contexto.aviso)+'</p>':'')+(spec.contexto.aplicadas.length?'<ul>'+spec.contexto.aplicadas.map(r=>'<li>'+esc(r)+'</li>').join("")+'</ul>':'<p>Nenhuma recomendação aplicada nesta pauta.</p>')+'</details>':'')+
    '<details class="panel"><summary>Histórico dos agentes</summary><ul>'+pack.history.map(h=>'<li>'+esc(h.detail)+'</li>').join("")+'</ul></details>';
  if(canAdjust) {
    const form=$("#adjust");
    const fill=()=>{const b=spec.blocks[Number(form.elements.block.value)];form.elements.speech.value=b.speech;form.elements.pause.value=b.pause;};
    fill(); form.elements.block.onchange=fill;
    form.onsubmit=e=>{e.preventDefault();action("revise",{block:Number(form.elements.block.value),speech:form.elements.speech.value,pause:Number(form.elements.pause.value)}).catch(showError);};
  }
}
async function load(force=true) {
  const current=++seq;
  const data=await api("");
  const selected=Number(location.hash.slice(1)) || data.packages[0]?.id;
  const detail=selected?await api("/"+selected):null;
  if(current!==seq) return;
  summary=data;
  $("#list").innerHTML='<label>Pacote da semana<select id="choose">'+data.packages.map(p=>'<option value="'+p.id+'" '+(p.id===selected?'selected':'')+'>'+period(p.week)+' · '+esc(data.channels.find(c=>c.id===p.channel)?.profile.name)+' · '+esc(p.topic)+' · '+esc(label(p.phase))+'</option>').join("")+'</select></label>'+data.channels.filter(c=>c.notice).map(c=>'<p class="error">'+esc(c.profile.name)+' · '+esc(c.notice)+'</p>').join("");
  $("#choose").onchange=e=>{location.hash=e.target.value;};
  if(!detail){$("#package").textContent="Nenhum pacote na fila.";return;}
  const changed=!pack || pack.id!==selected || pack.version!==detail.version || pack.phase!==detail.phase || pack.sync!==detail.sync || JSON.stringify(pack.items)!==JSON.stringify(detail.items);
  if(!force && (!changed || dirty || ($("#package").contains(document.activeElement) && pack?.phase==="review"))) return;
  if(!pack || pack.id!==selected || pack.version!==detail.version) opened=Date.now();
  pack=detail;dirty=false;renderPackage();
}
async function action(op, fields={}) {
  $("#feedback").textContent="";
  await api("/"+pack.id+"/"+op,{...fields,version:pack.version});
  opened=Date.now();
  await load();
}
$("#package").onclick=e=>{
  const b=e.target.closest("button");
  if(!b)return;
  if(b.hasAttribute("data-all")){dirty=true;document.querySelectorAll("[data-select]").forEach(c=>c.checked=true);return;}
  if(b.hasAttribute("data-retry")){action("retry").catch(showError);return;}
  if(b.dataset.resume){action("resume-upload",{kind:b.dataset.resume}).catch(showError);return;}
  const mode=b.dataset.mode;
  if(!mode)return;
  const pieces=[...document.querySelectorAll("[data-select]:checked")].map(c=>{
    const node=c.closest(".piece"), kind=node.dataset.kind;
    const value=key=>node.querySelector('[data-field="'+key+'"]').value;
    return {kind,hash:pack.items.find(i=>i.kind===kind).hash,title:value("title"),description:value("description"),slot:value("slot")+":00-03:00",hold:mode==="hold"};
  });
  if(!pieces.length){showError(new Error("Selecione pelo menos uma peça."));return;}
  b.disabled=true;
  action("review",{pieces,mode:mode==="hold"?"private":mode,destination:pack.channel.destination,review_seconds:Math.floor((Date.now()-opened)/1000)}).catch(error=>{b.disabled=false;showError(error);});
};
const form=$("#profile");
$("#package").addEventListener("input",()=>{dirty=true;});
function fillProfile(){
  const item=summary.channels.find(c=>c.id===Number(form.elements.id.value));
  for(const key of ["name","niche","audience","identity"])form.elements[key].value=item?.profile[key]||"";
  form.elements.active.checked=!!item?.active;
  form.elements.hourly_cost.value=item?.hourly_cost||0;
  form.elements.format.value=item?.profile.format || (item?"ritmos":"narrado");
  form.elements.catalog.value=JSON.stringify(item?.profile.catalog || [],null,2);
  form.elements.kids.checked=!!item?.profile.kids;
  $("#sources").hidden=form.elements.format.value!=="narrado";
  $("#account").textContent=item?.destination_name?"Conectado a "+item.destination_name+" · "+item.destination:"Escolha o canal de destino ao autorizar.";
  $("#oauth button").disabled=!item;
}
$("#settings").onclick=()=>{
  if(!summary)return;
  form.elements.id.innerHTML=summary.channels.map(c=>'<option value="'+c.id+'">'+esc(c.profile.name)+'</option>').join("")+'<option value="">Novo perfil</option>';
  form.elements.id.value=String(pack?.channel.id || summary.channels[0].id);
  $("#configError").textContent="";fillProfile();$("#config").showModal();
};
form.elements.id.onchange=fillProfile;
form.elements.format.onchange=()=>{$("#sources").hidden=form.elements.format.value!=="narrado";};
$("#close").onclick=()=>$("#config").close();
form.onsubmit=async e=>{
  e.preventDefault();
  try{
    const data=Object.fromEntries(new FormData(form));
    data.id=Number(data.id)||null;data.active=form.elements.active.checked;data.hourly_cost=Number(data.hourly_cost);
    data.kids=form.elements.kids.checked;data.catalog=data.format==="narrado"?JSON.parse(form.elements.catalog.value):[];
    await api("/profile",data);$("#config").close();await load();
  }catch(err){showError(err);}
};
$("#oauth").onsubmit=async e=>{
  e.preventDefault();
  try{
    const f=e.target.elements, file=f.client.files[0];
    const data=await api("/connect",{channel:Number(form.elements.id.value),client:file?JSON.parse(await file.text()):{},revenue:f.revenue.checked});
    location.assign(data.url);
  }catch(err){showError(err);}
};
window.addEventListener("hashchange",()=>load().catch(showError));
load().catch(showError);
setInterval(()=>{if(!document.hidden && !$("#config").open)load(false).catch(showError);},15000);
