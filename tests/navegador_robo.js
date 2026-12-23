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
