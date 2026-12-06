"use strict";

const CompanyViews = (() => {
  const running = {roteirista: "writing", produtor: "rendering"};

  function agentTasks(agent, jobs) {
    return jobs.filter(job => job[agent.role + "_id"] === agent.id && job.state === running[agent.role]);
  }

  function heading(title, description, action = "") {
    return `<div class="page-heading"><div><h1>${esc(title)}</h1>
      <p class="lead">${esc(description)}</p></div>${action}</div>`;
  }

  function jobList(jobs, empty) {
    if (!jobs.length) return `<p class="muted stage">${esc(empty)}</p>`;
    return `<div class="jobList">${jobs.map(job => `<a class="job" href="${jobLink(job)}">
      <div><strong>${esc(job.topic)}</strong><small>${esc(job.platform)} · ${job.seconds} s</small></div>
      <span class="tag ${job.state}">${states[job.state]}</span></a>`).join("")}</div>`;
  }

  function cards(state, agents) {
    if (!agents.length) return '<p class="muted stage">Nenhum agente cadastrado.</p>';
    return `<div class="cards">${agents.map(agent => {
      const tasks = agentTasks(agent, state.jobs);
      const status = agent.enabled ? (tasks.length ? `${tasks.length} em andamento` : "Disponível") : "Acesso suspenso";
      const color = agent.enabled ? (tasks.length ? "busy" : "") : "off";
      return `<a class="card agent-card" href="#agente/${agent.id}">
        <div><h3>${esc(agent.name)}</h3>
        <p class="meta">${esc(state.roles[agent.role].name)}${agent.is_primary ? " · Titular" : ""}</p>
        <span class="status"><i class="dot ${color}" aria-hidden="true"></i>${status}</span></div></a>`;
    }).join("")}</div>`;
  }

  function overview(state, filter) {
    const youtube = ["YouTube", "YouTube Shorts"];
    const jobs = state.jobs.filter(j => filter.format === "all" ||
      (filter.format === "channel" ? youtube.includes(j.platform) : j.platform === filter.format));
    const stages = [
      ["all", "Todas", jobs],
      ["production", "Em produção", jobs.filter(j => Object.values(running).includes(j.state))],
      ["review", "Em revisão", jobs.filter(j => j.state === "review")],
      ["done", "Concluídas", jobs.filter(j => j.state === "done")],
      ["attention", "Com pendência", jobs.filter(j => j.error)]
    ];
    const selected = stages.find(([id]) => id === filter.stage);
    const stageButtons = stages.map(([id,label,items]) => `<button class="stage-filter"
      data-stage="${id}" aria-pressed="${id === filter.stage}">${label} <span>${items.length}</span></button>`).join("");
    const formats = [["channel","YouTube + Shorts"],["YouTube","YouTube horizontal"],
      ["YouTube Shorts","Somente Shorts"],["all","Todos os formatos"]];
    const options = formats.map(([value,label]) => `<option value="${value}" ${value === filter.format ? "selected" : ""}>${label}</option>`).join("");
    const sectors = state.sectors.map(sector => {
      const count = state.agents.filter(agent => agent.sector === sector.id).length;
      const status = sector.workflow ? `${count} ${count === 1 ? "agente" : "agentes"}` : "Em preparação";
      return `<a class="card sector-card" href="#setor/${esc(sector.id)}">
        <div><h3>${esc(sector.name)}</h3><p class="card-description">${esc(sector.description)}</p>
        <span class="tag">${status}</span></div></a>`;
    }).join("");
    const create = (platform,label,ratio,shape) => `<button class="format-card ${shape}" data-create="${platform}">
      <span class="format-art" aria-hidden="true"><i></i></span>
      <span class="format-caption"><strong>${label}</strong><small>${ratio}</small></span></button>`;
    const queue = selected[2].length ? jobList(selected[2], "") :
      `<div class="queue-empty"><strong>${jobs.length ? "Nenhuma produção nesta etapa." : "Nenhuma produção neste formato."}</strong>
      <p>${jobs.length ? "Selecione outra etapa para consultar a fila." : "Crie um vídeo acima ou consulte os outros formatos."}</p></div>`;
    return `<section class="studio-hero"><div><h1>Estúdio do YouTube</h1><p>Escolha o formato para abrir um briefing.</p></div>
      <div class="create-formats">${create("YouTube","Criar vídeo","Horizontal · 16:9","wide")}
      ${create("YouTube Shorts","Criar Short","Vertical · 9:16","tall")}</div></section>
      <div class="desk"><section class="desk-panel"><div class="desk-title"><h2>Fila de produção</h2>
        <select aria-label="Filtrar produções por formato" id="dashboard-format">${options}</select></div>
        <div class="stage-filters" role="group" aria-label="Etapa da produção">${stageButtons}</div>${queue}</section>
      <aside class="desk-panel shortcuts"><h2>Acesso rápido</h2>
        <a href="#setor/video">Biblioteca de vídeos <span>→</span></a>
        <a href="#equipe">Equipe e permissões <span>→</span></a>
        ${state.paperclip ? '<a href="http://127.0.0.1:3100" target="_blank" rel="noreferrer">Paperclip <span>↗</span></a>' : '<button id="paperclip-connect">Conectar Paperclip local</button>'}
        <a href="https://studio.youtube.com/" target="_blank" rel="noreferrer">YouTube Studio <span>↗</span></a>
      </aside></div>
      <details class="other-sectors"><summary>Setores da empresa</summary><div class="cards">${sectors}</div>
      <button id="new-sector">Novo setor</button></details>`;
  }

  function sectorPage(state, sector) {
    if (!sector) return '<a href="#painel">Voltar à central</a><p>Setor não encontrado.</p>';
    const action = sector.workflow === "video" ? '<button class="primary" id="new">Novo vídeo</button>' : "";
    const title = heading(sector.name, sector.description, action);
    if (!sector.workflow) return `${title}<section class="panel"><h2>Em preparação</h2>
      <p class="stage">Este setor estará disponível quando seu primeiro fluxo for implementado.</p></section>`;
    const agents = state.agents.filter(agent => agent.sector === sector.id);
    const jobs = state.jobs.filter(job => job.sector === sector.id);
    const paperclip = state.paperclip ? '<p class="meta">Paperclip configurado para novas produções.</p>' :
      '<button id="paperclip-connect">Conectar Paperclip local</button>';
    return `${title}${paperclip}<section class="section"><div class="row"><h2>Agentes do setor</h2>
      <button id="new-agent">Cadastrar agente</button></div>${cards(state, agents)}</section>
      <section class="section"><h2>Produções</h2>${jobList(jobs, "Crie um vídeo para iniciar a produção.")}</section>`;
  }

  function team(state) {
    return heading("Equipe e acessos", "Acompanhe o trabalho dos agentes e configure suas permissões.",
      '<button id="new-agent" class="primary">Cadastrar agente</button>') + cards(state, state.agents);
  }

  function agentPage(state, agent) {
    if (!agent) return '<a href="#equipe">Voltar à equipe</a><p>Agente não encontrado.</p>';
    const role = state.roles[agent.role];
    const sector = state.sectors.find(item => item.id === agent.sector);
    const tasks = agentTasks(agent, state.jobs);
    const tools = role.tools.map(tool => `<li>${esc(tool)} · ${agent.enabled ? "Autorizado" : "Suspenso"}</li>`);
    if (agent.role === "roteirista") {
      tools.push(`<li>Ollama · ${agent.enabled && agent.ollama ? "Autorizado" : "Sem acesso"}</li>`);
    }
    return `<a class="back" href="#equipe">← Equipe</a>
      ${heading(agent.name, role.name + " · " + sector.name,
        `<button data-edit-agent="${agent.id}">Editar agente</button>`)}
      <p class="meta">${agent.enabled ? "Execução permitida" : "Execução suspensa"}${agent.is_primary ? " · Titular para novas produções" : ""}</p>
      <div class="details"><section class="panel"><h2>Em andamento</h2>
        ${jobList(tasks, "Nenhuma tarefa em andamento.")}
        <h2 class="section">Última atividade</h2>
        <p class="stage">${esc(agent.last_activity || "Sem atividade registrada.")}</p>
      </section><aside class="panel"><h2>Ferramentas e acesso</h2>
        <p class="stage">${esc(role.description)}</p><ul class="tool-list">${tools.join("")}</ul></aside></div>`;
  }

  function feed(state, items) {
    if (!items.length) return '<p class="muted stage">Nenhum evento encontrado.</p>';
    return `<ol class="feed">${items.map(event => {
      const date = new Date(event.stamp * 1000);
      const sector = state.sectors.find(item => item.id === event.sector);
      const link = event.job ? ` <a class="link" href="#video/${event.job}">#${event.job}</a>` : "";
      return `<li><time datetime="${date.toISOString()}" title="${esc(date.toLocaleString("pt-BR"))}">
        ${date.toLocaleTimeString("pt-BR", {hour: "2-digit", minute: "2-digit"})}</time>
        <b>${esc(event.agent)}</b><span>${esc(event.detail)}${link}
        <small class="event-sector">${esc(sector?.name)}</small></span></li>`;
    }).join("")}</ol>`;
  }

  function activity(state, filter) {
    const options = (items, selected) => items.map(item =>
      `<option value="${esc(item.id)}"${String(item.id) === selected ? " selected" : ""}>${esc(item.name)}</option>`).join("");
    const items = state.events.filter(event => (!filter.sector || event.sector === filter.sector)
      && (!filter.agent || String(event.agent_id) === filter.agent));
    const agents = state.agents.filter(agent => !filter.sector || agent.sector === filter.sector);
    return `${heading("Atividade", "Últimos 150 eventos registrados na empresa.")}
      <section class="panel"><div class="filters">
        <label>Setor<select data-filter="sector"><option value="">Todos os setores</option>
          ${options(state.sectors, filter.sector)}</select></label>
        <label>Agente<select data-filter="agent"><option value="">Todos os agentes</option>
          ${options(agents, filter.agent)}</select></label>
      </div>${feed(state, items)}</section>`;
  }

  function assignments(state, job) {
    return Object.keys(state.roles).map(role => {
      const agent = state.agents.find(item => item.id === job[role + "_id"]);
      return agent ? `<li><a class="link" href="#agente/${agent.id}">${esc(agent.name)}</a>
        <small>${esc(state.roles[role].name)}</small></li>` : "";
    }).join("");
  }

  return {overview, sectorPage, team, agentPage, activity, feed, assignments};
})();
