/* Botões do cabeçalho: esconder valores, modo noturno e menus que abrem. A escolha fica no navegador. */
(function () {
  'use strict';
  const raiz = document.documentElement;
  const guardar = (chave, valor) => { try { localStorage.setItem(chave, valor); } catch (e) { /* navegação privada */ } };

  function mostrarEstado() {
    const noturno = raiz.dataset.tema === 'escuro', escondido = raiz.classList.contains('esconder');
    document.querySelectorAll('[data-noturno]').forEach((b) => {
      b.setAttribute('aria-pressed', noturno);
      b.title = noturno ? 'Voltar ao modo claro' : 'Modo noturno';
      b.setAttribute('aria-label', b.title);
    });
    document.querySelectorAll('[data-esconder]').forEach((b) => {
      b.setAttribute('aria-pressed', escondido);
      b.title = escondido ? 'Mostrar valores' : 'Esconder valores';
      b.setAttribute('aria-label', b.title);
    });
    const cor = getComputedStyle(raiz).getPropertyValue('--topo').trim();
    if (cor) document.querySelector('meta[name="theme-color"]').content = cor;
  }

  function mudou() {
    mostrarEstado();
    document.dispatchEvent(new CustomEvent('aparencia'));       // os gráficos se redesenham
  }

  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-noturno]')) {
      if (raiz.dataset.tema === 'escuro') delete raiz.dataset.tema; else raiz.dataset.tema = 'escuro';
      guardar('tema', raiz.dataset.tema || 'claro');
      mudou();
    } else if (e.target.closest('[data-esconder]')) {
      guardar('valores', raiz.classList.toggle('esconder') ? 'escondidos' : 'visiveis');
      mudou();
    }
    // toque fora, ou num link de dentro, fecha o menu aberto
    document.querySelectorAll('details.suspenso[open]').forEach((d) => {
      if (!d.contains(e.target) || e.target.closest('.suspenso-lista a')) d.open = false;
    });
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    document.querySelectorAll('details.suspenso[open]').forEach((d) => { d.open = false; d.querySelector('summary').focus(); });
  });
  mostrarEstado();
})();
