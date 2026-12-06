"use strict";
const $=s=>document.querySelector(s);
const main=$("#main"), dialog=$("#dialog"), form=$("#brief");
const states={writing:"Escrevendo",review:"Em revisão",rendering:"Em montagem",done:"Concluído",failed:"Falha no roteiro"};
const labels=["Gancho","Contexto","Revelação","Chamada final"];
let state={jobs:[],events:[],access:{},sectors:[],agents:[],roles:{}};
let signature="", session="", rendering=null, refreshRequest, briefVersion=0;
const drafts=new Map();
let conversationData=null;
const remoteComments=new Map();
const activityFilter={sector:"",agent:""};
const dashboardFilter={format:"channel",stage:"all"};
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const route=()=>location.hash.slice(1)||"painel";
const jobLink=j=>"#video/"+j.id;
let toastTimer;
function notify(msg){const t=$("#toast");t.textContent=msg;t.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,5500);}
async function api(path,data,extra={}){
  const opts=data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Studio-Token":session,...extra},body:data instanceof Blob?data:JSON.stringify(data)};
  const response=await fetch(path,opts);
  const value=await response.json();
  if(!response.ok)throw Error(value.error||"Falha na solicitação.");
  return value;
}
async function refresh(force=false){
  if(refreshRequest){
    if(!force)return;
    await refreshRequest;
    return refresh(true);
  }
  refreshRequest=loadState(force);
  await refreshRequest;
}
async function loadState(force){
  try{
    const next=await api("/api/state");session=next.token;
    const page=route();
    const id=/^video\/(\d+)$/.exec(page)?.[1];
    const history=id && next.jobs.some(j=>j.id===Number(id)) ? await api("/api/jobs/"+id+"/conversation") : null;
    if(route()!==page)return;
    conversationData=history;
    const key=JSON.stringify([next,history,page]);
    state=next;
    // Keep the caret and filter focus when background updates arrive.
    const focus=document.activeElement;
    const editing=main.contains(focus) && focus.matches("textarea, select, video");
    if(force || (key!==signature && !editing)){
      signature=key;
      draw();
    }
  }catch(e){if(!session)main.textContent="Painel indisponível. Confira se o servidor local está em execução.";else if(force)notify(e.message);}
  finally{refreshRequest=undefined;}
}
function detail(j){
  if(!j)return '<a href="#setor/video">Voltar a Vídeo</a><p>Produção não encontrada.</p>';
  const draft=drafts.get(j.id);
  const editing=j.state==="review", lines=draft?.lines||j.script;
  const stale=draft && (draft.version!==j.version || !editing);
  const meterValue=rendering?.id===j.id ? rendering.pct : 0;
  const ext=j.file?.split(".").pop();
  const {width,height}=VideoStudio.dimensions(j.platform);
  const wide=width>height;
  const text=lines.map((s,i)=>'<label>'+String(i+1).padStart(2,"0")+' · '+labels[i]+' <small>('+i*j.seconds/4+'–'+(i+1)*j.seconds/4+' s)</small>'+(editing?'<textarea rows="2" maxlength="135" data-line="'+i+'">'+esc(s)+'</textarea>':'<p class="notes">'+esc(s)+'</p>')+'</label>').join("");
  return '<a class="back" href="#setor/video">← Produções</a><div><span class="tag '+j.state+'">'+states[j.state]+'</span></div><h1 class="detailtitle">'+esc(j.topic)+'</h1><div class="meta">'+esc(j.platform)+' · '+j.seconds+' segundos · '+width+' × '+height+' · '+(j.model?'IA local / '+esc(j.model):'Molde local editável')+'</div>'+
    '<ul class="assignments" aria-label="Agentes da produção">'+CompanyViews.assignments(state,j)+'</ul>'+
    '<p class="stage"><b>Próxima ação</b> · '+nextAction(j)+'</p>'+
    (j.state==="writing" && j.paperclip_enabled?'<button id="redispatch">Reencaminhar ao roteirista</button>':'')+
    '<div class="details"><section class="panel" id="scriptPanel" data-version="'+(draft?.version??j.version)+'"><h2>Roteiro'+(j.version?' · v'+j.version:'')+'</h2>'+(j.error?'<p class="error">'+esc(j.error)+'</p>':'')+(text||'<p class="stage muted">Aguardando a entrega das cenas pelo roteirista.</p>')+
    (stale?'<p>O roteiro mudou em outra sessão. Copie suas alterações antes de carregar a versão atual.</p><button id="discard">Carregar versão atual</button>':editing?'<div class="actions"><button id="save">Salvar edição</button><button id="revise">Pedir ajuste</button><button class="primary" id="approve">Aprovar e montar →</button></div>':j.state==="failed"?'<button id="retry">Tentar roteiro novamente</button>':'')+
    '</section><aside class="panel"><h2>Vídeo '+(wide?'horizontal':'vertical')+'</h2>'+
    (j.file?'<video controls playsinline src="/media/'+encodeURIComponent(j.file)+'"></video><a class="button" download="corte-'+j.id+'.'+esc(ext)+'" href="/media/'+encodeURIComponent(j.file)+'">Baixar '+esc(ext.toUpperCase())+' ↓</a>':
    '<div class="preview '+(wide?'landscape':'')+'">'+esc(lines[0]||j.topic)+'</div><p class="meta">'+(j.state==="rendering"?'Montagem em andamento. Mantenha esta aba visível.':'Cartelas animadas com texto e foto opcional, sem áudio.')+'</p>'+
    (j.state==="rendering"?'<progress class="meter" aria-label="Progresso da montagem" max="100" value="'+meterValue+'"></progress>':''))+'</aside></div>'+
    conversationView(j);
}

