/* Busca de empresa: sugere enquanto a pessoa digita. Sem este arquivo, o formulário leva à página de resultados.
   Texto de dado entra sempre por textContent. Também leva ao campo recusado do pedido. */
(function () {
  'use strict';
  const erro = document.querySelector('.campo-erro');
  if (erro) erro.scrollIntoView({ block: 'center', behavior: 'instant' });

  const form = document.querySelector('.procura');
  if (!form) return;
  const campo = form.querySelector('input'), lista = form.querySelector('.procura-lista'), recado = form.querySelector('[role=status]');
  let vez = 0, espera;

  const fechar = () => { vez += 1; clearTimeout(espera); lista.hidden = true; lista.replaceChildren(); recado.textContent = ''; };
  function item(x) {
    const li = document.createElement('li'), a = document.createElement('a'), b = document.createElement('b');
    const nome = document.createElement('small'), nivel = document.createElement('span');
    a.href = '/longo-prazo/empresa/' + encodeURIComponent(x.ticker);
    b.textContent = x.ticker;
    nome.textContent = x.nome;
    nivel.textContent = x.nome_nivel;
    a.append(b, nome, nivel);
    li.append(a);
    return li;
  }
  async function sugerir() {
    const minha = ++vez, q = campo.value.trim();
    if (q.length < 2) { fechar(); return; }
    try {
      const r = await fetch('/dados/longo-prazo/busca?' + new URLSearchParams({ q }));
      if (!r.ok) throw new Error(r.status);
      const { itens } = await r.json();
      if (minha !== vez) return;
      lista.replaceChildren(...itens.slice(0, 6).map(item));
      lista.hidden = !itens.length;
      recado.textContent = itens.length ? itens.length + ' sugestões' : 'Nenhuma sugestão';
    } catch (e) {
      if (minha === vez) fechar();            // o botão Procurar continua funcionando
    }
  }
  campo.addEventListener('input', () => { clearTimeout(espera); espera = setTimeout(sugerir, 180); });
  form.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { fechar(); campo.focus(); return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' || lista.hidden) return;
    e.preventDefault();
    const pontos = [campo, ...lista.querySelectorAll('a')], i = pontos.indexOf(document.activeElement);
    pontos[(i + (e.key === 'ArrowDown' ? 1 : -1) + pontos.length) % pontos.length].focus();
  });
  document.addEventListener('click', (e) => { if (!form.contains(e.target)) fechar(); });
})();
