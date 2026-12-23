/* Botões do cabeçalho (esconder valores, modo noturno e menus que abrem; a escolha fica no navegador) e
   comportamento comum dos formulários que gravam. */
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

  // ------------------------------------------------------------ formulários que gravam
  // <form data-condicional>: [data-so-se="tipo=a|b"] só aparece, e só é enviado, com uma dessas escolhas
  function condicional(form) {
    form.querySelectorAll('[data-so-se]').forEach((x) => {
      const [nome, valores] = x.dataset.soSe.split('='), liga = valores.split('|').includes(new FormData(form).get(nome));
      x.hidden = !liga;
      x.querySelectorAll('input, select').forEach((c) => { c.disabled = !liga; });
    });
  }
  const condicionais = () => document.querySelectorAll('form[data-condicional]').forEach(condicional);
  condicionais();
  document.addEventListener('change', (e) => { if (e.target.form?.dataset.condicional !== undefined) condicional(e.target.form); });

  // <input type="file" data-limite="bytes" data-limite-aviso="texto">: arquivo grande nem sai do computador
  function conferirArquivo(campo) {
    const grande = campo.files[0]?.size > +campo.dataset.limite, caixa = campo.closest('label');
    caixa.querySelector('.campo-erro')?.remove();
    if (!grande) return true;
    const aviso = Object.assign(document.createElement('strong'), { className: 'campo-erro', textContent: campo.dataset.limiteAviso });
    aviso.setAttribute('role', 'alert');
    caixa.append(aviso);
    return false;
  }
  document.addEventListener('change', (e) => { if (e.target.dataset?.limite) conferirArquivo(e.target); });
  document.addEventListener('submit', (e) => {
    const campo = e.target.querySelector('input[data-limite]');
    if (campo && !conferirArquivo(campo)) { e.preventDefault(); campo.focus(); }
  });

  // extrato em conferência: o saldo acompanha cada resposta. Enquanto espera, ou se falhar, não há número na tela
  const saldo = document.querySelector('[data-saldo]');
  if (saldo) {
    const form = saldo.closest('form');
    let pedido = 0;
    const dizer = (texto) => saldo.replaceChildren(Object.assign(document.createElement('p'), { className: 'nota', textContent: texto }));
    form.addEventListener('change', async (e) => {
      if (!e.target.name.startsWith('par_')) return;
      const meu = ++pedido;
      dizer('Calculando o saldo com essa resposta…');
      try {
        const r = await fetch(saldo.dataset.saldo, { method: 'POST', body: new URLSearchParams(new FormData(form)) });
        if (!r.ok && r.status !== 409) throw new Error(r.status);
        const trecho = await r.text();
        if (meu === pedido) saldo.replaceChildren(...new DOMParser().parseFromString(trecho, 'text/html').body.childNodes);
      } catch (erro) {
        if (meu === pedido) dizer('Não deu para calcular o saldo agora. Você pode salvar mesmo assim: o saldo final aparece depois.');
      }
    });
  }

  // dois toques seguidos em "Salvar" não gravam duas vezes
  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (form.method !== 'post' || e.defaultPrevented) return;
    if (form.dataset.enviando) e.preventDefault(); else form.dataset.enviando = '1';
  });
  addEventListener('pageshow', () => {        // voltou pelo botão do navegador
    document.querySelectorAll('form[data-enviando]').forEach((f) => { delete f.dataset.enviando; });
    condicionais();
  });

  /* Preços da bolsa: com a aba à vista, /dados/precos vem ao abrir e depois a cada minuto, e só os números mudam
     (tabela na mesma ordem, formulários intactos; os gráficos ficam para quando a página for aberta de novo).
     Chaves: as de `patrimonio`, "campo:ATIVO" de `posicoes` e "total:TIPO" ("total:" = tudo).
       data-valor + data-de="/dados/precos" dinheiro   data-preco-pct         porcentagem (data-sem-sinal, data-pinta)
       data-preco-cotacao="ATIVO"           preço e dia data-preco-palavra    data-palavras="ganho|perda|zero"
       data-preco-nota="nota|nota_curta"    de quando são os preços */
  function mostrarPrecos(d) {
    const { dinheiro, pct, quando, pintarSinal } = window.formatos;
    const n = { ...d.patrimonio, 'total:': d.patrimonio.valor }, ativos = {};
    Object.entries(d.por_tipo).forEach(([tipo, valor]) => { n['total:' + tipo] = valor; });
    d.posicoes.forEach((p) => {
      ativos[p.ticker] = p;
      ['valor', 'resultado', 'resultado_pct', 'parte'].forEach((campo) => { n[campo + ':' + p.ticker] = p[campo]; });
    });
    const cada = (atributo, fazer) => document.querySelectorAll('[' + atributo + ']').forEach((x) => {
      const v = n[x.getAttribute(atributo)];
      if (v !== undefined) fazer(x, v);         // ativo que não está mais na carteira fica como estava
    });
    document.querySelectorAll('[data-valor][data-de="/dados/precos"]').forEach((x) => {
      const v = n[x.dataset.valor], sinal = x.dataset.sinal !== undefined;
      if (v === undefined) return;
      x.replaceChildren(...dinheiro(v, sinal).childNodes);
      if (sinal) pintarSinal(x, v);
    });
    cada('data-preco-pct', (x, v) => {
      x.textContent = pct(v, x.dataset.semSinal === undefined);
      if (x.dataset.pinta !== undefined) pintarSinal(x, v);
    });
    cada('data-preco-palavra', (x, v) => { x.textContent = x.dataset.palavras.split('|')[v > 0 ? 0 : v < 0 ? 1 : 2]; });
    document.querySelectorAll('[data-preco-cotacao]').forEach((x) => {
      const p = ativos[x.dataset.precoCotacao];
      if (p && p.preco !== null) x.replaceChildren(dinheiro(p.preco), Object.assign(document.createElement('small'), { textContent: quando(p.data) }));
    });
    document.querySelectorAll('[data-preco-nota]').forEach((x) => { x.textContent = d[x.dataset.precoNota]; });
  }
  if (document.querySelector('[data-preco-nota]')) {
    const MINUTO = 60000;
    let relogio, proximo = 0, falhas = 0, pedindo = false;
    const agendar = () => {
      clearTimeout(relogio);
      if (!document.hidden && !pedindo) relogio = setTimeout(pedir, Math.max(0, proximo - Date.now()));
    };
    async function pedir() {
      let espera;
      pedindo = true;
      try {
        const r = await fetch('/dados/precos', { signal: AbortSignal.timeout(20000) });
        if (!r.ok) throw new Error(r.status);
        const d = await r.json();
        mostrarPrecos(d);
        falhas = 0;
        // busca ainda em andamento: volta logo. Bolsa fechada: só confere de vez em quando se já abriu
        espera = d.buscando ? MINUTO / 6 : d.aberta ? MINUTO : 5 * MINUTO;
      } catch (e) {
        falhas += 1;                            // 2, 4, 8 e no máximo 15 minutos
        espera = Math.min(MINUTO * 2 ** falhas, 15 * MINUTO);
      }
      pedindo = false;
      proximo = Date.now() + espera;
      agendar();
    }
    document.addEventListener('visibilitychange', agendar);
    document.addEventListener('DOMContentLoaded', agendar);       // graficos.js já rodou
  }

  // o aviso aparece uma vez: ao atualizar ou guardar o endereço, ele não volta
  const url = new URL(location.href);
  if (url.searchParams.has('aviso') && !url.searchParams.has('erro')) {
    url.searchParams.delete('aviso');
    history.replaceState(null, '', url);
  }
})();
