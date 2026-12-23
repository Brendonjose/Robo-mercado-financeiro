// node navegador_robo.js ENDERECO OUTRA_PAGINA... : página do robô (parar e retomar, gráfico, olho) e cabeçalho em telas estreitas.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(e.message); process.exit(77); }
  const base = process.argv[2], falhas = [], erros = [];
  const confere = (nome, certo, visto) => { if (!certo) falhas.push(`${nome}: ${JSON.stringify(visto)}`); };
  const contexto = await navegador.newContext({ locale: 'pt-BR', viewport: { width: 390, height: 844 } });
  const p = await contexto.newPage();
  p.on('pageerror', (e) => erros.push(e.message));
  const parado = () => p.waitForLoadState('networkidle');

  await p.goto(base + 'robo'); await parado();
  confere('gráfico', await p.locator('#grafico-robo svg').count() === 1, '');
  // a caixa é obrigatória: sem ela o navegador nem envia
  await p.getByRole('button', { name: 'Parar compras novas' }).click();
  confere('sem confirmar não para', (await p.locator('.topo-numero').innerText()) === 'Ligado', '');
  for (const [caixa, botao, depois] of [['Quero parar as compras novas', 'Parar compras novas', 'Parado'],
                                        ['Quero que o robô volte a comprar', 'Retomar compras', 'Ligado']]) {
    await p.getByLabel(caixa).check();
    await p.getByRole('button', { name: botao }).click();
    await p.waitForSelector(`.topo-numero:text-is("${depois}")`, { timeout: 5000 }).catch(() => falhas.push('não ficou ' + depois));
    confere('aviso de ' + depois, await p.locator('.aviso[role=status]').count() === 1, '');
  }
  await p.getByRole('button', { name: 'Esconder valores' }).click();
  confere('olho', await p.evaluate(() => [...document.querySelectorAll('.valor .v')].every((v) => getComputedStyle(v).filter !== 'none' || getComputedStyle(v).display === 'none' || getComputedStyle(v).visibility === 'hidden' || !v.offsetWidth)), '');

  for (const largura of [320, 344, 360]) {
    await p.setViewportSize({ width: largura, height: 740 });
    for (const url of ['robo', ...process.argv.slice(3)]) {
      await p.goto(base + url); await parado();
      const v = await p.evaluate(() => {
        const marca = document.querySelector('.marca');
        const botoes = [...document.querySelectorAll('.ferramentas > *')].map((e) => e.getBoundingClientRect());
        return { rola: document.documentElement.scrollWidth, fim: Math.max(...botoes.map((b) => b.right)),
                 encosta: marca.getBoundingClientRect().right > botoes[0].left, corta: marca.scrollWidth > marca.clientWidth + 1 };
      });
      confere(`cabeçalho em ${largura}, /${url}`, v.rola <= largura && v.fim <= largura && !v.encosta && !v.corta, v);
    }
  }
  // no celular mais estreito nenhum texto dos cartões encosta no vizinho nem passa da borda
  await p.setViewportSize({ width: 320, height: 740 });
  for (const url of ['robo', 'investimentos/lancamentos']) {
  await p.goto(base + url); await parado();
  const apertos = await p.evaluate(() => {
    const ruins = [];
    document.querySelectorAll('.cartoes tbody tr').forEach((tr) => {
      const borda = tr.getBoundingClientRect(), textos = [...tr.children].filter((c) => c.offsetWidth).map((c) => {
        const r = document.createRange(); r.selectNodeContents(c);
        return { t: c.innerText.trim(), b: r.getBoundingClientRect() };
      });
      textos.forEach((a, i) => {
        if (a.b.right > borda.right + 1) ruins.push(['passa da borda', a.t]);
        textos.slice(i + 1).forEach((c) => {
          const [e, d] = a.b.left < c.b.left ? [a.b, c.b] : [c.b, a.b];
          if (e.bottom > d.top + 2 && d.bottom > e.top + 2 && d.left - e.right < 6) ruins.push(['encosta', a.t, c.t]);
        });
      });
    });
    return ruins;
  });
  confere('cartões em 320, /' + url, !apertos.length, apertos);
  }

  // arquivo acima do limite: avisa antes de enviar, com o texto do servidor
  for (const [url, forma] of [['gastos/importar', '/gastos/importar'], ['apagar/dividas/planilha', '/apagar/dividas/planilha'],
                              ['investimentos/importar', '/investimentos/importar/planilha'], ['investimentos/importar', '/investimentos/importar/b3']]) {
    await p.goto(base + url); await parado();
    const form = p.locator(`form[action="${forma}"]`), campo = form.locator('input[type=file]');
    const limite = +await campo.getAttribute('data-limite'), aviso = await campo.getAttribute('data-limite-aviso');
    if (await form.locator('select').count()) await form.locator('select').selectOption({ index: 1 });
    let enviou = false; const olhar = (r) => { if (r.method() === 'POST') enviou = true; };
    p.on('request', olhar);
    await campo.setInputFiles({ name: 'grande.xlsx', mimeType: 'text/csv', buffer: Buffer.alloc(limite + 1) });
    await form.locator('.botao').click(); await p.waitForTimeout(150);
    confere('arquivo grande, ' + forma, !enviou && !!limite && (await form.locator('.campo-erro').innerText().catch(() => '')) === aviso, { enviou, aviso });
    await campo.setInputFiles({ name: 'pequeno.xlsx', mimeType: 'text/csv', buffer: Buffer.from('x') });
    confere('arquivo menor tira o aviso, ' + forma, await form.locator('.campo-erro').count() === 0, '');
    await form.locator('.botao').click(); await parado();
    confere('arquivo menor vai, ' + forma, enviou, '');
    p.off('request', olhar);
  }
  await p.setViewportSize({ width: 390, height: 844 });
  // no celular os formulários têm uma coluna só: o botão não estica ao lado dos campos
  await p.setViewportSize({ width: 390, height: 844 });
  for (const url of ['gastos/contas/nova?tipo=cartao', 'gastos/lancamentos/novo', 'apagar/dividas/nova', 'apagar/fixas/nova', 'gastos/importar']) {
    await p.goto(base + url); await parado();
    const v = await p.evaluate(() => ({ altura: Math.max(...[...document.querySelectorAll('main form .acoes .botao')].map((e) => e.offsetHeight)),
      colunas: getComputedStyle(document.querySelector('main form')).gridTemplateColumns }));
    confere('formulário no celular, /' + url, v.altura > 0 && v.altura < 60 && !v.colunas.includes(' '), v);
  }
  confere('erros de JavaScript', !erros.length, erros);
  falhas.forEach((f) => console.log(f));
  await navegador.close();
  process.exit(falhas.length ? 1 : 0);
})();
