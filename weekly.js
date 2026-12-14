"use strict";
const $ = sel => document.querySelector(sel);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const labels = {writing:"Preparando roteiro",rendering:"Produzindo mídia",checking:"Verificando arquivos",review:"Para verificar",held:"Em espera",approved:"Aprovado para envio",uploading:"Enviando",private:"Privado confirmado",confirming:"Confirmando no YouTube",scheduled:"Agendado",published:"Publicado",upload_error:"Envio interrompido",adjustment:"Em ajuste",manual:"Aprovado · postar à mão",manual_posted:"Postado à mão"};
const PLATFORM_NAMES = {youtube:"YouTube",tiktok:"TikTok"};
const names = new Proxy({episodio:"Episódio"},{get:(t,k)=>t[k] ?? (String(k).startsWith("corte")?"Short "+String(k).slice(5):k)});
const label = key => labels[key] || (key.startsWith("failed_") ? "Produção interrompida" : key);
const money = n => Number(n).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});
const clock = s => Math.floor(s/60)+"min "+String(Math.floor(s%60)).padStart(2,"0")+"s";
const short = s => Math.floor(s/60)+":"+String(Math.floor(s%60)).padStart(2,"0");
const period = date => date.slice(8,10)+"/"+date.slice(5,7)+"/"+date.slice(0,4);
const when = stamp => new Date(stamp*1000).toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
const tone = phase => phase==="review" ? "ok" : phase.startsWith("failed_") ? "bad" : "busy";
let summary, pack, opened = Date.now(), seq = 0, dirty=false, edits={}, tab="episodio", openRound=null;

async function api(path, data) {
  const options = data ? {method:"POST",headers:{"Content-Type":"application/json","X-Studio-Token":summary.token},body:JSON.stringify(data)} : {};
  const response = await fetch("/api/weekly"+path,{cache:"no-store",...options});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Falha ao carregar.");
  return body;
}
function showError(error) {
  const dest = $("#config").open ? $("#configError") : $("#feedback");
  if(dest.id==="feedback") dest.className="error";
  dest.textContent = error.message;
  dest.scrollIntoView({block:"nearest"});
}
function notice(text) {
  const box=$("#feedback");
  box.className="notice";box.textContent=text;
  setTimeout(()=>{if(box.textContent===text){box.textContent="";box.className="error";}},6000);
}
const canAdjust = () => !!pack.spec.blocks && (pack.phase==="review" || ["failed_rendering","failed_checking"].includes(pack.phase));
const chapter = i => pack.manifest.chapters?.[i];
const cutOf = i => Object.entries(pack.manifest.outputs||{}).filter(([k,o])=>k!=="episodio" && o.indices.includes(i)).map(([k])=>names[k]);

function player() {
  const items=pack.items.slice().sort((a,b)=>Object.keys(names).indexOf(a.kind)-Object.keys(names).indexOf(b.kind));
  if(!items.length) return '<div class="pk-empty"><strong>'+esc(label(pack.phase))+'</strong><p>O vídeo aparece aqui quando a produção terminar. A página atualiza sozinha.</p></div>';
  const item=items.find(i=>i.kind===tab) || items[0];
  tab=item.kind;
  const url="/pacotes/"+pack.id+"/r"+item.version+"/";
  const chapters=item.kind==="episodio" && pack.manifest.chapters ? '<div class="pk-chapters" aria-label="Rodadas do episódio">'+pack.manifest.chapters.map((c,i)=>'<button type="button" data-seek="'+c.start+'" title="'+esc(c.game)+'"><b>'+(i+1)+'</b>'+short(c.start)+'</button>').join("")+'</div>' : "";
  return '<div class="pk-tabs" role="tablist">'+items.map(i=>'<button type="button" role="tab" aria-selected="'+(i.kind===tab)+'" data-tab="'+i.kind+'">'+names[i.kind]+' <small>'+short(i.origin.seconds)+'</small></button>').join("")+'</div>'+
    '<div class="pk-screen '+(item.kind==="episodio"?"wide":"tall")+'"><video id="video" controls preload="metadata" playsinline '+(item.kind==="episodio"?'poster="'+url+'capa.jpg?h='+String(pack.manifest.coverHash||"").slice(0,8)+'"':'')+' src="'+url+item.kind+'.mp4"></video></div>'+chapters;
}

function aiPanel() {
  const spec=pack.spec, list=(spec.edicoes_ia||[]).slice().reverse();
  const pending=spec.pedido_ia && ["writing","failed_writing"].includes(pack.phase);
  if(!list.length && !pending) return "";
  const items=list.map(e=>'<li><div class="row"><strong>Revisão '+e.versao+'</strong><span class="meta">'+when(e.quando)+'</span></div>'+
    '<p class="meta">Pedido: '+esc(e.pedido)+'</p><p>'+esc(e.resumo)+'</p>'+
    ((e.mudancas||[]).length?'<ul>'+e.mudancas.map(m=>'<li>'+esc(m)+'</li>').join("")+'</ul>':'')+
    ((e.nao_possivel||[]).length?'<p class="meta">Não deu para fazer ainda:</p><ul class="warn-list">'+e.nao_possivel.map(m=>'<li>'+esc(m)+'</li>').join("")+'</ul>':'')+'</li>').join("");
  return '<section class="pk-section"><div class="row"><h3>Edições da IA</h3><span class="meta">o que mudou em cada versão</span></div>'+
    (pending?'<p class="pk-alert">'+(pack.phase==="writing"?'A IA de edição está aplicando: ':'A IA de edição parou neste pedido: ')+esc(spec.pedido_ia)+'</p>':'')+
    (items?'<ol class="pk-requests ai-edits">'+items+'</ol>':'')+'</section>';
}

