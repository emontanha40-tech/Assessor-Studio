/* Tema "Conversa" — comportamento leve (sem dependências).
   - saudação da tela inicial com cascata + blur→nítido (IntersectionObserver, com fail-safe)
   - botão de enviar "apagado" quando o campo está vazio
   - cabeçalho compacto + barra de progresso de rolagem
   - cartões "Aprovar?" (permissões) renderizados no chat
   Fail-safe: sem JS, com ?static=true ou prefers-reduced-motion tudo continua visível. */
(function () {
  'use strict';
  var doc = document, root = doc.documentElement;

  // ---------- modo estático e tema (?static=true, ?tema=claro|escuro) ----------
  var params = new URLSearchParams(location.search);
  if (params.get('static') === 'true') root.classList.add('static-mode');
  try {
    var t = params.get('tema') || localStorage.getItem('studioTema');
    if (t === 'claro' || t === 'escuro') {
      root.setAttribute('data-theme', t);
      if (params.get('tema')) localStorage.setItem('studioTema', t);
    }
  } catch (e) { /* armazenamento indisponível: segue o tema do aparelho */ }
  root.classList.add('js-ok');

  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function $(id) { return doc.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // ---------- tela inicial (chat vazio) ----------
  var SPARK = '<svg class="hero-spark" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round" aria-hidden="true">' +
    '<path d="M24 5v38M5 24h38M10.6 10.6l26.8 26.8M37.4 10.6 10.6 37.4"/></svg>';
  var SUGESTOES = [
    ['Ver como estão os projetos', 'Como estão os projetos agora? Me dê um resumo curto.'],
    ['Corrigir um erro', 'Encontrei um erro: '],
    ['Criar uma melhoria', 'Quero criar uma melhoria: '],
    ['Explicar o que mudou', 'Explique, em palavras simples, o que mudou hoje.']
  ];

  function saudacao() {
    var h = new Date().getHours();
    return h < 5 ? 'Boa madrugada' : h < 12 ? 'Bom dia' : h < 18 ? 'Boa tarde' : 'Boa noite';
  }

  function heroHtml() {
    var chips = SUGESTOES.map(function (s, i) {
      return '<button type="button" class="hero-chip" data-sug="' + i + '">' + esc(s[0]) + '</button>';
    }).join('');
    return '<div data-reveal>' + SPARK + '</div>' +
      '<h1 class="hero-title" data-reveal>' + saudacao() + '</h1>' +
      '<p class="hero-sub" data-reveal>Em que posso ajudar hoje?</p>' +
      '<div class="hero-chips" data-reveal>' + chips + '</div>';
  }

  function chatTemConversa(chat) {
    return !!chat.querySelector('.msg, .approval-card, .pipeline-card');
  }

  function revelar(el) {
    if (reduce || root.classList.contains('static-mode') || !('IntersectionObserver' in window)) {
      el.classList.add('is-in'); return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { if (en.isIntersecting) { el.classList.add('is-in'); io.disconnect(); } });
    }, { threshold: 0.05 });
    io.observe(el);
    setTimeout(function () { el.classList.add('is-in'); }, 1200); // fail-safe: nunca fica invisível
  }

  function atualizarHero() {
    var chat = $('chat');
    if (!chat) return;
    var hero = chat.querySelector('.empty-hero');
    if (chatTemConversa(chat)) { if (hero) hero.remove(); return; }
    if (hero) return;
    hero = doc.createElement('div');
    hero.className = 'empty-hero';
    hero.innerHTML = heroHtml();
    chat.appendChild(hero);
    revelar(hero);
    hero.addEventListener('click', function (ev) {
      var b = ev.target.closest && ev.target.closest('.hero-chip');
      if (!b) return;
      var inp = $('msgInput');
      if (!inp) return;
      inp.value = SUGESTOES[+b.getAttribute('data-sug')][1];
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      inp.focus();
    });
  }

  // ---------- botão de enviar apagado quando vazio ----------
  function marcarEnvio() {
    var inp = $('msgInput'), btn = doc.querySelector('.composer .btn-send');
    if (!inp || !btn) return;
    btn.classList.toggle('is-empty', !inp.value.trim());
  }

  // ---------- cabeçalho compacto + progresso de rolagem ----------
  function ligarRolagem() {
    var chat = $('chat'), header = doc.querySelector('header');
    if (!chat || !header) return;
    var bar = doc.createElement('div');
    bar.id = 'scrollProgress';
    bar.setAttribute('aria-hidden', 'true');
    header.appendChild(bar);
    var ticking = false;
    chat.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () {
        var max = chat.scrollHeight - chat.clientHeight;
        bar.style.transform = 'scaleX(' + (max > 0 ? Math.min(1, chat.scrollTop / max) : 0) + ')';
        header.classList.toggle('is-scrolled', chat.scrollTop > 8);
        ticking = false;
      });
    }, { passive: true });
  }

  // ---------- cartões "Aprovar?" ----------
  var cartoes = {};

  function cartaoHtml(a) {
    var bloqueado = a.can_approve === false;
    var titulo = '<p class="ap-title">' + (bloqueado ? '🚫 ' : '⏸️ ') + esc(a.title || 'Preciso da sua aprovação') + '</p>';
    var porque = a.why ? '<p class="ap-why">' + esc(a.why) + '</p>' : '';
    var cmd = a.detail ? '<code class="ap-cmd">' + esc(a.detail) + '</code>' : '';
    var acoes = bloqueado
      ? '<p class="ap-state">Bloqueado por segurança: não posso liberar isto. Peça de outro jeito ou faça você mesmo.</p>'
      : '<div class="ap-actions"><button type="button" class="ap-yes">Aprovar e continuar</button>' +
        '<button type="button" class="ap-no">Recusar</button></div>';
    return titulo + porque + cmd + acoes;
  }

  function decidir(card, a, aprovar) {
    var botoes = card.querySelectorAll('button');
    botoes.forEach(function (b) { b.disabled = true; });
    fetch('/api/approvals/' + encodeURIComponent(a.id) + '/decide', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approve: aprovar })
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        var acoes = card.querySelector('.ap-actions');
        var estado = doc.createElement('p');
        estado.className = 'ap-state';
        if (!res.ok) {
          estado.textContent = '⚠️ ' + ((res.d && res.d.detail) || 'Não foi possível registrar sua decisão.');
          botoes.forEach(function (b) { b.disabled = false; });
          card.appendChild(estado);
          return;
        }
        if (acoes) acoes.remove();
        estado.textContent = aprovar ? '✅ Aprovado. Continuando…' : '✋ Recusado. Não vou fazer isso.';
        card.appendChild(estado);
        if (aprovar && res.d.job_id && typeof followApprovedJob === 'function') {
          followApprovedJob(res.d.job_id, res.d.eta_label, res.d.eta_secs);
        }
      })
      .catch(function () {
        botoes.forEach(function (b) { b.disabled = false; });
        var e = doc.createElement('p');
        e.className = 'ap-state'; e.textContent = '⚠️ Falha de rede. Tente de novo.';
        card.appendChild(e);
      });
  }

  function renderApprovalCards(lista) {
    var chat = $('chat');
    if (!chat || !Array.isArray(lista)) return;
    lista.forEach(function (a) {
      if (!a || !a.id || cartoes[a.id]) return;
      var card = doc.createElement('div');
      card.className = 'approval-card' + (a.can_approve === false ? ' is-blocked' : '');
      card.setAttribute('role', 'group');
      card.setAttribute('aria-label', 'Pedido de aprovação');
      card.innerHTML = cartaoHtml(a);
      var yes = card.querySelector('.ap-yes'), no = card.querySelector('.ap-no');
      if (yes) yes.addEventListener('click', function () { decidir(card, a, true); });
      if (no) no.addEventListener('click', function () { decidir(card, a, false); });
      cartoes[a.id] = card;
      chat.appendChild(card);
      chat.scrollTop = chat.scrollHeight;
    });
  }
  window.renderApprovalCards = renderApprovalCards;

  function carregarPendentes() {
    fetch('/api/approvals?status=pending', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d && d.approvals) renderApprovalCards(d.approvals); })
      .catch(function () { /* sem aprovações pendentes ou sem rede: segue */ });
  }


  // ---------- botões brancos de próximos passos ----------
  function limparOpcoesAntigas() {
    var chat = $('chat');
    if (!chat) return;
    chat.querySelectorAll('.opt-row').forEach(function (r) {
      if (r.nextElementSibling) r.remove();   // algo novo apareceu depois: as sugestões antigas saem
    });
  }

  function proximoPasso(texto) {
    var m = String(texto || '').match(/PRÓXIMO PASSO\*?\*?\s*\n+([\s\S]{8,280})/i);
    if (!m) return '';
    return m[1].split(/\n\n|Otimização Automática|Higiene Automática/i)[0].replace(/[*`•]/g, '').trim().slice(0, 200);
  }

  function ofertarOpcoes(opcoes, respostaTexto) {
    var chat = $('chat');
    if (!chat || typeof sendMsg !== 'function') return;
    var lista = (Array.isArray(opcoes) ? opcoes : []).map(function (o) { return String(o || '').trim(); })
      .filter(Boolean).slice(0, 4);
    var itens = lista.map(function (o) { return { rotulo: o, comando: o, principal: false }; });
    if (!itens.length) {
      var prox = proximoPasso(respostaTexto);
      if (prox) itens.push({ rotulo: 'Executar o próximo passo', principal: true,
        comando: 'Autorizado: execute o próximo passo (' + prox + ')' });
    }
    if (!itens.length) return;
    var row = doc.createElement('div');
    row.className = 'opt-row';
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', 'Sugestões de próximos passos');
    itens.forEach(function (it) {
      var b = doc.createElement('button');
      b.type = 'button';
      b.className = 'opt-chip' + (it.principal ? ' is-main' : '');
      b.textContent = it.rotulo;
      b.addEventListener('click', function () {
        row.remove();
        sendMsg(it.comando, { displayText: it.rotulo });
      });
      row.appendChild(b);
    });
    chat.appendChild(row);
    chat.scrollTop = chat.scrollHeight;
  }
  window.ofertarOpcoes = ofertarOpcoes;

  // ---------- início ----------
  function iniciar() {
    var chat = $('chat');
    atualizarHero();
    if (chat && 'MutationObserver' in window) {
      new MutationObserver(function () { atualizarHero(); limparOpcoesAntigas(); }).observe(chat, { childList: true });
    }
    var inp = $('msgInput');
    if (inp) {
      inp.placeholder = 'Como posso ajudar hoje?';
      inp.addEventListener('input', marcarEnvio);
      new MutationObserver(marcarEnvio).observe(inp, { attributes: true });
    }
    marcarEnvio();
    setInterval(marcarEnvio, 800); // o campo é limpo por código ao enviar
    ligarRolagem();
    setTimeout(carregarPendentes, 1500);
  }

  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
