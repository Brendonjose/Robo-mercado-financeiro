// Confere Investimentos e Dividendos num navegador de verdade. Quem chama é tests/test_web_navegador.py.
// Uso: node navegador_investimentos.js ENDERECO. Escreve uma linha por falha; 77 = navegador não disponível.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(String(e)); process.exit(77); }
  const falhas = [], erros = [];
  const confere = (nome, certo, visto) => { if (!certo) falhas.push(nome + ': ' + JSON.stringify(visto)); };
  const p = await navegador.newPage({ viewport: { width: 1280, height: 900 } });
  p.setDefaultTimeout(4000);
  p.on('pageerror', (e) => erros.push(e.message));
  const texto = (alvo) => p.locator(alvo).innerText().then((t) => t.replace(/\s+/g, ' '));
  const parado = async () => {
    await p.waitForLoadState('networkidle');
    await p.waitForFunction(() => !document.querySelector('[aria-busy]'));
    await p.waitForTimeout(100);
  };
  const abrir = async (caminho) => { await p.goto(process.argv[2] + caminho); await parado(); };
  const etapa = async (nome, fazer) => { try { await fazer(); } catch (e) { falhas.push(nome + ': ' + e.message.split('\n')[0]); } };
  const ativos = () => p.locator('#carteira tbody .ativo-codigo').allTextContents();
  const semRolagem = async (nome) => {
    const [tela, pagina] = await p.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
    confere(nome + ' sem rolagem lateral', pagina <= tela, pagina);
  };
  const tocarLinha = async (grafico, rotulo) => {   // toca na altura do nome, no meio do desenho
    await p.locator(grafico).scrollIntoViewIfNeeded();
    const tela = await p.locator(grafico + ' svg').boundingBox();
    const nome = await p.locator(grafico + ' svg text', { hasText: rotulo }).first().boundingBox();
    await p.mouse.click(tela.x + tela.width / 2, nome.y + nome.height / 2);
  };

  await abrir('investimentos');
  await etapa('gráficos', async () => {
    confere('gráficos desenhados', await p.locator('.grafico-tela svg').count() === 2, await p.locator('.grafico-tela svg').count());
    confere('ativo escondido', !await p.locator('#ativo').isVisible(), '');
    confere('tabela por valor', (await ativos())[0] !== undefined && (await p.locator('#carteira [aria-sort]').count()) === 1, await ativos());
    await semRolagem('Investimentos');
  });

  await etapa('ordenar', async () => {
    const botao = p.locator('#carteira').getByRole('button', { name: 'Resultado em' });
    await botao.click();
    await parado();
    confere('maior ganho primeiro', (await ativos())[0] === 'AAAA3' && p.url().includes('ordem=pct-desc'), [await ativos(), p.url()]);
    confere('foco fica no botão', await botao.evaluate((b) => b === document.activeElement), '');
    await p.keyboard.press('Enter');
    await parado();
    confere('de novo inverte', (await ativos())[0] === 'JJJJ11'
      && await p.locator('#carteira th[aria-sort]').getAttribute('aria-sort') === 'ascending', await ativos());
    await p.locator('#carteira').getByRole('button', { name: 'Quantidade' }).click();
    await parado();
    confere('coluna fora da lista do celular', p.url().includes('ordem=quantidade-desc') && (await ativos())[0] === 'JJJJ11', p.url());
  });

  await etapa('escolher um ativo na tabela', async () => {
    const antes = await texto('#evolucao [data-valor=valor]');
    await p.locator('#carteira a', { hasText: 'BBBB3' }).click();
    await parado();
    await p.waitForTimeout(600);                    // a tela sobe devagar
    confere('ativo aberto', await p.locator('#ativo').isVisible() && (await texto('#ativo')).includes('BBBB3'), p.url());
    confere('evolução é dele', await texto('#evolucao [data-valor=valor]') !== antes, antes);
    confere('guarda a ordem e o ativo', p.url().includes('ativo=BBBB3') && p.url().includes('ordem=quantidade-desc'), p.url());
    const topo = await p.locator('#evolucao').evaluate((e) => e.getBoundingClientRect().top);
    confere('sobe até a evolução', topo > 0 && topo < 200, topo);
  });

  await etapa('tipo desfaz o ativo', async () => {
    await p.selectOption('#filtro-carteira select[name=tipo]', 'FII');
    await parado();
    confere('só fundos', JSON.stringify((await ativos()).sort()) === '["IIII11","JJJJ11"]', await ativos());
    confere('ativo limpo', !p.url().includes('ativo=') && !await p.locator('#ativo').isVisible(), p.url());
  });

  await etapa('tocar na barra do ativo', async () => {
    await tocarLinha('#grafico-variacao', 'IIII11');
    await parado();
    confere('barra escolhe o ativo', p.url().includes('ativo=IIII11') && (await texto('#ativo')).includes('IIII11'), p.url());
    await p.locator('#ativo').getByRole('link', { name: 'Ver todos os ativos' }).click();
    await parado();
    confere('volta para todos', !p.url().includes('ativo=') && (await ativos()).length === 10, p.url());
  });

  await etapa('variação em reais', async () => {
    await p.locator('input[name=medida][value=valor]').check();
    await parado();
    const rotulos = (await p.locator('#grafico-variacao svg text').allTextContents()).map((t) => t.replace(/\u00a0/g, ' '));
    confere('variação em reais', rotulos.some((t) => /^\+R\$ \d/.test(t)) && rotulos.some((t) => /^−R\$ \d/.test(t)), rotulos);
    await p.locator('[data-esconder]').click();
    await p.waitForTimeout(300);
    confere('olho esconde', !(await p.locator('#grafico-variacao svg text').allTextContents()).some((t) => /R\$/.test(t)), '');
    await p.locator('[data-esconder]').click();
  });

  await etapa('endereço guardado', async () => {
    await abrir('investimentos?ativo=CCCC3&medida=valor&ordem=ativo-desc&p=30d');
    confere('abre como foi deixado', (await texto('#ativo')).includes('CCCC3') && (await ativos())[0] === 'JJJJ11'
      && await p.locator('input[name=medida][value=valor]').isChecked(), await ativos());
  });

  await abrir('dividendos');
  await etapa('tocar num mês', async () => {
    const tela = await p.locator('#grafico-meses svg').boundingBox();
    await p.mouse.click(tela.x + tela.width * 2.5 / 12, tela.y + tela.height / 2);      // março
    await parado();
    confere('mês tocado', p.url().includes('mes=2026-03') && (await texto('#mes h2')).includes('Março'), [p.url(), await texto('#mes h2')]);
    confere('o gráfico continua com o ano', await p.locator('#grafico-meses svg text', { hasText: 'dez' }).count() === 1, '');
  });

  await etapa('dois toques na seta', async () => {
    await p.route('**/dividendos?*', async (r) => { await new Promise((ok) => setTimeout(ok, 250)); await r.continue(); });
    const seta = '#mes a[aria-label^="Mês seguinte"]';
    await p.locator(seta).click();
    await p.locator(seta).click();
    await parado();
    await p.unroute('**/dividendos?*');
    confere('dois toques na seta', p.url().includes('mes=2026-05') && (await texto('#mes h2')).includes('Maio'), [p.url(), await texto('#mes h2')]);
  });

  await etapa('ano e ativo', async () => {
    await p.locator('input[name=ano][value="2027"]').check();
    await parado();
    confere('ano desfaz o mês', p.url().includes('ano=2027') && !p.url().includes('mes='), p.url());
    confere('ano que vem é só previsão', (await texto('#meses [data-valor=recebido]')).includes('0,00') && (await texto('#mes')).includes('Previsto'), await texto('#mes'));
    const total = await texto('#meses [data-valor=total]');
    confere('rodapé igual ao gráfico', (await texto('#por-ativo tfoot')).includes(total), [total, await texto('#por-ativo tfoot')]);
    await p.selectOption('select[name=ativo]', 'AAAA3');
    await parado();
    confere('um ativo só', await p.locator('#por-ativo tbody tr').count() === 1 && p.url().includes('ativo=AAAA3'), p.url());
  });

  await p.setViewportSize({ width: 390, height: 844 });
  for (const caminho of ['investimentos', 'investimentos?ativo=AAAA3', 'investimentos/lancamentos?p=tudo', 'investimentos/importar', 'dividendos', 'dividendos?ano=tudo']) {
    await etapa('celular ' + caminho, async () => { await abrir(caminho); await semRolagem('celular ' + caminho); });
  }
  await etapa('lista no celular', async () => {
    await abrir('investimentos');
    const linhas = p.locator('#carteira tbody tr:visible');
    confere('oito à vista', await linhas.count() === 8, await linhas.count());
    await p.locator('#carteira .mostrar-todos summary').click();
    confere('todos depois do toque', await linhas.count() === 10, await linhas.count());
    await p.selectOption('#carteira select[name=ordem]', 'pct-asc');
    await parado();
    confere('ordem pela lista', (await ativos())[0] === 'JJJJ11', await ativos());
  });

  confere('erros de JavaScript', !erros.length, erros);
  falhas.forEach((f) => console.log(f));
  await navegador.close();
  process.exit(falhas.length ? 1 : 0);
})();