function nextAction(j){
  const name=id=>esc(state.agents.find(a=>a.id===id)?.name);
  return ({writing:name(j.roteirista_id)+" prepara o roteiro",review:"Você revisa o roteiro",
    rendering:name(j.produtor_id)+" monta o vídeo",done:"Vídeo disponível para download",
    failed:"Você pode retomar a escrita"})[j.state];
}

function conversationView(j){
  if(!conversationData)return '<p>Carregando conversa…</p>';
  const {messages,versions}=conversationData;
  const pending=messages.filter(m=>m.pending);
  const error=pending.find(m=>m.sync_error)?.sync_error;
  const link=j.paperclip_issue ? '<a class="link" href="http://127.0.0.1:3100/issues/'+encodeURIComponent(j.paperclip_issue)+'" target="_blank" rel="noreferrer">Abrir tarefa no Paperclip ↗</a>' : '';
  const status=j.paperclip_enabled ? '<p class="meta">'+(error?esc(error):pending.length?'Sincronização pendente com o Paperclip':'Sincronizado com o Paperclip')+' '+link+'</p>' : '';
  const comments=remoteComments.get(j.id);
  const incoming=j.paperclip_issue ? '<button id="load-comments">Consultar comentários no Paperclip</button>'+
    (comments ? comments.length ? '<ul class="messages">'+comments.map((c,i)=>'<li><p class="message-body">'+esc(c.body)+'</p>'+
      (j.state==="review"?'<button data-feedback="'+i+'">Usar no pedido de ajuste</button>':'')+'</li>').join("")+'</ul>':'<p>Nenhum comentário adicional no Paperclip.</p>':'') : '';
  const timeline=messages.map(m=>'<li><b>'+esc(m.sender)+' → '+esc(m.recipient)+'</b><small> · '+(m.version?'v'+m.version:'Briefing')+' · '+new Date(m.stamp*1000).toLocaleString("pt-BR")+'</small><p class="message-body">'+esc(m.body)+'</p></li>').join("");
  const snapshots=versions.map(v=>'<details><summary>Versão '+v.number+' · '+esc(v.author)+'</summary><ol>'+v.script.map(s=>'<li>'+esc(s)+'</li>').join("")+'</ol></details>').join("");
  return '<section class="panel"><h2>Conversa da produção</h2>'+status+(timeline?'<ol class="messages">'+timeline+'</ol>':CompanyViews.feed(state,state.events.filter(e=>e.job===j.id)))+incoming+'</section>'+
    (snapshots?'<section class="panel"><h2>Versões do roteiro</h2>'+snapshots+'</section>':'');
}
function draw(){
  const [page,id]=route().split("/");
  const nav=page==="video" ? "setor/video" : page==="agente" ? "equipe" : route();
  for(const link of document.querySelectorAll("nav a")){
    const selected=link.hash==="#"+nav;
    link.classList.toggle("sel",selected);
    if(selected)link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  if(page==="equipe")main.innerHTML=CompanyViews.team(state);
  else if(page==="atividade")main.innerHTML=CompanyViews.activity(state,activityFilter);
  else if(page==="setor")main.innerHTML=CompanyViews.sectorPage(state,state.sectors.find(s=>s.id===id));
  else if(page==="agente")main.innerHTML=CompanyViews.agentPage(state,state.agents.find(a=>a.id===Number(id)));
  else if(page==="video")main.innerHTML=detail(state.jobs.find(j=>j.id===Number(id)));
  else main.innerHTML=CompanyViews.overview(state,dashboardFilter);
}
async function openBrief(platform="YouTube"){
  const version=++briefVersion;
  form.reset();$("#formError").textContent="";const select=form.elements.model;
  form.elements.platform.value=platform;
  select.innerHTML='<option value="">Molde local editável</option>';$("#modelInfo").textContent="Usa seu gancho e suas notas. Para escrever com IA, habilite Ollama em Equipe e acessos.";
  dialog.showModal();
  if(state.access.ollama){
    try{
      const result=await api("/api/models");
      if(version!==briefVersion || !dialog.open)return;
      for(const m of result.models)select.add(new Option("Ollama · "+m,m));
      $("#modelInfo").textContent=result.models.length?"Escolha um modelo instalado para escrever com IA.":"Nenhum modelo local encontrado no Ollama.";
    }catch(e){if(version===briefVersion && dialog.open)$("#modelInfo").textContent=e.message;}
  }
}
async function photoData(file){
  if(!file?.size)return "";
  if(file.size>20_000_000)throw Error("Escolha uma imagem com até 20 MB.");
  const img=new Image(), url=URL.createObjectURL(file);
  try{img.src=url;await img.decode();const s=Math.min(1,1200/Math.max(img.width,img.height));const c=document.createElement("canvas");c.width=Math.max(1,Math.round(img.width*s));c.height=Math.max(1,Math.round(img.height*s));c.getContext("2d").drawImage(img,0,0,c.width,c.height);return c.toDataURL("image/jpeg",.84).split(",")[1];}
  finally{URL.revokeObjectURL(url);}
}
form.addEventListener("submit",async e=>{
  e.preventDefault();const btn=$("#submitBrief");btn.disabled=true;$("#formError").textContent="";
  try{
    const f=form.elements;
    const result=await api("/api/jobs",{topic:f.topic.value,notes:f.notes.value,reference:f.reference.value.trim(),platform:f.platform.value,seconds:Number(f.seconds.value),model:f.model.value,photo:await photoData(f.photo.files[0])});
    dialog.close();await refresh(true);location.hash="video/"+result.id;
  }catch(e){$("#formError").textContent=e.message;}finally{btn.disabled=false;}
});
for(const button of document.querySelectorAll("[data-dialog-close]")){
  button.addEventListener("click",()=>button.closest("dialog").close());
}

const sectorForm=$("#sectorForm"), agentForm=$("#agentForm");
function openCompanyForm(form){
  form.reset();
  form.querySelector(".form-error").textContent="";
  form.closest("dialog").showModal();
}
function updateOllamaField(){
  const isWriter=agentForm.elements.role.value==="roteirista";
  $("#agentOllama").hidden=!isWriter;
  if(!isWriter)agentForm.elements.ollama.checked=false;
}
function openAgentForm(agent){
  const fields=agentForm.elements;
  fields.role.replaceChildren(...Object.entries(state.roles).map(([id,role])=>new Option(role.name,id)));
  agentForm.dataset.agent=agent?.id ?? "";
  $("#agentTitle").textContent=agent ? "Editar agente" : "Cadastrar agente";
  fields.name.defaultValue=agent?.name ?? "";
  fields.role.disabled=Boolean(agent);
  fields.enabled.defaultChecked=agent ? Boolean(agent.enabled) : true;
  fields.ollama.defaultChecked=Boolean(agent?.ollama);
  fields.primary.defaultChecked=Boolean(agent?.is_primary);
  fields.primary.disabled=Boolean(agent?.is_primary);
  $("#primaryInfo").textContent=agent?.is_primary
    ? "Para trocar o titular, selecione outro agente da mesma função."
    : "Ao selecionar esta opção, o agente passa a receber as novas produções da função.";
  agentForm.reset();
  if(agent)fields.role.value=agent.role;
  updateOllamaField();
  agentForm.querySelector(".form-error").textContent="";
  agentForm.closest("dialog").showModal();
}
agentForm.elements.role.addEventListener("change",updateOllamaField);

async function submitCompanyForm(form,path,data,link){
  const button=form.querySelector("button[type=submit],button:not([type])");
  if(button.disabled)return;
  const error=form.querySelector(".form-error");
  button.disabled=true;
  error.textContent="";
  try{
    const result=await api(path,data);
    form.closest("dialog").close();
    await refresh(true);
    location.hash=link+result.id;
    notify("Alteração salva.");
  }catch(err){error.textContent=err.message;}
  finally{button.disabled=false;}
}
sectorForm.addEventListener("submit",event=>{
  event.preventDefault();
  const fields=sectorForm.elements;
  submitCompanyForm(sectorForm,"/api/sectors",{name:fields.name.value,description:fields.description.value},"setor/");
});
agentForm.addEventListener("submit",event=>{
  event.preventDefault();
  const fields=agentForm.elements, id=agentForm.dataset.agent;
  submitCompanyForm(agentForm,id ? "/api/agents/"+id : "/api/agents",{
    sector:"video",role:fields.role.value,name:fields.name.value,enabled:fields.enabled.checked,
    ollama:fields.ollama.checked,primary:fields.primary.checked && !fields.primary.disabled
  },"agente/");
});

function activeJob(){return state.jobs.find(j=>jobLink(j)==="#"+route());}
main.addEventListener("input",e=>{
  if(e.target.dataset.line!==undefined){
    const j=activeJob();
    if(j)drafts.set(j.id,{version:Number($("#scriptPanel").dataset.version),lines:[...main.querySelectorAll("[data-line]")].map(el=>el.value)});
  }
});
main.addEventListener("change",e=>{
  if(e.target.id==="dashboard-format"){
    dashboardFilter.format=e.target.value;
    draw();$("#dashboard-format").focus();return;
  }
  const filter=e.target.dataset.filter;
  if(!filter)return;
  activityFilter[filter]=e.target.value;
  if(filter==="sector")activityFilter.agent="";
  draw();
  main.querySelector(`[data-filter="${filter}"]`).focus();
});
async function produce(j,lines,version){
  if(rendering)throw Error("Já existe uma montagem nesta aba.");
  rendering={id:j.id,pct:0};
  let lease,pulse;
  const controller=new AbortController();
  const base="/api/jobs/"+j.id+"/";
  try{
    const approved=await api(base+"approve",{script:lines,version});
    lease=approved.lease;
    drafts.delete(j.id);
    pulse=setInterval(()=>api(base+"heartbeat",{lease}).catch(()=>controller.abort()),5000);
    await refresh(true);
    const blob=await VideoStudio.render(j,approved.script,controller.signal,p=>{
      rendering.pct=p;
      if(activeJob()?.id===j.id && $(".meter"))$(".meter").value=p;
    });
    await api(base+"upload",blob,{"Content-Type":blob.type,"X-Render-Lease":lease});notify("Vídeo salvo.");
  }catch(e){
    if(lease)await api(base+"abort",{lease,message:e.message.slice(0,300)}).catch(()=>{});
    throw e;
  }finally{clearInterval(pulse);rendering=null;await refresh(true);}
}
main.addEventListener("click",async e=>{
  const b=e.target.closest("button");if(!b)return;
  if(b.id==="new")return openBrief();
  if(b.dataset.create)return openBrief(b.dataset.create);
  if(b.dataset.stage){
    dashboardFilter.stage=b.dataset.stage;
    draw();main.querySelector('[data-stage="'+b.dataset.stage+'"]').focus();return;
  }
  if(b.id==="new-sector")return openCompanyForm(sectorForm);
  if(b.id==="new-agent")return openAgentForm();
  if(b.dataset.editAgent)return openAgentForm(state.agents.find(agent=>agent.id===Number(b.dataset.editAgent)));
  if(b.id==="paperclip-connect"){
    b.disabled=true;
    try{await api("/api/paperclip/connect",{});await refresh(true);notify("Paperclip conectado para novas produções.");}
    catch(err){notify(err.message);}
    finally{b.disabled=false;}
    return;
  }
  const j=activeJob();if(!j)return;
  b.disabled=true;
  try{
    const lines=[...main.querySelectorAll("[data-line]")].map(el=>el.value);
    const version=Number($("#scriptPanel").dataset.version);
    if(b.id==="discard")drafts.delete(j.id);
    if(b.id==="load-comments"){
      const result=await api("/api/jobs/"+j.id+"/paperclip-comments");
      remoteComments.set(j.id,result.comments);
    }
    if(b.id==="revise" || b.hasAttribute("data-feedback")){
      if(drafts.has(j.id))throw Error("Salve as falas editadas antes de pedir um ajuste.");
      openRevision(j,version);
      if(b.hasAttribute("data-feedback"))revisionForm.elements.note.value=remoteComments.get(j.id)[Number(b.dataset.feedback)].body.slice(0,1000);
      return;
    }
    if(b.id==="approve"){await produce(j,lines,version);return;}
    if(b.id==="save"){await api("/api/jobs/"+j.id+"/save",{script:lines,version});drafts.delete(j.id);notify("Roteiro salvo.");}
    if(b.id==="retry")await api("/api/jobs/"+j.id+"/retry",{});
    if(b.id==="redispatch")await api("/api/jobs/"+j.id+"/redispatch",{});
    await refresh(true);
  }catch(err){notify(err.message);await refresh(true);}finally{b.disabled=false;}
});
const revisionForm=$("#revisionForm");
function openRevision(j,version){
  revisionForm.reset();
  revisionForm.dataset.job=j.id;
  revisionForm.dataset.version=version;
  const f=revisionForm.elements;
  f.scene.replaceChildren(...labels.map((label,i)=>new Option("Cena "+(i+1)+" · "+label,i+1)));
  if(j.model)f.scene.add(new Option("Roteiro completo",0),0);
  f.scene.selectedIndex=0;
  $("#replacementLabel").hidden=Boolean(j.model);
  f.replacement.required=!j.model;
  revisionForm.querySelector(".form-error").textContent="";
  $("#revisionDialog").showModal();
}
revisionForm.addEventListener("submit",async e=>{
  e.preventDefault();
  const f=revisionForm.elements, button=revisionForm.querySelector("[type=submit]");
  if(button.disabled)return;
  button.disabled=true;
  try{
    await api("/api/jobs/"+revisionForm.dataset.job+"/revise",{
      version:Number(revisionForm.dataset.version),scene:Number(f.scene.value),note:f.note.value,replacement:f.replacement.value
    });
    $("#revisionDialog").close();await refresh(true);notify("Pedido enviado ao roteirista.");
  }catch(err){revisionForm.querySelector(".form-error").textContent=err.message;}
  finally{button.disabled=false;}
});
window.addEventListener("hashchange",()=>{conversationData=null;draw();refresh(true);});
window.addEventListener("beforeunload",e=>{if(rendering||drafts.size){e.preventDefault();e.returnValue="";}});
refresh(true);setInterval(()=>refresh(),1800);

