/* Gráficos e filtros do site.

   <div data-grafico="linha|barras|alocacao|variacao" data-url="/dados/..."> busca o JSON e desenha.
     data-altura    altura em px
     data-deitado   barras na horizontal, com o valor na ponta
     data-clique    nome do campo do filtro que recebe a barra tocada
     data-fixo      o filtro não busca de novo (só redesenha)
   <form data-filtros="#a, #b"> filtra o que está nesses blocos (sem valor: a página toda): atualiza o
     endereço, os gráficos, os números e os blocos com data-troca, sem recarregar.
   <a data-filtro href="?mes=2027-01"> dentro do alvo aplica no formulário os campos do link. Com
     data-passo="1" (ou -1) um toque antes da resposta anterior anda mais um mês, em vez de se perder.
   data-valor="chave" e data-pct="chave" recebem `numeros[chave]` do gráfico do mesmo data-bloco,
     ou do gráfico cujo caminho está em data-de="/dados/...".
   data-limpa="campo" em volta de um filtro: mudar esse filtro esvazia o outro campo.
   <button data-escolhe="ordem=valor-asc"> dentro do alvo põe o valor no campo do formulário e aplica.
   data-leva="#bloco" no link ou em volta do gráfico: depois do toque, a tela sobe até esse bloco.
   data-baixar em volta dos botões que baixam arquivo (formaction): um por vez, com "Preparando…".
   data-se="chave" some quando o número não existe; data-so-se="p=datas" (ou "tipo=mes|ano") aparece só
     com esse filtro.

   `publico` no JSON: dado de mercado, que o botão do olho não esconde. `formato`: "cota" (com centavos no rótulo)
     ou "grande" (R$ 13,7 bi).

   O JSON vem de cerebro/web/rotas/dados.py, em centavos: aqui só se formata. Texto de dado entra
   sempre por textContent. */
