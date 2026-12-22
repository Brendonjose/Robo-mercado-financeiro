/* Formulários de Investimentos: ao enviar, levam os filtros que estão na tela; recusados, mostram o campo errado.
   Roda antes de graficos.js, que lê os filtros do endereço. */
(function () {
  'use strict';
  document.addEventListener('submit', (e) => {
    const volta = e.target.elements.volta;
    if (volta) volta.value = location.search.slice(1);
  }, true);

  const form = document.querySelector('form[data-recusado]');
  if (!form) return;
  history.replaceState(null, '', form.dataset.recusado);
  const campo = form.querySelector('[aria-invalid="true"]');
  if (!campo) return;
  const mostrar = () => campo.closest('.campo').scrollIntoView({ block: 'center', behavior: 'instant' });
  campo.focus({ preventScroll: true });
  mostrar();
  // os gráficos de cima ainda mudam de altura enquanto carregam: segura o campo no lugar até a pessoa mexer
  const olho = new ResizeObserver(mostrar), parar = () => olho.disconnect();
  olho.observe(document.getElementById('conteudo'));
  ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach((n) => addEventListener(n, parar, { once: true, passive: true }));
  setTimeout(parar, 4000);
})();