function requestPanel() {
  const changed=Object.keys(edits).map(Number).sort((a,b)=>a-b);
  const note=$("#note")?.value || "";
  const history=pack.requests.length ? '<ol class="pk-requests">'+pack.requests.map(r=>'<li><span>'+when(r.stamp)+' · revisão '+r.version+(r.block==null?'':' · rodada '+(r.block+1))+'</span>'+esc(r.body)+'</li>').join("")+'</ol>' : '<p class="meta">Nenhum pedido ainda.</p>';
  return '<h3>Pedido de alterações</h3>'+
    '<label for="note">O que você quer mudar neste vídeo?</label><textarea id="note" rows="6" maxlength="2000" placeholder="Ex.: voz mais infantil e divertida, mostrar o som de cada gesto antes da criança tentar, criar um personagem que apresente o vídeo.">'+esc(note)+'</textarea>'+
    '<p class="meta">A IA de edição aplica o pedido nesta versão: falas, refrão, voz, ritmo, som de guia e personagem. Peça de novo na versão seguinte até ficar bom. O pedido também entra nas próximas pautas.</p>'+
    '<div class="pk-changes">'+(changed.length?'<strong>'+changed.length+(changed.length>1?' rodadas alteradas':' rodada alterada')+'</strong> · '+changed.map(i=>'<button type="button" class="chip" data-open="'+i+'">'+(i+1)+'</button>').join(""):'<span class="meta">Nenhuma rodada editada: "Refazer o pacote" gera de novo o vídeo e os Shorts com o mesmo roteiro, já com capas, legendas e conferência de pronúncia. Para mudar falas, ritmo ou refrão, edite as rodadas abaixo.</span>')+'</div>'+
    '<div class="actions stack"><button type="button" class="primary" data-produce '+(canAdjust()?'':'disabled')+'>'+(changed.length||note.trim()?'Produzir nova versão':'Refazer o pacote')+'</button>'+
    '<button type="button" data-note>Só salvar o comentário</button>'+(changed.length?'<button type="button" class="quiet" data-discard>Descartar alterações</button>':'')+'</div>'+
    (canAdjust()?'':'<p class="meta">'+esc(label(pack.phase))+': as rodadas ficam editáveis quando o pacote volta para verificação.</p>')+
    '<details><summary>Pedidos anteriores ('+pack.requests.length+')</summary>'+history+'</details>';
}

function round(block, i) {
  const edit=edits[i]||{}, value=(key)=>edit[key]!==undefined?edit[key]:block[key];
  const c=chapter(i), cuts=cutOf(i), open=openRound===i, lock=canAdjust()?'':'disabled';
  const musical=block.style==="musical", narrated=block.type==="narrado";
  const notes=pack.requests.filter(r=>r.block===i);
  const head='<button type="button" class="pk-round-head" data-toggle="'+i+'" aria-expanded="'+open+'"><span class="num">'+(i+1)+'</span><span class="what"><strong>'+esc(block.game)+'</strong><small>'+esc(String(value("speech")).slice(0,90))+(String(value("speech")).length>90?"…":"")+'</small></span>'+
    '<span class="facts">'+(c?'<span>'+short(c.start)+' · '+Math.round(c.seconds)+'s</span>':'')+(musical?'<span>'+value("bpm")+' BPM</span>':'')+(block.song?'<span class="tag-song">refrão</span>':'')+cuts.map(n=>'<span class="tag-cut">'+n+'</span>').join("")+(edits[i]?'<span class="tag-edit">alterada</span>':'')+'</span></button>';
  if(!open) return '<li class="pk-round'+(edits[i]?' edited':'')+'">'+head+'</li>';
  const song=block.song?'<fieldset><legend>Refrão</legend>'+value("song").map((v,k)=>'<input data-song="'+k+'" maxlength="60" value="'+esc(v)+'" '+lock+'>').join("")+'</fieldset>':'';
  return '<li class="pk-round open'+(edits[i]?' edited':'')+'" data-round="'+i+'">'+head+'<div class="pk-round-body">'+
    (c?'<button type="button" class="link" data-seek="'+c.start+'">▶ Ouvir esta rodada no episódio</button>':'')+
    claimsPanel(block,i)+
    '<label>Fala<textarea data-field="speech" rows="3" maxlength="'+(narrated?2500:350)+'" '+lock+'>'+esc(value("speech"))+'</textarea></label>'+
    '<div class="grid2">'+(musical?'<label>Andamento (BPM)<input type="number" data-field="bpm" min="90" max="130" step="1" value="'+value("bpm")+'" '+lock+'></label>':'')+
    '<label>Pausa no fim (segundos)<input type="number" data-field="pause" min=".5" max="3" step=".1" value="'+value("pause")+'" '+lock+'></label></div>'+song+
    '<label>Comentário sobre esta rodada<textarea data-field="note" rows="2" maxlength="500" placeholder="Opcional: explique o que mudou ou o que ainda falta." '+lock+'>'+esc(edit.note||"")+'</textarea></label>'+
    (notes.length?'<ul class="pk-requests small">'+notes.map(r=>'<li><span>'+when(r.stamp)+' · revisão '+r.version+'</span>'+esc(r.body)+'</li>').join("")+'</ul>':'')+
    (edits[i]?'<button type="button" class="quiet" data-undo="'+i+'">Desfazer alterações desta rodada</button>':'')+
    '</div></li>';
}