(function () {
  'use strict';
  const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
  const MESES_LONGOS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
    'outubro', 'novembro', 'dezembro'];
  const ECHARTS = document.currentScript.dataset.echarts;
  const raiz = document.documentElement;
  const graficos = new Map();                 // elemento -> { dados, desenho, largura, pedido }
  const semMovimento = matchMedia('(prefers-reduced-motion: reduce)');

  // ------------------------------------------------------------ textos
  const escondido = (d) => !d?.publico && raiz.classList.contains('esconder');
  const cor = (nome) => getComputedStyle(raiz).getPropertyValue('--' + nome).trim();
  const milhar = (n) => String(n).replace(/\B(?=(\d{3})+$)/g, '.');

  function brl(centavos, sinal) {             // igual a comum.dinheiro.brl
    if (centavos === null || centavos === undefined) return '—';
    const c = Math.abs(centavos);
    const antes = centavos < 0 ? '−' : (sinal && centavos > 0 ? '+' : '');
    return antes + 'R$\u00a0' + milhar(Math.floor(c / 100)) + ',' + String(c % 100).padStart(2, '0');
  }
  const semCentavos = (centavos) => (centavos < 0 ? '−' : '') + milhar(Math.round(Math.abs(centavos) / 100));
  function curto(centavos) {                  // rótulo de eixo: 48 mil, 1,2 mi
    const r = centavos / 100, a = Math.abs(r);
    const n = (v) => v.toLocaleString('pt-BR', { maximumFractionDigits: 1 }).replace('-', '−');
    if (a >= 1e9) return n(r / 1e9) + ' bi';
    if (a >= 1e6) return n(r / 1e6) + ' mi';
    if (a >= 1e4 || (a >= 1e3 && a % 500 === 0)) return n(r / 1e3) + ' mil';
    return n(Math.round(r));
  }
  /** Valor na dica, na tabela e em cima da barra, conforme o `formato` do gráfico. */
  const valorDe = (d, v) => d.formato === 'grande' && v !== null ? (v < 0 ? '−' : '') + 'R$\u00a0' + curto(Math.abs(v)) : brl(v);
  const naBarra = (d, v) => v === null || v === undefined ? '' : d.formato === 'grande' ? curto(v)
    : d.formato === 'cota' ? brl(v).replace('R$\u00a0', '') : semCentavos(v || 0);
  const naTabela = (d, v) => d.publico ? (v === null ? 'Sem dado' : valorDe(d, v)) : dinheiro(v);
  const pct = (v, sinal) => v === null || v === undefined ? '—' : (v < 0 ? '−' : (sinal && v > 0 ? '+' : ''))
    + Math.abs(v).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%';

  function quando(d) {                        // por extenso, para a dica e a tabela
    if (d.length === 10) return d.slice(8) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4);
    if (d.length === 7) return MESES_LONGOS[+d.slice(5) - 1] + ' de ' + d.slice(0, 4);
    return d;
  }
  const mesCurto = (d, emDuasLinhas) => d.length === 4 ? d : MESES[+d.slice(5, 7) - 1]
    + (d.slice(5, 7) !== '01' ? '' : emDuasLinhas ? '\n' + d.slice(0, 4) : '/' + d.slice(2, 4));

  function somarMeses(mes, quantos) {         // AAAA-MM
    const total = +mes.slice(0, 4) * 12 + +mes.slice(5, 7) - 1 + quantos;
    return Math.floor(total / 12) + '-' + String(total % 12 + 1).padStart(2, '0');
  }

  // ------------------------------------------------------------ pedaços de página
  window.formatos = { dinheiro, pct, quando, pintarSinal };       // site.js escreve os preços novos com eles
  function no(tag, classe, texto) {
    const e = document.createElement(tag);
    if (classe) e.className = classe;
    if (texto !== undefined) e.textContent = texto;
    return e;
  }
  function dinheiro(centavos, sinal) {        // mesmo desenho do filtro `dinheiro` do servidor
    const s = no('span', 'valor'), v = no('span', 'v');
    pintarSinal(s, sinal ? centavos : 0);
    const t = brl(centavos, sinal), i = t.indexOf('R$');
    if (i < 0) v.textContent = t;
    else {
      const [inteiro, cents] = t.slice(i + 3).split(',');
      v.append(t.slice(0, i), no('small', '', 'R$\u00a0'), inteiro, no('small', '', ',' + cents));
    }
    s.append(v);
    return s;
  }
  function pintarSinal(el, v) {
    el.classList.toggle('ganho', v > 0);
    el.classList.toggle('perda', v < 0);
  }
  function tabela(cabecalho, linhas) {        // células: texto ou elemento
    const t = no('table', 'tabela'), topo = t.createTHead().insertRow(), corpo = t.createTBody();
    cabecalho.forEach((c, i) => { const th = no('th', i ? 'num' : '', c); th.scope = 'col'; topo.append(th); });
    linhas.forEach((l) => {
      const tr = corpo.insertRow();
      l.forEach((c, i) => { const td = tr.insertCell(); if (i) td.className = 'num'; td.append(c); });
    });
    const rolagem = no('div', 'tabela-rolagem');
    rolagem.append(t);
    return rolagem;
  }
  function tabelaDobrada(el, fazer) {         // só monta quando abre: um ano por dia são 366 linhas
    const velha = el.querySelector(':scope > details.dobra');
    const d = no('details', 'dobra');
    d.append(no('summary', '', 'Ver em tabela'));
    const encher = () => { if (d.open && d.children.length === 1) d.append(fazer()); };
    d.addEventListener('toggle', encher);
    if (velha) { d.open = velha.open; velha.replaceWith(d); encher(); } else el.append(d);
  }
  function legenda(el, series) {
    el.querySelector(':scope > .legenda')?.remove();
    if (series.length < 2) return;
    const ul = no('ul', 'legenda');
    series.forEach((s) => {
      const li = no('li'), i = no('i', 'marca-' + (s.estilo || 'cheia'));
      i.style.setProperty('--cor', 'var(--' + s.cor + ')');
      li.append(i, s.nome);
      ul.append(li);
    });
    el.querySelector('.grafico-tela').after(ul);
  }
  function dica(titulo, linhas, d0) {         // o valor primeiro, o nome depois
    const d = no('div', 'dica');
    d.append(no('p', 'dica-quando', titulo));
    linhas.forEach(([valor, nome, corDaLinha, estilo]) => {
      const p = no('p'), i = no('i', 'traco-' + (estilo || 'cheia'));
      i.style.setProperty('--cor', 'var(--' + corDaLinha + ')');
      p.append(i, no('b', '', escondido(d0) ? '••••' : valor), ' ' + nome);
      d.append(p);
    });
    return d;
  }

  // ------------------------------------------------------------ ECharts
  let biblioteca;
  function echartsPronto() {                  // só baixa na primeira página com gráfico
    biblioteca = biblioteca || new Promise((ok, falha) => {
      const s = document.createElement('script');
      s.src = ECHARTS;
      s.onload = () => ok(window.echarts);
      s.onerror = () => { biblioteca = null; falha(new Error('sem biblioteca')); };
      document.head.append(s);
    });
    return biblioteca;
  }
  const medidor = document.createElement('canvas').getContext('2d');
  const FONTE = 'Figtree, system-ui, sans-serif';
  function larguraTexto(textos, px, peso) {
    medidor.font = (peso || 500) + ' ' + px + 'px ' + FONTE;
    return Math.max(0, ...textos.map((t) => medidor.measureText(t).width));
  }
  const estiloDica = () => ({
    confine: true, borderWidth: 0, padding: 0, backgroundColor: 'transparent', transitionDuration: 0,
    extraCssText: 'box-shadow:none;', textStyle: { fontFamily: FONTE },
  });
  const base = () => ({
    animation: !semMovimento.matches, animationDuration: 450, animationDurationUpdate: 250,
    textStyle: { fontFamily: FONTE },
  });
  const rotulo = (extra) => ({ color: cor('apoio'), fontFamily: FONTE, fontSize: 13, ...extra });

  /** Posições do eixo que ganham rótulo, sem deixar um encostar no outro. */
  function escolherRotulos(eixo, largura, emDuasLinhas, passoDoEixo) {
    const porDia = eixo[0].length === 10 && passoDoEixo !== 'mes';
    // o ECharts mede só alguns rótulos: com a segunda linha em todos, ele reserva a altura do ano
    const duas = emDuasLinhas && eixo.some((d) => d.slice(5, 7) === '01');
    const mes = (d) => { const t = mesCurto(d, duas); return duas && !t.includes('\n') ? t + '\n ' : t; };
    let pontos = eixo.map((_, i) => i), texto = (i) => mes(eixo[i]), folga = 58;
    if (passoDoEixo === 'ano') texto = (i) => eixo[i].slice(0, 4);
    else if (porDia && (new Date(eixo[eixo.length - 1]) - new Date(eixo[0])) / 864e5 <= 70) {
      texto = (i) => +eixo[i].slice(8) + ' ' + MESES[+eixo[i].slice(5, 7) - 1];
      folga = 64;
    } else if (porDia) {                      // o primeiro dia de cada mês
      pontos = pontos.filter((i) => i > 0 && eixo[i].slice(0, 7) !== eixo[i - 1].slice(0, 7));
    }
    const cabem = Math.max(2, Math.floor(largura / folga));
    const passo = [1, 2, 3, 4, 6, 12, 24, 48].find((n) => pontos.length / n <= cabem) || Math.ceil(pontos.length / cabem);
    // de mês em mês, prefere que janeiro apareça
    const janeiro = passo > 1 ? pontos.findIndex((i) => eixo[i].slice(5, 7) === '01') : 0;
    const resto = Math.max(janeiro, 0) % passo;
    const ficam = new Set(pontos.filter((_, n) => n % passo === resto));
    return { interval: (i) => ficam.has(i), formatter: (_, i) => texto(i) };
  }

  function opcaoLinha(d, largura) {
    const visiveis = d.series.filter((s) => !s.so_tabela), n = d.eixo.length;
    return {
      ...base(),
      grid: { left: 4, right: d.passo === 'ano' ? 22 : 14,   // o último ano fica centrado na borda
              top: 12, bottom: 4, containLabel: true },
      tooltip: {
        ...estiloDica(), trigger: 'axis',
        axisPointer: { type: 'line', lineStyle: { color: cor('apoio'), width: 1, type: 'solid' } },
        formatter: (ps) => dica(quando(d.eixo[ps[0].dataIndex]), visiveis.map((s) =>
          [valorDe(d, s.valores[ps[0].dataIndex]), s.nome, s.cor, s.estilo]), d),
      },
      xAxis: {
        type: 'category', data: d.eixo, boundaryGap: false, axisTick: { show: false },
        axisLine: { lineStyle: { color: cor('linha') } }, axisLabel: rotulo({
          margin: 12, alignMaxLabel: d.passo === 'ano' ? null : 'right',      // o último dia não corta na borda
          ...escolherRotulos(d.eixo, largura - 60, false, d.passo) }),
      },
      yAxis: {
        type: 'value', scale: true, splitNumber: 4, splitLine: { lineStyle: { color: cor('linha') } },
        axisLabel: rotulo({ formatter: (v) => escondido(d) ? '••' : curto(v) }),
      },
      series: visiveis.map((s, k) => {
        const area = s.estilo === 'area', c = cor(s.cor);
        return {
          type: 'line', name: s.nome, data: s.valores, z: area ? 4 : 3 - k * .1, smooth: false, symbol: 'circle',
          // só o último ponto aparece: é o valor de agora
          showSymbol: true, showAllSymbol: true, symbolSize: (_, p) => area && p.dataIndex === n - 1 ? 9 : 0.01,
          itemStyle: { color: c, borderColor: cor('bloco'), borderWidth: area ? 2 : 0 },
          emphasis: { disabled: true },
          lineStyle: { color: c, width: area ? 2.5 : 1.75, type: s.estilo === 'tracejada' ? [6, 4] : 'solid', join: 'round', cap: 'round' },
          areaStyle: area ? {
            color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: c + '2e' }, { offset: 1, color: c + '00' }] },
          } : undefined,
        };
      }),
    };
  }

  function pintura(s, raio, fraca) {          // barra cheia, ou listrada quando é previsão
    const c = cor(s.cor);
    if (s.estilo !== 'previsto') return { color: c + (fraca ? '70' : ''), borderRadius: raio };
    return {
      color: c + '30', borderRadius: raio,
      decal: { symbol: 'rect', symbolSize: 1, color: c + (fraca ? '80' : ''), dashArrayX: [1, 0], dashArrayY: [2.5, 3.5], rotation: -Math.PI / 4 },
    };
  }

  function opcaoBarras(el, d, largura) {
    const pedido = valorDoFiltro(el), escolhido = d.eixo.includes(pedido) ? pedido : null;
    const visiveis = d.series.filter((s) => !s.so_tabela), n = d.eixo.length, pilha = visiveis.some((s) => s.pilha);
    const topo = (i) => pilha ? visiveis.reduce((t, s) => t + (s.valores[i] || 0), 0) : 0;
    const textos = pilha || visiveis.length === 1 ? d.eixo.map((_, i) => naBarra(d, pilha ? topo(i) : visiveis[0].valores[i])) : [];
    // número em cima de cada barra só quando todos cabem; aí o eixo da esquerda sobra
    const px = [13, 12].find((t) => larguraTexto(textos, t, 600) + 3 <= largura / n), cabe = textos.length > 0 && !!px;
    const negativo = visiveis.some((s) => s.valores.some((v) => v < 0));
    const apertado = largura / n < 46;        // no celular "jan/27" encostaria nos vizinhos
    return {
      ...base(),
      grid: { left: cabe ? 0 : 4, right: cabe ? 0 : 6, top: cabe ? 24 : 12, bottom: cabe && negativo ? 24 : 4, containLabel: true },
      tooltip: {
        ...estiloDica(), trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: cor('linha'), opacity: .45 } },
        formatter: (ps) => {
          const i = ps[0].dataIndex, com = visiveis.filter((s) => s.valores[i]);
          return dica(quando(d.eixo[i]), (com.length ? com : visiveis.slice(0, 1)).map((s) =>
            [d.publico ? naTabela(d, s.valores[i]) : brl(s.valores[i] || 0), s.nome, s.cor, s.estilo]), d);
        },
      },
      xAxis: {
        type: 'category', data: d.eixo, axisTick: { show: false }, axisLine: { lineStyle: { color: cor('linha') } },
        axisLabel: rotulo({ margin: 10, lineHeight: 17, ...(apertado ? { fontSize: 12 } : {}), ...escolherRotulos(d.eixo, cabe && n <= 12 ? 1e4 : largura, apertado, d.passo) }),
      },
      yAxis: {
        type: 'value', show: !cabe, splitNumber: 4, splitLine: { lineStyle: { color: cor('linha') } },
        axisLabel: rotulo({ show: !cabe, formatter: (v) => escondido(d) ? '••' : curto(v) }),
      },
      series: visiveis.map((s, k) => ({
        type: 'bar', name: s.nome, stack: s.pilha, barMaxWidth: 26, barCategoryGap: '32%', barGap: '12%', emphasis: { disabled: true },
        data: s.valores.map((v, i) => {
          const ultima = !pilha || !visiveis.slice(k + 1).some((x) => x.valores[i]);
          return {
            value: v, itemStyle: pintura(s, !ultima ? 0 : v < 0 ? [0, 0, 4, 4] : [4, 4, 0, 0], escolhido && d.eixo[i] !== escolhido),
            label: { show: cabe && ultima && (v > 0 || (d.publico && v < 0)) && !escondido(d), position: v < 0 ? 'bottom' : 'top', distance: 6, formatter: textos[i], color: cor('texto'), fontFamily: FONTE, fontSize: px, fontWeight: 600 },
          };
        }),
      })),
    };
  }

  function opcaoDeitada(el, d, largura) {
    const s = d.series.find((x) => !x.so_tabela), escolhido = valorDoFiltro(el);
    const forte = (i) => d.eixo[i] === escolhido;
    // o mês escolhido vem com centavos, igual ao total da lista dele
    const textos = s.valores.map((v, i) => forte(i) ? brl(v) : 'R$\u00a0' + semCentavos(v));
    return {
      ...base(),
      grid: { left: 58, right: larguraTexto(textos, 15, 700) + 14, top: 0, bottom: 0 },
      tooltip: {
        ...estiloDica(), trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: cor('linha'), opacity: .45 } },
        formatter: (ps) => dica(quando(d.eixo[ps[0].dataIndex]), d.series.map((x) => [brl(x.valores[ps[0].dataIndex]), x.nome, x.cor || 'linha'])),
      },
      yAxis: {
        type: 'category', data: d.eixo, inverse: true, axisTick: { show: false }, axisLine: { show: false },
        axisLabel: {
          margin: 58, align: 'left', interval: 0, fontFamily: FONTE, fontSize: 14, formatter: (v, i) => forte(i) ? '{forte|' + mesCurto(v) + '}' : mesCurto(v),
          color: cor('apoio'), rich: { forte: { color: cor('texto'), fontWeight: 700, fontSize: 14, fontFamily: FONTE } },
        },
      },
      xAxis: { type: 'value', show: false, min: 0 },
      series: [{
        type: 'bar', barWidth: 14, emphasis: { disabled: true }, showBackground: false,
        data: s.valores.map((v, i) => ({
          value: v, itemStyle: { color: cor(s.cor) + (!escolhido || forte(i) ? '' : '70'), borderRadius: [0, 4, 4, 0] },
          label: { show: true, position: 'right', distance: 8, formatter: escondido() ? '••••' : textos[i], color: cor('texto'), fontFamily: FONTE, fontSize: 14, fontWeight: forte(i) ? 700 : 500 },
        })),
      }],
    };
  }

  function opcaoVariacao(el, d, largura) {
    const emPct = d.itens[0].pct !== null && d.itens[0].pct !== undefined, emReais = !emPct || d.medida === 'valor';
    const v = (i) => emReais ? i.valor : i.pct, escolhido = valorDoFiltro(el);
    const texto = (i) => !emReais ? pct(i.pct, true) : (emPct && i.valor > 0 ? '+' : i.valor < 0 ? '−' : '') + 'R$\u00a0' + semCentavos(Math.abs(i.valor));
    const nomes = d.itens.map((i) => i.nome), corte = Math.min(200, Math.round(largura * .4));      // nome comprido quebra em duas linhas
    const lado = Math.min(corte, larguraTexto(nomes, 14, 600)) + 14, folga = larguraTexto(d.itens.map(texto), 13, 600) + 12;
    const menor = Math.min(0, ...d.itens.map(v)), maior = Math.max(0, ...d.itens.map(v));
    return {
      ...base(),
      grid: { left: lado + (menor < 0 ? folga : 0), right: maior > 0 ? folga : 8, top: 0, bottom: 0 },
      tooltip: {
        ...estiloDica(), trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: cor('linha'), opacity: .45 } },
        formatter: (ps) => {
          const i = d.itens[ps[0].dataIndex];
          return dica(i.nome, [[brl(i.valor, emPct), emPct ? (i.valor < 0 ? 'de perda' : 'de ganho') + ' (' + pct(i.pct, true) + ')' : 'no período', emPct ? (i.valor < 0 ? 'perda' : 'ganho') : i.cor || 'c1']]);
        },
      },
      yAxis: {
        type: 'category', data: nomes, inverse: true, axisTick: { show: false }, axisLine: { show: false },
        axisLabel: { inside: false, margin: lado + (menor < 0 ? folga : 0), align: 'left', interval: 0, width: corte, overflow: 'break', lineHeight: 15, color: cor('texto'), fontFamily: FONTE, fontSize: 14, fontWeight: 600 },
      },
      xAxis: { type: 'value', show: false, min: menor, max: maior || 1 },
      series: [{
        type: 'bar', barWidth: 14, emphasis: { disabled: true },
        data: d.itens.map((i) => {
          const perda = v(i) < 0;
          return {
            value: v(i), itemStyle: { color: cor(emPct ? (perda ? 'perda' : 'ganho') : i.cor || 'c1') + (!escolhido || i.nome === escolhido ? '' : '70'), borderRadius: perda ? [4, 0, 0, 4] : [0, 4, 4, 0] },
            label: { show: true, position: perda ? 'left' : 'right', distance: 7, formatter: emReais && escondido() ? '••••' : texto(i), color: cor('texto'), fontFamily: FONTE, fontSize: 13, fontWeight: 600 },
          };
        }),
      }],
    };
  }

  /** Onde está investido: barra dividida + lista (a própria lista é a tabela). */
  function desenharAlocacao(tela, d) {
    const barra = no('div', 'fatias'), t = no('table', 'fatias-lista'), corpo = t.createTBody();
    d.itens.forEach((i) => {
      const f = no('i');
      f.style.flexGrow = Math.max(i.pct, .6);
      f.style.background = 'var(--' + i.cor + ')';
      f.title = i.nome + ': ' + pct(i.pct);
      barra.append(f);
      const tr = corpo.insertRow(), nome = no('th'), m = no('i');
      nome.scope = 'row';
      m.style.background = 'var(--' + i.cor + ')';
      nome.append(m, i.nome);
      tr.append(nome);
      const valor = tr.insertCell(), parte = tr.insertCell();
      valor.append(dinheiro(i.valor));
      parte.textContent = pct(i.pct);
    });
    barra.setAttribute('aria-hidden', 'true');
    tela.removeAttribute('role');             // aqui dentro há uma tabela de verdade, não um desenho
    tela.replaceChildren(barra, t);
  }

  /** Tira desenho, legenda, nota e tabela; no lugar fica uma frase. */
  function trocarPorFrase(el, frase) {
    const g = graficos.get(el), tela = el.querySelector('.grafico-tela');
    g.desenho?.dispose();
    g.desenho = null;
    g.clique = false;
    if (el.dataset.grafico === 'alocacao') tela.replaceChildren();
    tela.hidden = true;
    el.querySelectorAll(':scope > .frase, :scope > .legenda, :scope > details.dobra, :scope > .grafico-nota').forEach((x) => x.remove());
    el.append(frase);
  }

  async function desenhar(el) {
    const g = graficos.get(el), d = g && g.dados, tela = el.querySelector('.grafico-tela'), tipo = el.dataset.grafico;
    if (!d) return;
    if (d.frase) { trocarPorFrase(el, no('p', 'frase', d.frase)); return; }
    el.querySelector(':scope > .frase')?.remove();
    tela.hidden = false;
    if (tipo === 'alocacao') { desenharAlocacao(tela, d); return; }
    const echarts = await echartsPronto();
    await document.fonts.ready;
    if (!el.isConnected || g.dados !== d) return;
    const linhas = tipo === 'variacao' ? d.itens.length : el.dataset.deitado !== undefined ? d.eixo.length : 0;
    tela.style.height = (linhas ? linhas * 33 : +el.dataset.altura || 280) + 'px';
    tela.style.minHeight = '';
    g.desenho = g.desenho || echarts.init(tela, null, { renderer: 'svg' });
    g.desenho.resize();
    g.largura = tela.clientWidth;
    const opcao = tipo === 'linha' ? opcaoLinha(d, g.largura) : tipo === 'variacao' ? opcaoVariacao(el, d, g.largura)
      : linhas ? opcaoDeitada(el, d) : opcaoBarras(el, d, g.largura);
    g.desenho.setOption(opcao, true);
    ligarClique(el, g);
    let nota = el.querySelector(':scope > .grafico-nota');
    if (tipo === 'variacao') {
      const emPct = d.itens[0].pct !== null && d.itens[0].pct !== undefined;
      if (emPct) legenda(el, [{ nome: 'Ganho', cor: 'ganho' }, { nome: 'Perda', cor: 'perda' }]);
      tabelaDobrada(el, () => tabela(emPct ? ['Ativo', 'Variação', 'Ganho ou perda'] : ['Categoria', 'Valor'],
        d.itens.map((i) => emPct ? [i.nome, pct(i.pct, true), dinheiro(i.valor, true)] : [i.nome, dinheiro(i.valor)])));
    } else {
      legenda(el, d.series.filter((s) => !s.so_tabela));
      tabelaDobrada(el, () => tabela([{ 10: 'Data', 4: 'Ano' }[d.eixo[0].length] || 'Mês', ...d.series.map((s) => s.nome)],
        d.eixo.map((x, i) => [quando(x), ...d.series.map((s) => naTabela(d, s.valores[i]))])));
    }
    if (d.nota) {
      nota = nota || el.insertBefore(no('p', 'nota grafico-nota'), el.querySelector(':scope > details.dobra'));
      nota.textContent = d.nota;
    } else nota?.remove();
  }

  // ------------------------------------------------------------ filtros
  const formularios = () => [...document.querySelectorAll('form[data-filtros]')];
  const alvos = (form) => form.dataset.filtros ? [...document.querySelectorAll(form.dataset.filtros)] : [document.body];
  const formulariosDe = (el) => formularios().filter((f) => alvos(f).some((a) => a.contains(el)));

  function campos(form) {                     // só o preenchido; campo desligado não entra
    return [...new FormData(form)].filter(([, v]) => typeof v === 'string' && v !== '');
  }
  function valorDoFiltro(el) {
    const nome = el.dataset.clique;
    return nome && formulariosDe(el).flatMap(campos).find(([n]) => n === nome)?.[1];
  }
  function endereco(el) {
    const u = new URL(el.dataset.url, location.href);
    if (el.dataset.fixo === undefined) formulariosDe(el).flatMap(campos).forEach(([n, v]) => u.searchParams.set(n, v));
    return u.pathname + u.search;
  }

  /** Os elementos com `atributo` que recebem número deste gráfico. */
  function numerosDe(el, atributo) {
    const caminho = new URL(el.dataset.url, location.href).pathname, bloco = el.closest('[data-bloco]');
    return [...document.querySelectorAll(`[${atributo}]`)].filter((x) =>
      x.dataset.de ? x.dataset.de === caminho : bloco && x.closest('[data-bloco]') === bloco);
  }
  /** O filtro mudou e o dado novo não veio: o número velho não pode ficar como se fosse dele. */
  function apagarNumeros(el, numeros) {
    numerosDe(el, 'data-valor').filter((x) => x.dataset.valor in numeros).forEach((x) => {
      x.replaceChildren(...dinheiro(null).childNodes);
      pintarSinal(x, 0);
    });
    numerosDe(el, 'data-pct').filter((x) => x.dataset.pct in numeros).forEach((x) => { x.textContent = '—'; });
  }

  function preencherNumeros(el, d) {
    const meus = (atributo) => numerosDe(el, atributo);
    meus('data-valor').forEach((x) => {
      if (!(x.dataset.valor in d.numeros)) return;
      const n = d.numeros[x.dataset.valor], sinal = x.dataset.sinal !== undefined;
      x.replaceChildren(...dinheiro(n, sinal).childNodes);
      if (sinal) pintarSinal(x, n || 0);
    });
    meus('data-pct').forEach((x) => {
      const n = d.numeros[x.dataset.pct];
      x.textContent = n === null || n === undefined ? '' : '(' + pct(n, true) + ')';
    });
    meus('data-se').forEach((x) => { x.hidden = d.numeros[x.dataset.se] === null || d.numeros[x.dataset.se] === undefined; });
  }

  const pedidos = new Map();                  // o mesmo endereço, pedido por dois gráficos, vai uma vez
  function buscar(url) {
    if (!pedidos.has(url)) {
      pedidos.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
        .finally(() => pedidos.delete(url)));
    }
    return pedidos.get(url);
  }

  async function carregar(el) {
    const g = graficos.get(el) || {}, vez = g.pedido = (g.pedido || 0) + 1;
    graficos.set(el, g);
    el.setAttribute('aria-busy', 'true');
    try {
      const d = await buscar(endereco(el));
      if (g.pedido !== vez) return;           // chegou depois de um filtro mais novo
      g.dados = d;
      preencherNumeros(el, d);
      await desenhar(el);
    } catch (e) {
      if (g.pedido === vez) falhou(el);
    } finally {
      if (g.pedido === vez) el.removeAttribute('aria-busy');
    }
  }
  function avisoDeFalha(texto, repetir) {
    const p = no('p', 'frase', texto + ' '), b = no('button', 'botao-texto', 'Tentar de novo');
    p.setAttribute('role', 'status');
    b.type = 'button';
    b.addEventListener('click', repetir);
    p.append(b);
    return p;
  }
  function falhou(el) {
    const g = graficos.get(el);
    if (g.dados) apagarNumeros(el, g.dados.numeros);
    g.dados = null;
    trocarPorFrase(el, avisoDeFalha('O gráfico não carregou.', () => carregar(el)));
  }

  function ligarClique(el, g) {
    const nome = el.dataset.clique;
    if (!nome || g.clique) return;
    g.clique = true;
    const emPe = el.dataset.grafico === 'variacao' || el.dataset.deitado !== undefined;     // um item por linha
    const linha = (e) => g.desenho && (g.dados.eixo || g.dados.itens.map((i) => i.nome))[
      g.desenho.convertFromPixel({ gridIndex: 0 }, [e.offsetX, e.offsetY])[emPe ? 1 : 0]];
    const tela = g.desenho.getZr();
    tela.on('mousemove', (e) => tela.setCursorStyle(linha(e) ? 'pointer' : 'default'));
    tela.on('click', (e) => {
      const valor = linha(e), form = formulariosDe(el).find((f) => f.elements[nome]);
      if (valor && form) { form.elements[nome].value = valor; limpar(form, form.elements[nome]); aplicar(form, el); }
    });
  }

  const vezDaTroca = new Map();               // id do bloco -> número do último pedido
  /** Refaz no servidor os blocos com data-troca (listas e tabelas) e põe no lugar dos velhos. Com
      data-troca="quieto", uma falha não escreve nada no bloco. */
  async function trocarBlocos(blocos) {
    if (!blocos.length) return;
    const vezes = new Map(blocos.map((b) => [b.id, (vezDaTroca.get(b.id) || 0) + 1]));
    vezes.forEach((vez, id) => vezDaTroca.set(id, vez));
    const doPedido = () => blocos.filter((b) => b.isConnected && vezDaTroca.get(b.id) === vezes.get(b.id));
    blocos.forEach((b) => b.setAttribute('aria-busy', 'true'));
    try {
      const r = await fetch(location.pathname + location.search);
      if (!r.ok) throw new Error(r.status);
      const pagina = new DOMParser().parseFromString(await r.text(), 'text/html');
      doPedido().forEach((velho) => {
        const novo = pagina.getElementById(velho.id);
        if (!novo) { velho.removeAttribute('aria-busy'); return; }
        const foco = velho.contains(document.activeElement) && document.activeElement.getAttribute('aria-label')?.split(',')[0];
        velho.replaceWith(document.importNode(novo, true));
        const posto = document.getElementById(velho.id);
        if (foco) [...posto.querySelectorAll('[aria-label]')].find((x) => x.getAttribute('aria-label').startsWith(foco))?.focus({ preventScroll: true });
        iniciar(posto);
        pintarBaixar();
      });
    } catch (e) {
      // o bloco fica como estava: o título dele diz de quando é
      doPedido().forEach((b) => {
        b.removeAttribute('aria-busy');
        if (b.dataset.troca === 'quieto') return;      // só um recado do formulário: quem avisa é o bloco maior
        b.querySelector(':scope > .frase-troca')?.remove();
        const p = avisoDeFalha('Não deu para atualizar esta lista.', () => trocarBlocos([b]));
        p.classList.add('frase-troca');
        const titulo = b.querySelector(':scope > .sub') || b.querySelector(':scope > h2');
        if (titulo) titulo.after(p); else b.prepend(p);
      });
    }
  }

  /* Baixar arquivo: um por vez. Enquanto o servidor prepara, os botões param e o apertado diz "Preparando…". */
  let baixando = null;                        // o valor do botão apertado
  function pintarBaixar() {
    if (!baixando) return;
    document.querySelectorAll('[data-baixar] button').forEach((b) => {
      b.dataset.antes = b.dataset.antes || JSON.stringify([b.textContent, b.disabled]);
      b.disabled = true;
      if (b.value === baixando) b.textContent = 'Preparando…';
    });
  }
  async function baixar(form, botao) {
    if (baixando) return;
    const url = botao.formAction + '?' + new URLSearchParams(new FormData(form, botao));
    document.querySelectorAll('.falha-baixar').forEach((x) => x.remove());
    baixando = botao.value;
    pintarBaixar();
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(r.status);
      if (r.redirected) { location.assign(r.url); return; }           // a página diz o que corrigir
      const a = no('a'), arquivo = URL.createObjectURL(await r.blob());
      a.href = arquivo;
      a.download = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '')?.[1] || 'relatorio';
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(arquivo), 60000);
    } catch (e) {
      const p = no('p', 'nota falha-baixar', 'Não deu para preparar o arquivo. Tente de novo.');
      p.setAttribute('role', 'alert');
      document.querySelector('[data-baixar]')?.after(p);
    } finally {
      baixando = null;
      document.querySelectorAll('[data-baixar] button[data-antes]').forEach((b) => {
        [b.textContent, b.disabled] = JSON.parse(b.dataset.antes);
        delete b.dataset.antes;
      });
    }
  }

  function mostrarOpcionais(form) {
    form.querySelectorAll('[data-so-se]').forEach((x) => {
      const [nome, valores] = x.dataset.soSe.split('='), liga = valores.split('|').includes(new FormData(form).get(nome));
      x.hidden = !liga;
      x.querySelectorAll('input, select').forEach((c) => { c.disabled = !liga; });
    });
  }

  /** Tipo e ativo, ano e mês: escolher um desfaz o outro, que já não combinaria. */
  function limpar(form, campo) {
    const outro = campo.closest?.('[data-limpa]')?.dataset.limpa;
    if (outro && campo.value !== '') form.elements[outro].value = '';
  }

  function aplicar(form, origem) {
    mostrarOpcionais(form);
    const q = new URLSearchParams(location.search);
    [...form.elements].forEach((c) => c.name && q.delete(c.name));
    campos(form).forEach(([n, v]) => q.set(n, v));
    history.replaceState(null, '', location.pathname + (q.size ? '?' + q : '') + location.hash);
    const dentro = alvos(form);
    trocarBlocos(dentro.flatMap((a) => [...(a.matches('[data-troca]') ? [a] : []), ...a.querySelectorAll('[data-troca]')]));
    [...graficos.keys()].filter((el) => el.isConnected && !el.closest('[data-troca]') && dentro.some((a) => a.contains(el)))
      .forEach((el) => el.dataset.fixo === undefined ? carregar(el) : desenhar(el));
    // no celular a lista fica acima do gráfico tocado: leva até ela
    const leva = origem?.closest('[data-leva]')?.dataset.leva;
    const lista = origem && (leva ? document.querySelector(leva) : dentro.find((a) => a.matches('[data-troca]')));
    if (lista && lista.getBoundingClientRect().top < 0) {
      lista.scrollIntoView({ block: 'start', behavior: semMovimento.matches ? 'auto' : 'smooth' });
    }
  }

  document.addEventListener('change', (e) => {
    const form = e.target.form;
    if (!form || form.dataset.filtros === undefined) return;
    // "Escolher datas" só filtra com data pronta. Digitar por cima esvazia o campo no meio do caminho e
    // passa por anos como 0002: nada disso é escolha ainda
    mostrarOpcionais(form);
    limpar(form, e.target);
    const datas = datasDe(form);
    if (datas.length && datas.every((c) => !c.value)) {
      if (e.target.type !== 'date') datas[0].focus();
      if (datas[0].closest('[data-padrao]')) return;      // sem período padrão, a página diz que faltam as datas
    }
    if (datas.some(anoIncompleto)) return;
    aplicar(form);
  });
  const datasDe = (form) => [...form.querySelectorAll('input[type="date"]')].filter((c) => !c.disabled);
  const anoIncompleto = (c) => c.value !== '' && c.value < '1900';

  /** Saiu das datas: sem nenhuma, volta ao período padrão; ano pela metade é apagado. */
  function sairDasDatas(caixa) {
    const form = caixa.closest('form[data-filtros]');
    if (!form || !caixa.isConnected || caixa.hidden || caixa.contains(document.activeElement)) return;
    const datas = datasDe(form), incompletas = datas.filter(anoIncompleto);
    incompletas.forEach((c) => { c.value = ''; });
    if (datas.every((c) => !c.value)) form.elements[caixa.dataset.soSe.split('=')[0]].value = caixa.dataset.padrao;
    else if (!incompletas.length) return;
    aplicar(form);
  }
  // se saiu clicando, espera o clique terminar: esconder as datas antes tiraria o alvo do lugar
  let apertado = false;
  const aoSoltar = [];
  addEventListener('pointerdown', () => { apertado = true; }, true);
  ['pointerup', 'pointercancel'].forEach((t) => addEventListener(t, () => {
    apertado = false;
    setTimeout(() => aoSoltar.splice(0).forEach((f) => f()));
  }, true));
  document.addEventListener('focusout', (e) => {
    const caixa = e.target.closest('[data-padrao]');
    if (!caixa || caixa.contains(e.relatedTarget)) return;
    const sair = () => sairDasDatas(caixa);
    if (apertado) aoSoltar.push(sair); else setTimeout(sair);
  });
  let espera;
  document.addEventListener('input', (e) => { // busca por texto: espera parar de digitar
    if (e.target.type !== 'search' || e.target.form?.dataset.filtros === undefined) return;
    clearTimeout(espera);
    espera = setTimeout(() => aplicar(e.target.form), 350);
  });
  document.addEventListener('submit', (e) => {
    if (e.submitter?.closest('[data-baixar]')) { e.preventDefault(); baixar(e.target, e.submitter); return; }
    if (e.target.dataset.filtros === undefined) return;
    e.preventDefault();
    aplicar(e.target);
  });
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-escolhe]');
    if (!b) return;
    const [nome, valor] = b.dataset.escolhe.split('='), campo = formulariosDe(b).find((f) => f.elements[nome])?.elements[nome];
    if (!campo) return;
    // a lista do celular só traz as ordens mais usadas; a da coluna tocada entra na hora
    if (campo.options && ![...campo.options].some((o) => o.value === valor)) campo.add(new Option('Coluna escolhida', valor));
    campo.value = valor;
    aplicar(campo.form);
  });
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-filtro]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    const q = new URL(a.href).searchParams, form = formulariosDe(a).find((f) => [...q.keys()].every((n) => f.elements[n]));
    if (!form) return;
    e.preventDefault();
    // bloco ainda esperando o toque anterior: o link dele é velho, então anda a partir do mês já pedido
    const passo = +a.dataset.passo, esperando = passo && a.closest('[data-troca]')?.hasAttribute('aria-busy');
    q.forEach((v, n) => { form.elements[n].value = esperando ? somarMeses(form.elements[n].value, passo) : v; });
    aplicar(form, a.dataset.leva ? a : undefined);
  });

  // ------------------------------------------------------------ início e redesenho
  const redesenhar = () => graficos.forEach((g, el) => { if (el.isConnected) desenhar(el); else { g.desenho?.dispose(); graficos.delete(el); } });
  document.addEventListener('aparencia', redesenhar);
  let quadro;
  addEventListener('resize', () => {
    cancelAnimationFrame(quadro);
    quadro = requestAnimationFrame(() => graficos.forEach((g, el) => {
      if (g.desenho && el.isConnected && el.querySelector('.grafico-tela').clientWidth !== g.largura) desenhar(el);
    }));
  });

  function iniciar(onde) {
    onde.querySelectorAll('[data-grafico]').forEach((el) => { if (!graficos.has(el)) carregar(el); });
  }
  formularios().forEach(mostrarOpcionais);
  iniciar(document);
})();
