// node navegador_longo_prazo.js ENDERECO TICKER : telas do longo prazo no celular e no computador, de dia e de noite.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(e.message); process.exit(77); }
  const base = process.argv[2], sugerida = process.argv[3], falhas = [], erros = [];
  const confere = (nome, certo, visto) => { if (!certo) falhas.push(`${nome}: ${JSON.stringify(visto)}`); };
  const paginas = ['', '/empresa/ALFA3', '/empresa/BETA11', '/empresa/DELT3', '/relatorio/2026-12', '/buscar?q=energia'];

  for (const width of [390, 1280]) {
    for (const tema of ['claro', 'escuro']) {
      const contexto = await navegador.newContext({ locale: 'pt-BR', viewport: { width, height: 844 } });
      await contexto.addInitScript((t) => localStorage.setItem('tema', t), tema);
      const p = await contexto.newPage();
      p.on('pageerror', (e) => erros.push(e.message));
      p.on('console', (m) => { if (m.type() === 'error') erros.push(m.text() + ' em ' + p.url()); });
      for (const caminho of paginas) {
        const onde = `${caminho || 'início'} ${width} ${tema}`;
        await p.goto(base + 'longo-prazo' + caminho);
        await p.waitForLoadState('networkidle');
        await p.waitForFunction(() => !document.querySelector('[aria-busy]'));
        await p.evaluate(() => document.querySelectorAll('main details').forEach((d) => { d.open = true; }));
        confere('rola de lado: ' + onde, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), '');
        const vazam = await p.evaluate(() => [...document.querySelectorAll('.bloco')].filter((b) => {
          const direita = b.getBoundingClientRect().right;
          return [...b.querySelectorAll('td, th, p, dd, button')].some((x) => !x.closest('.tabela-rolagem, .so-leitor, thead')
            && x.getClientRects().length && x.getBoundingClientRect().right > direita);
        }).map((b) => b.id));
        confere('sai do bloco: ' + onde, !vazam.length, vazam);
        const baixos = await p.evaluate(() => [...document.querySelectorAll('.papel-decidir > summary, .decidir button')]
          .map((x) => x.getBoundingClientRect().height).filter((h) => h < 44));
        confere('alvo de toque: ' + onde, !baixos.length, baixos);
        if (caminho.startsWith('/buscar')) confere('cor do selo: ' + onde, await p.evaluate(() => {
          const cor = (q) => getComputedStyle(document.querySelector(q)).color;
          return cor('main .selo') !== cor('.lista-nome small');
        }), '');
        if (caminho === '/empresa/ALFA3') confere('gráficos: ' + onde, await p.locator('.grafico-tela svg').count() === 4, '');
      }
      await contexto.close();
    }
  }

  const contexto = await navegador.newContext({ locale: 'pt-BR', viewport: { width: 390, height: 844 } });
  const p = await contexto.newPage();
  p.on('pageerror', (e) => erros.push(e.message));
  // busca: sugere enquanto digita e leva à empresa pelo teclado
  await p.goto(base + 'longo-prazo');
  await p.getByLabel('Procurar empresa ou fundo').pressSequentially('energ');
  await p.waitForSelector('.procura-lista a', { timeout: 5000 }).catch(() => falhas.push('busca sem sugestão'));
  await p.keyboard.press('ArrowDown');
  await p.keyboard.press('Enter');
  await p.waitForURL('**/empresa/ALFA3', { timeout: 5000 }).catch(() => falhas.push('sugestão não abriu a empresa'));
  // o preço é público: o olho esconde só o que é dele
  await p.getByRole('button', { name: 'Esconder valores' }).click();
  confere('preço à vista', (await p.locator('.topo-numero').innerText()).includes('25,00'), '');
  confere('posição escondida', !(await p.locator('#na-carteira .v').first().isVisible()), '');
  await p.getByRole('button', { name: 'Mostrar valores' }).click();
  // por mês
  await p.getByLabel('Por mês', { exact: true }).check();
  await p.waitForFunction(() => !document.querySelector('[aria-busy]'));
  await p.locator('#dividendos').getByText('Ver em tabela').click();
  await p.waitForSelector('#dividendos tbody tr', { timeout: 5000 }).catch(() => {});
  confere('12 meses', await p.locator('#dividendos tbody tr').count() === 12, await p.locator('#dividendos tbody tr').count());
  // decisão
  await p.goto(base + 'longo-prazo/empresa/' + sugerida);
  await p.getByRole('button', { name: 'Vou comprar' }).click();
  await p.waitForSelector('.decidir [aria-pressed=true]', { timeout: 5000 }).catch(() => falhas.push('decisão não ficou marcada'));
  // pedido: só FIIs esconde P/L e ROE; com erro, volta no campo
  await p.goto(base + 'longo-prazo');
  await p.getByText('Fazer o pedido deste mês').click();
  await p.getByLabel('FIIs', { exact: true }).check();
  confere('P/L some para FII', !(await p.getByLabel('P/L máximo').isVisible()), '');
  await p.getByLabel('Dividendo mínimo, em %').fill('abc');
  await p.getByRole('button', { name: 'Guardar pedido' }).click();
  await p.waitForSelector('.campo-erro', { timeout: 5000 }).catch(() => falhas.push('sem aviso do campo'));
  confere('digitado volta', await p.getByLabel('Dividendo mínimo, em %').inputValue() === 'abc', '');
  await p.getByLabel('Dividendo mínimo, em %').fill('9');
  await p.getByRole('button', { name: 'Guardar pedido' }).click();
  await p.waitForSelector('.aviso:not(.erro)', { timeout: 5000 }).catch(() => falhas.push('pedido não gravou'));

  await navegador.close();
  if (erros.length) falhas.push('erros: ' + JSON.stringify(erros));
  console.log(falhas.join('\n'));
  process.exit(falhas.length ? 1 : 0);
})();