const checkLabel={confirmado:"confirmado",duvidoso:"duvidoso",errado:"errado"};
function checkOf(i){return (pack.spec.contexto?.checagem?.itens||[]).find(c=>c.indice===i);}
function claimsPanel(block,i){
  const check=checkOf(i), claims=block.claims||[];
  if(!claims.length && !check) return "";
  return '<div class="pk-claims">'+(check?'<p><span class="seal '+(check.status==="confirmado"?'ok':'warn')+'">Checagem: '+esc(checkLabel[check.status]||check.status)+'</span> '+esc(check.nota)+'</p>'+
    (check.links.length?'<p class="meta">'+check.links.map(l=>'<a href="'+esc(l)+'" target="_blank" rel="noopener">'+esc(l.replace(/^https?:\/\//,"").slice(0,60))+'</a>').join(" · ")+'</p>':''):'')+
    (claims.length?'<details><summary>Fatos e fontes ('+claims.length+')</summary><ul>'+claims.map(c=>'<li>'+esc(c.text)+' <span class="meta">('+esc(c.source)+')</span></li>').join("")+'</ul></details>':'')+
    (block.image?'<p class="meta">Imagem planejada: '+esc(block.image)+'</p>':'')+'</div>';
}
function factsSection(){
  const chk=pack.spec.contexto?.checagem;
  if(!chk) return "";
  const items=chk.itens||[], bad=items.filter(c=>c.status!=="confirmado");
  const seal=chk.aviso?'<span class="seal warn">'+esc(chk.aviso)+'</span>':bad.length?'<span class="seal warn">'+bad.length+' de '+items.length+' perguntas para conferir</span>':'<span class="seal ok">'+items.length+' perguntas confirmadas na web</span>';
  return '<section class="pk-section"><div class="row"><h3>Checagem de fatos</h3>'+seal+'</div>'+
    (bad.length?'<ul class="pron">'+bad.map(c=>'<li><span><b>'+esc(c.pergunta)+'</b> · '+esc(checkLabel[c.status]||c.status)+'</span><span>'+esc(c.nota)+'</span><button type="button" class="link" data-open="'+c.indice+'">Rodada '+(c.indice+1)+'</button></li>').join("")+'</ul>':'')+
    (chk.corrigida?'<p class="meta">O roteirista já reescreveu uma vez o que o checador marcou como errado.</p>':'')+
    (pack.spec.contexto.qualidade?.length?'<details><summary>Pendências de qualidade do roteiro ('+pack.spec.contexto.qualidade.length+')</summary><ul>'+pack.spec.contexto.qualidade.map(q=>'<li>'+esc(q)+'</li>').join("")+'</ul></details>':'')+'</section>';
}

// Postagem manual: onde a peça vai e o que já foi postado nos Studios.
function manualBox(item, editable) {
  const chosen=item.manual?.platforms || null;
  const defaults=item.kind==="episodio"?["youtube"]:["youtube","tiktok"];
  const picks=editable?'<fieldset class="platforms"><legend>Postar à mão em</legend>'+Object.entries(PLATFORM_NAMES).map(([key,name])=>
    '<label class="check"><input type="checkbox" data-platform="'+key+'" '+((chosen?key in chosen:defaults.includes(key))?'checked':'')+'> '+name+'</label>').join("")+'</fieldset>':'';
  const marks=chosen && ["manual","manual_posted"].includes(item.status)?'<ul class="posted">'+Object.keys(PLATFORM_NAMES).filter(k=>k in chosen).map(k=>[k,chosen[k]]).map(([key,stamp])=>
    '<li class="'+(stamp?'done':'')+'"><span>'+(stamp?'✓ Postado no '+PLATFORM_NAMES[key]+' · '+when(stamp):PLATFORM_NAMES[key]+': falta postar')+'</span>'+
    '<button type="button" class="link" data-posted="'+key+'" data-kind="'+item.kind+'" data-value="'+(!stamp)+'">'+(stamp?'Desmarcar':'Marcar como postado')+'</button></li>').join("")+'</ul>':'';
  return picks+marks;
}

function piece(item) {
  const editable = ["review","held","private","approved","manual"].includes(item.status);
  const input = editable ? "" : "disabled";
  return '<article class="pk-piece" data-kind="'+item.kind+'"><div class="row"><h4>'+names[item.kind]+'</h4><span class="tag">'+esc(label(item.status))+'</span></div>'+
    '<p class="meta">'+clock(item.origin.seconds)+(item.kind==="episodio"?' · 16∶9':' · 9∶16 · trecho '+short(item.origin.start)+' a '+short(item.origin.start+item.origin.seconds))+'</p>'+
    '<label>Título<input data-field="title" maxlength="100" value="'+esc(item.title)+'" '+input+'></label>'+
    '<label>Descrição<textarea data-field="description" rows="4" maxlength="4900" '+input+'>'+esc(item.description)+'</textarea></label>'+
    '<label>Horário em São Paulo<input type="datetime-local" data-field="slot" value="'+esc(item.slot.slice(0,16))+'" '+input+'></label>'+
    manualBox(item, editable && item.status!=="private" && item.status!=="approved")+
    (editable?'<label class="check"><input type="checkbox" data-select> Incluir na decisão</label>':'')+
    (pack.manifest.captions?.[item.kind]?'<a class="link" href="/pacotes/'+pack.id+'/r'+item.version+'/'+item.kind+'.srt" download>Baixar legenda (.srt)</a>':'')+
    (item.remote?'<a class="link" href="https://studio.youtube.com/video/'+encodeURIComponent(item.remote)+'/edit" target="_blank" rel="noopener">Ver no YouTube Studio</a>':'')+
    (item.error?'<p class="error">'+esc(item.error)+'</p>'+(item.status==="upload_error"?'<button data-resume="'+item.kind+'">Retomar envio</button>':''):'')+'</article>';
}

function metrics() {
  const cost=(pack.elapsed+pack.review_seconds)*pack.channel.hourly_cost/3600;
  let html='<p>Custo de operação estimado '+money(cost)+' · '+clock(pack.elapsed)+' de produção e '+clock(pack.review_seconds)+' de revisão registrada.</p>';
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

const ago = t => {const m=Math.max(0,Math.round((Date.now()/1000-t)/60));return m<1?"agora":m<60?"há "+m+" min":"há "+Math.floor(m/60)+" h "+String(m%60).padStart(2,"0")+" min";};
function productionCard(prod, version) {
  if(!prod) return "";
  const idle=Date.now()/1000-prod.activity>300 && !prod.waiting;
  return '<section class="production"><div class="row"><h3>Produzindo a revisão '+version+'</h3><strong class="pct">'+prod.percent+'%</strong></div>'+
    '<div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+prod.percent+'"><span style="width:'+prod.percent+'%"></span></div>'+
    '<ol class="prod-steps">'+prod.steps.map(s=>'<li class="'+s.state+'"><span class="mark" aria-hidden="true">'+(s.state==="done"?"✓":s.state==="failed"?"!":"")+'</span>'+esc(s.title)+(s.key===prod.current?'<small>'+esc(prod.detail)+'</small>':'')+'</li>').join("")+'</ol>'+
    '<p class="meta">'+esc(prod.worker)+' · revisão pedida '+ago(prod.started)+' · última atividade '+ago(prod.activity)+'</p>'+
    (prod.waiting?'<p class="prod-note">'+esc(prod.waiting)+' O Corte chama o agente de novo a cada 3 minutos.</p>':'')+
    (idle?'<p class="prod-note">Sem novidade há mais de 5 minutos. Se continuar assim, confira se o Paperclip está aberto.</p>':'')+
    (prod.log.length?'<details><summary>Registro da produção</summary><pre>'+esc(prod.log.join("\n"))+'</pre></details>':'')+'</section>';
}

function renderPackage() {
  const spec=pack.spec, canReview=pack.phase==="review";
  const blocks=spec.blocks||[];
  const ctx=spec.contexto;
  $("#package").innerHTML=
    '<div class="pk-head"><div><p class="meta">'+esc(spec.profile.name)+' · Semana de '+period(spec.week)+' · revisão '+pack.version+'</p><h2>'+esc(spec.title)+'</h2><p class="lead">'+esc(spec.novelty)+'</p></div><span class="pk-status '+tone(pack.phase)+'">'+esc(label(pack.phase))+'</span></div>'+
    productionCard(pack.production,pack.version)+(pack.sync?'<p class="meta">'+esc(pack.sync)+'</p>':'')+(pack.error?'<div class="pk-alert"><p>'+esc(pack.error)+'</p><button data-retry>Retomar produção</button></div>':'')+
    '<div class="pk-stage"><div class="pk-player">'+player()+'</div><aside class="pk-request" id="request">'+requestPanel()+'</aside></div>'+aiPanel()+
    (canReview && pack.manifest.covers?'<section class="pk-section"><div class="row"><h3>Capa do episódio</h3><span class="meta">Clique para escolher a capa que vai para o YouTube</span></div><div class="covers">'+pack.manifest.covers.map((c,i)=>'<button type="button" class="cover-pick'+(pack.manifest.coverChoice===i+1?' sel':'')+'" data-cover="'+(i+1)+'" aria-pressed="'+(pack.manifest.coverChoice===i+1)+'"><img src="/pacotes/'+pack.id+'/r'+pack.version+'/'+c.file+'" alt="Capa '+(i+1)+'"><span>'+(pack.manifest.coverChoice===i+1?'✓ Escolhida':'Capa '+(i+1))+'</span></button>').join("")+'</div></section>':'')+
    (pack.manifest.pronunciation?'<section class="pk-section"><div class="row"><h3>Pronúncia</h3><span class="seal '+(pack.manifest.pronunciation.ok?'ok':'warn')+'">'+esc(pack.manifest.pronunciation.summary)+'</span></div>'+(pack.manifest.pronunciation.flagged.length?'<p class="meta">O reconhecimento de fala entendeu estas falas de outro jeito. Ouça no episódio e, se a voz errou, reescreva a fala na rodada.</p><ul class="pron">'+pack.manifest.pronunciation.flagged.map(f=>{const i=blocks.findIndex(b=>[b.speech,b.response,b.closing,...(b.song||[])].includes(f.text));return '<li><span><b>Roteiro:</b> '+esc(f.text)+'</span><span><b>Ouvido:</b> '+esc(f.heard)+'</span>'+(i>=0?'<button type="button" class="link" data-open="'+i+'">Rodada '+(i+1)+'</button>':'')+'</li>';}).join("")+'</ul>':'<p class="meta">Todas as falas foram reconhecidas como estão no roteiro.</p>')+'</section>':'')+
    factsSection()+
    (blocks.length?'<section class="pk-section"><div class="row"><h3>Roteiro por rodada</h3><span class="meta">'+blocks.length+' rodadas · clique para editar</span></div><ol class="pk-rounds">'+blocks.map(round).join("")+'</ol></section>':'')+
    (canReview?'<section class="pk-section pk-publish"><h3>Publicação</h3><p class="meta">Destino: '+esc(pack.channel.destination_name||"canal do YouTube ainda não conectado")+' '+esc(pack.channel.destination)+'</p><div class="pk-pieces">'+pack.items.slice().sort((a,b)=>Object.keys(names).indexOf(a.kind)-Object.keys(names).indexOf(b.kind)).map(piece).join("")+'</div>'+
     '<div class="actions"><button data-all>Selecionar todas</button><button data-mode="hold">Manter em espera</button><button data-mode="manual" class="primary">Aprovar para postagem manual</button><button data-mode="private" '+(!pack.channel.destination?'disabled title="Conecte o canal do YouTube em Configurações"':'')+'>Aprovar envio privado</button><button data-mode="schedule" '+(!pack.channel.private_ok?'disabled title="Valide antes um envio privado"':'')+'>Aprovar agendamento</button></div>'+
     '<p class="meta">Postagem manual: o Corte só registra a aprovação, o horário e onde você vai postar. Você agenda no YouTube Studio e no TikTok Studio e depois marca aqui o que já foi postado. Os botões de envio pelo YouTube só funcionam com o canal conectado.</p></section>':'')+
    '<div class="pk-more">'+
    (ctx?'<details class="panel"><summary>Contexto usado pelo roteirista</summary><p class="meta">Roteirista: '+esc(ctx.modelo)+' · Fontes: '+esc(ctx.fontes.join(", ")||"nenhum relatório ainda")+'</p>'+(ctx.aviso?'<p class="error">'+esc(ctx.aviso)+'</p>':'')+(ctx.aplicadas.length?'<ul>'+ctx.aplicadas.map(r=>'<li>'+esc(r)+'</li>').join("")+'</ul>':'<p>Nenhuma recomendação aplicada nesta pauta.</p>')+'</details>':'')+
    (canReview?'<details class="panel"><summary>Resultados e custos</summary>'+metrics()+'</details>':'')+
    '<details class="panel"><summary>Histórico dos agentes</summary><ul>'+pack.history.map(h=>'<li>'+esc(h.detail)+'</li>').join("")+'</ul></details></div>';
}

function refreshRequest() {
  const note=$("#note"), focus=document.activeElement===note, pos=note?.selectionStart;
  $("#request").innerHTML=requestPanel();
  if(focus){$("#note").focus();$("#note").setSelectionRange(pos,pos);}
}

const STATION_ICONS = {pauta:"✎",roteiro:"¶",narracao:"♪",montagem:"▤",shorts:"▯",capa:"▣",checagem:"⌕",aprovacao:"?",agenda:"▦"};
const VIEWS = {aprovacao:"Aprovação",agenda:"Agenda",shorts:"Shorts",publicados:"Publicados",fabrica:"Fábrica"};
const WAITING = ["review","held","adjustment"], APPROVED = ["approved","uploading","confirming","private","manual"];
let details = [], board = null, view = "aprovacao", selectedId = null;

function route() {
  const hash=location.hash.slice(1);
  const parts=hash.split("/");
  if(/^\d+$/.test(hash)) return {view:"pacote",id:Number(hash)};
  if(parts[0]==="pacote" && /^\d+$/.test(parts[1]||"")) return {view:"pacote",id:Number(parts[1]),publish:parts[2]==="publicar"};
  return {view:VIEWS[parts[0]]?parts[0]:"aprovacao"};
}
const allPieces = () => details.flatMap(d=>d.items.map(item=>({...item,pack:d})));
const fileUrl = (d,item,name) => "/pacotes/"+d.id+"/r"+item.version+"/"+name;
const channelName = id => summary.channels.find(c=>c.id===id)?.profile.name || "";

function sidebar() {
  const waiting=allPieces().filter(p=>WAITING.includes(p.status) && p.pack.phase==="review").length;
  const icons={aprovacao:"✓",agenda:"▦",shorts:"▮",publicados:"◉",fabrica:"⚙"};
  $("#menu").innerHTML=Object.entries(VIEWS).map(([key,name])=>'<a href="#'+key+'" class="'+(view===key?"sel":"")+'"><span class="ico" aria-hidden="true">'+icons[key]+'</span>'+name+(key==="aprovacao"&&waiting?'<span class="count-badge">'+waiting+'</span>':'')+'</a>').join("");
  $("#list").innerHTML='<h3>Semanas</h3><ul>'+summary.packages.map(p=>'<li><a href="#pacote/'+p.id+'" class="'+(view==="pacote"&&p.id===selectedId?"sel":"")+'"><span class="week">'+period(p.week)+'</span><strong>'+esc(p.topic)+'</strong><small>'+esc(channelName(p.channel))+'</small><span class="pk-status '+tone(p.phase)+'">'+esc(label(p.phase))+'</span></a></li>').join("")+'</ul>'+
    summary.channels.filter(c=>c.notice).map(c=>'<p class="error">'+esc(c.profile.name)+' · '+esc(c.notice)+'</p>').join("");
}

function checks(d) {
  const out=d.manifest.outputs||{};
  if(!out.episodio) return [];
  const all=Object.values(out), cuts=Object.keys(out).filter(k=>k!=="episodio");
  const musical=(d.spec.profile?.format||"ritmos")==="ritmos";
  return [
    ["Áudio", all.every(o=>o.peak>0 && o.peak<1), "volume dentro do limite em todas as peças"],
    ...(musical?[["Duração", out.episodio.seconds>=480 && out.episodio.seconds<=600, "episódio entre 8 e 10 minutos"]]:[]),
    ["Shorts", cuts.length>0 && cuts.every(k=>out[k] && out[k].seconds>=25 && out[k].seconds<=45), "cortes entre 25 e 45 segundos"],
    ["Formato", out.episodio.width===1280 && cuts.every(k=>out[k]?.height===1280), "16∶9 no episódio e 9∶16 nos Shorts"],
    ["Sincronia", !!d.manifest.specHash, "imagem e som conferidos na checagem"],
    ["Legenda", ["episodio",...cuts].every(k=>d.manifest.captions?.[k]?.lines>0), "arquivo de legenda gerado para cada peça"],
    ...(d.manifest.pronunciation?[["Pronúncia", d.manifest.pronunciation.ok, d.manifest.pronunciation.summary+" · confira na revisão", true]]:[]),
  ];
}
const seals = d => '<div class="seals">'+checks(d).map(([name,ok,tip,soft])=>'<span class="seal '+(ok?"ok":soft?"warn":"bad")+'" title="'+esc(tip)+'">'+(ok?"✓":soft?"!":"✕")+' '+name+'</span>').join("")+'</div>';

function shortCard(item, withSource=true) {
  const d=item.pack;
  return '<a class="short-card" href="#pacote/'+d.id+'"><div class="short-thumb"><video muted preload="metadata" playsinline src="'+fileUrl(d,item,item.kind+".mp4")+'#t=3"></video><span class="dur">'+short(item.origin.seconds)+'</span></div>'+
    '<span class="pk-status '+(WAITING.includes(item.status)?"busy":item.status==="published"?"ok":"busy")+'">'+esc(label(item.status))+'</span><strong>'+esc(item.title)+'</strong>'+(withSource?'<small>'+names[item.kind]+' · '+esc(d.spec.title)+'</small>':'<small>'+names[item.kind]+'</small>')+'</a>';
}

function approvalView() {
  const pieces=allPieces();
  const count=(list)=>{const eps=list.filter(p=>p.kind==="episodio").length;return {n:list.length,text:eps+(eps===1?" vídeo":" vídeos")+" · "+(list.length-eps)+" shorts"};};
  const waiting=count(pieces.filter(p=>WAITING.includes(p.status) && p.pack.phase==="review"));
  const approved=count(pieces.filter(p=>APPROVED.includes(p.status)));
  const scheduled=count(pieces.filter(p=>p.status==="scheduled"));
  const published=count(pieces.filter(p=>["published","manual_posted"].includes(p.status)));
  const queue=details.filter(d=>d.phase==="review" && d.items.some(i=>WAITING.includes(i.status)));
  const making=details.filter(d=>!["review"].includes(d.phase));
  const tile=(title,c,cls,link)=>'<a class="tile '+cls+'" href="'+link+'"><span>'+title+'</span><strong>'+c.n+'</strong><small>'+c.text+'</small></a>';
  return '<div class="view-head"><h2>Aprovação</h2><p class="lead">Nada vai ao ar sem o seu OK.</p></div>'+
    '<div class="tiles">'+tile("Aguardando aprovação",waiting,"t-wait","#aprovacao")+tile("Aprovados",approved,"t-ok","#agenda")+tile("Agendados",scheduled,"t-plan","#agenda")+tile("Publicados",published,"t-pub","#publicados")+'</div>'+
    '<div class="row view-sub"><h3>Fila de aprovação</h3><span class="meta">episódios, cada um com os seus Shorts</span></div>'+
    (queue.length?'<div class="queue">'+queue.map(d=>{
      const ep=d.items.find(i=>i.kind==="episodio"), shorts=d.items.filter(i=>i.kind!=="episodio").map(i=>({...i,pack:d}));
      const games=[...new Set((d.spec.blocks||[]).map(b=>b.game))].length;
      return '<article class="ep-card"><a class="ep-cover" href="#pacote/'+d.id+'"><img src="'+fileUrl(d,ep||{version:d.version},"capa.jpg")+'?h='+String(d.manifest.coverHash||"").slice(0,8)+'" alt=""><span class="play" aria-hidden="true">▶</span><span class="dur">'+(ep?short(ep.origin.seconds):"")+'</span><span class="kind">Episódio · semana '+period(d.spec.week)+'</span></a>'+
        '<div class="ep-body"><h4>'+esc(d.spec.title)+'</h4><p class="meta">'+(d.spec.blocks||[]).length+' rodadas · '+games+' jogos · '+shorts.length+' shorts · revisão '+d.version+'</p>'+seals(d)+
        '<div class="ep-actions"><a class="btn primary" href="#pacote/'+d.id+'/publicar">✓ Aprovar</a><a class="btn" href="#pacote/'+d.id+'">Revisar</a></div></div>'+
        '<div class="ep-shorts"><span class="meta">Shorts deste episódio</span><div class="short-row">'+shorts.map(s=>shortCard(s,false)).join("")+'</div></div></article>';
    }).join("")+'</div>':'<div class="pk-empty">Nenhum episódio esperando aprovação.</div>')+
    (making.length?'<div class="row view-sub"><h3>Em produção</h3><a class="link" href="#fabrica">Ver na Fábrica</a></div><ul class="plain-list">'+making.map(d=>'<li><a href="#pacote/'+d.id+'"><strong>'+esc(d.spec.title)+'</strong> · semana '+period(d.spec.week)+'</a><span class="pk-status '+tone(d.phase)+'">'+esc(label(d.phase))+'</span></li>').join("")+'</ul>':'');
}

function agendaView() {
  const pieces=allPieces().filter(p=>p.slot).sort((a,b)=>a.slot.localeCompare(b.slot));
  const groups={};
  for(const p of pieces)(groups[p.slot.slice(0,10)] ||= []).push(p);
  const day=d=>new Date(d+"T12:00:00").toLocaleDateString("pt-BR",{weekday:"long",day:"2-digit",month:"long"});
  return '<div class="view-head"><h2>Agenda</h2><p class="lead">Horários de São Paulo. Peças em espera ou em revisão ainda não vão ao ar.</p></div>'+
    (details[0]?.agenda?'<div class="agenda-note"><strong>Agente de agenda</strong><span>'+esc(details[0].agenda)+'</span></div>':'')+
    (pieces.length?Object.entries(groups).map(([d,list])=>'<section class="agenda-day"><h3>'+esc(day(d))+'</h3><ul>'+list.map(p=>'<li><span class="time">'+p.slot.slice(11,16)+'</span><span class="what"><strong>'+esc(p.title)+'</strong><small>'+names[p.kind]+' · '+esc(p.pack.spec.title)+'</small></span><span class="pk-status '+(["scheduled","published","manual_posted"].includes(p.status)?"ok":"busy")+'">'+esc(label(p.status))+manualNote(p)+'</span><a class="link" href="#pacote/'+p.pack.id+'">Abrir</a></li>').join("")+'</ul></section>').join(""):'<div class="pk-empty">Nada na agenda ainda.</div>');
}

const manualNote = p => {
  const list=Object.keys(PLATFORM_NAMES).filter(k=>k in (p.manual?.platforms||{})).map(k=>[k,p.manual.platforms[k]]);
  return list.length && ["manual","manual_posted"].includes(p.status)?' · '+list.map(([k,stamp])=>PLATFORM_NAMES[k]+(stamp?' ✓':' pendente')).join(", "):"";
};

function shortsView() {
  const list=allPieces().filter(p=>p.kind!=="episodio");
  return '<div class="view-head"><h2>Shorts</h2><p class="lead">Todos os cortes, ligados ao episódio de origem.</p></div>'+
    (list.length?'<div class="short-grid">'+list.map(s=>shortCard(s)).join("")+'</div>':'<div class="pk-empty">Nenhum Short ainda.</div>');
}

function publishedView() {
  const list=allPieces().filter(p=>p.status==="published" || p.remote || Object.values(p.manual?.platforms||{}).some(Boolean));
  return '<div class="view-head"><h2>Publicados</h2><p class="lead">O que já está no YouTube, com as métricas de 7 dias quando chegarem.</p></div>'+
    (list.length?'<ul class="plain-list">'+list.map(p=>{const m=p.metrics[7]?.totals?.[0]||[];return '<li><span><strong>'+esc(p.title)+'</strong><small> · '+names[p.kind]+' · '+esc(label(p.status))+esc(manualNote(p))+(m[0]!=null?' · '+m[0]+' visualizações em 7 dias':'')+'</small></span>'+(p.remote?'<a class="link" target="_blank" rel="noopener" href="https://studio.youtube.com/video/'+encodeURIComponent(p.remote)+'/edit">YouTube Studio</a>':'')+'</li>';}).join("")+'</ul>':'<div class="pk-empty">Nada publicado ainda. Quando o canal estiver conectado e você aprovar, os vídeos aparecem aqui.</div>');
}

function factoryView() {
  if(!board) return '<div class="pk-empty">Carregando a Fábrica…</div>';
  const p=board.package;
  const stateName={done:"Feito",working:"Trabalhando",waiting:"Esperando você",failed:"Parou",queue:"Na fila"};
  const working=board.stations.find(s=>["working","waiting","failed"].includes(s.state));
  const teamState={running:"Trabalhando",idle:"Livre",error:"Com erro",paused:"Pausado"};
  return '<div class="view-head row"><div><h2>Fábrica</h2><p class="lead">'+(p?'Linha de produção de <a href="#pacote/'+p.id+'">'+esc(p.title)+'</a> · semana '+period(p.week)+' · revisão '+p.version:'Nenhum pacote ainda.')+'</p></div>'+
    '<span class="factory-state '+(working?.state||"done")+'">'+(working?(working.state==="working"?"Fábrica trabalhando":working.state==="waiting"?"Esperando o seu OK":"Fábrica parada"):"Fábrica em espera")+'</span></div>'+
    productionCard(board.production,p?.version)+
    '<ol class="floor">'+board.stations.map((s,i)=>'<li class="station '+s.state+'"><div class="desk"><span class="bot" aria-hidden="true">'+(s.state==="done"?"✓":s.state==="failed"?"!":STATION_ICONS[s.key]||"•")+'</span><span class="step">'+(i+1)+'</span></div>'+
      '<h4>'+esc(s.title)+'</h4><p class="agent">'+esc(s.agent)+'</p>'+(s.state!=="queue"?'<p class="bubble">'+esc(s.text)+(s.state==="working"?'<span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>':'')+'</p>':'<p class="bubble quiet">na fila</p>')+
      '<span class="state">'+stateName[s.state]+'</span></li>').join("")+'</ol>'+
    '<section class="pk-section team"><div class="row"><h3>Equipe no Paperclip</h3><a class="link" href="http://127.0.0.1:3100" target="_blank" rel="noopener">Abrir o Paperclip</a></div>'+(board.team.length?'':'<p class="meta">O Paperclip não está conectado a este painel.</p>')+'<ul>'+board.team.map(a=>'<li class="'+esc(a.status)+'"><span class="dot" aria-hidden="true"></span><span class="what"><strong>'+esc(a.name)+'</strong><small>'+esc(a.task||teamState[a.status]||a.status)+'</small></span><span class="meta">'+esc(teamState[a.status]||a.status)+'</span></li>').join("")+'</ul></section>';
}

function renderBoard() {
  const render={aprovacao:approvalView,agenda:agendaView,shorts:shortsView,publicados:publishedView,fabrica:factoryView}[view];
  $("#board").innerHTML=render();
}

// Pacotes antigos (ou um servidor ainda sem reiniciar) podem vir sem os campos novos.
function normal(d) {
  if(!d || typeof d!=="object") return d;
  d.requests=d.requests||[];d.items=d.items||[];d.manifest=d.manifest||{};d.spec=d.spec||{};d.channel=d.channel||{};
  d.spec.profile=d.spec.profile||{};
  for(const item of d.items){item.metrics=item.metrics||{};item.origin=item.origin||{};item.manual=item.manual||{};}
  const p=d.manifest.pronunciation;
  if(p){p.flagged=p.flagged||[];p.summary=p.summary||"";}
  const ctx=d.spec.contexto;
  if(ctx){ctx.fontes=ctx.fontes||[];ctx.aplicadas=ctx.aplicadas||[];}
  return d;
}

async function load(force=true) {
  const current=++seq;
  const r=route();
  const data=await api("");
  if(current!==seq) return;
  summary=data;
  if(r.view==="pacote"){
    const detail=normal(await api("/"+r.id));
    if(current!==seq) return;
    const switching=view!=="pacote" || selectedId!==r.id;
    view="pacote";selectedId=r.id;
    $("#board").hidden=true;$("#package").hidden=false;
    sidebar();
    const changed=switching || !pack || pack.version!==detail.version || pack.phase!==detail.phase || pack.sync!==detail.sync || JSON.stringify(pack.items)!==JSON.stringify(detail.items) || JSON.stringify(pack.production)!==JSON.stringify(detail.production) || pack.requests.length!==detail.requests.length;
    if(!force && (!changed || dirty || Object.keys(edits).length)) return;
    if(!pack || pack.id!==r.id || pack.version!==detail.version){opened=Date.now();edits={};openRound=null;}
    if(pack && pack.id!==r.id) tab="episodio";
    pack=detail;dirty=false;renderPackage();
    if(r.publish && force){
      const target=document.querySelector(".pk-publish");
      if(target){document.querySelectorAll("[data-select]").forEach(c=>c.checked=true);target.scrollIntoView({block:"start",behavior:"smooth"});}
    }
    return;
  }
  view=r.view;
  const list=await Promise.all(data.packages.slice(0,20).map(p=>api("/"+p.id).then(normal)));
  const factory=view==="fabrica"?await api("/factory"):board;
  if(current!==seq) return;
  if(!force && JSON.stringify(list)===JSON.stringify(details) && JSON.stringify(factory)===JSON.stringify(board)) return;
  details=list;board=factory;
  $("#package").hidden=true;$("#board").hidden=false;
  sidebar();renderBoard();
}

async function action(op, fields={}) {
  $("#feedback").textContent="";
  await api("/"+pack.id+"/"+op,{...fields,version:pack.version});
  opened=Date.now();
  await load();
}

function record(node) {
  const li=node.closest("[data-round]");
  if(!li) return;
  const i=Number(li.dataset.round), block=pack.spec.blocks[i];
  const field=key=>li.querySelector('[data-field="'+key+'"]');
  const edit={speech:field("speech").value,pause:Number(field("pause").value)};
  if(field("bpm")) edit.bpm=Number(field("bpm").value);
  if(block.song) edit.song=[...li.querySelectorAll("[data-song]")].map(x=>x.value);
  const note=field("note").value.trim();
  const same=edit.speech===block.speech && edit.pause===block.pause && (edit.bpm===undefined||edit.bpm===block.bpm) && (!block.song||JSON.stringify(edit.song)===JSON.stringify(block.song));
  if(same && !note) delete edits[i]; else edits[i]={...edit,note};
  li.classList.toggle("edited",!!edits[i]);
  li.querySelector(".tag-edit")?.remove();
  if(edits[i]) li.querySelector(".facts").insertAdjacentHTML("beforeend",'<span class="tag-edit">alterada</span>');
  refreshRequest();
}

function seek(seconds) {
  if(tab!=="episodio"){tab="episodio";renderPackage();}
  const video=$("#video");
  if(!video) return;
  video.currentTime=Number(seconds);
  video.play().catch(()=>{});
  video.scrollIntoView({block:"nearest",behavior:"smooth"});
}

$("#package").addEventListener("input",e=>{dirty=true;if(e.target.closest("[data-round]"))record(e.target);
  if(e.target.id==="note"){const b=document.querySelector("[data-produce]");if(b)b.textContent=Object.keys(edits).length||e.target.value.trim()?"Produzir nova versão":"Refazer o pacote";}});
$("#package").onclick=e=>{
  const b=e.target.closest("button");
  if(!b)return;
  if(b.dataset.tab){tab=b.dataset.tab;renderPackage();return;}
  if(b.dataset.cover){b.disabled=true;action("cover",{choice:Number(b.dataset.cover)}).then(()=>notice("Capa escolhida.")).catch(error=>{b.disabled=false;showError(error);});return;}
  if(b.dataset.seek!==undefined){seek(b.dataset.seek);return;}
  if(b.dataset.toggle!==undefined){const i=Number(b.dataset.toggle);openRound=openRound===i?null:i;renderPackage();if(openRound!==null)document.querySelector('[data-round="'+i+'"]')?.scrollIntoView({block:"nearest"});return;}
  if(b.dataset.open!==undefined){openRound=Number(b.dataset.open);renderPackage();document.querySelector('[data-round="'+openRound+'"]').scrollIntoView({block:"center",behavior:"smooth"});return;}
  if(b.dataset.undo!==undefined){delete edits[Number(b.dataset.undo)];renderPackage();return;}
  if(b.hasAttribute("data-discard")){if(confirm("Descartar as alterações das rodadas?")){edits={};renderPackage();}return;}
  if(b.hasAttribute("data-note")){
    const note=$("#note").value.trim();
    if(!note){showError(new Error("Escreva o comentário antes de salvar."));return;}
    b.disabled=true;$("#note").value="";
    action("note",{note}).then(()=>notice("Comentário salvo.")).catch(error=>{$("#note").value=note;b.disabled=false;showError(error);});
    return;
  }
  if(b.hasAttribute("data-produce")){
    const list=Object.entries(edits).map(([i,v])=>({block:Number(i),...v}));
    const note=$("#note").value.trim();
    if(!list.length && !note && !confirm("Refazer o vídeo e os Shorts com o mesmo roteiro?"))return;
    b.disabled=true;
    action("revise",{edits:list,note}).then(()=>{edits={};$("#note").value="";refreshRequest();notice(note?"Pedido enviado: a IA de edição está aplicando na nova versão.":"Nova versão enviada para produção.");}).catch(error=>{b.disabled=false;showError(error);});
    return;
  }
  if(b.hasAttribute("data-all")){dirty=true;document.querySelectorAll("[data-select]").forEach(c=>c.checked=true);return;}
  if(b.hasAttribute("data-retry")){action("retry").catch(showError);return;}
  if(b.dataset.resume){action("resume-upload",{kind:b.dataset.resume}).catch(showError);return;}
  if(b.dataset.posted){b.disabled=true;action("posted",{kind:b.dataset.kind,platform:b.dataset.posted,posted:b.dataset.value==="true"}).catch(error=>{b.disabled=false;showError(error);});return;}
  const mode=b.dataset.mode;
  if(!mode)return;
  const pieces=[...document.querySelectorAll("[data-select]:checked")].map(c=>{
    const node=c.closest(".pk-piece"), kind=node.dataset.kind;
    const value=key=>node.querySelector('[data-field="'+key+'"]').value;
    const platforms=[...node.querySelectorAll("[data-platform]:checked")].map(x=>x.dataset.platform);
    return {kind,hash:pack.items.find(i=>i.kind===kind).hash,title:value("title"),description:value("description"),slot:value("slot")+":00-03:00",hold:mode==="hold",platforms};
  });
  if(!pieces.length){showError(new Error("Selecione pelo menos uma peça."));return;}
  b.disabled=true;
  if(mode==="manual"){
    action("manual",{pieces:pieces.map(({hold,...p})=>p),review_seconds:Math.floor((Date.now()-opened)/1000)}).then(()=>notice("Aprovado para postagem manual. Marque cada plataforma quando postar.")).catch(error=>{b.disabled=false;showError(error);});
    return;
  }
  action("review",{pieces,mode:mode==="hold"?"private":mode,destination:pack.channel.destination,review_seconds:Math.floor((Date.now()-opened)/1000)}).catch(error=>{b.disabled=false;showError(error);});
};
window.addEventListener("beforeunload",e=>{if(Object.keys(edits).length){e.preventDefault();e.returnValue="";}});
const form=$("#profile");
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
let ticks=0;
setInterval(()=>{ticks++;if(document.hidden || $("#config").open)return;if(view==="fabrica" || ticks%3===0)load(false).catch(showError);},5000);
