// Confere a tela Início num navegador de verdade. Quem chama é tests/test_web_navegador.py.
// Uso: node navegador_inicio.js ENDERECO. Escreve uma linha por falha; 77 = navegador não disponível.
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
  const parado = async () => {                 // rede quieta e nenhum bloco esperando resposta
    await p.waitForLoadState('networkidle');
    await p.waitForFunction(() => !document.querySelector('[aria-busy]'));
    await p.waitForTimeout(100);
  };
  const etapa = async (nome, fazer) => { try { await fazer(); } catch (e) { falhas.push(nome + ': ' + e.message.split('\n')[0]); } };

  await p.goto(process.argv[2]);
  await parado();

  await etapa('gráficos', async () => {
    confere('gráficos desenhados', await p.locator('.grafico-tela svg').count() === 3, await p.locator('.grafico-tela svg').count());
  });

  await etapa('mês escolhido com centavos', async () => {
    const falta = (await texto('#a-pagar .sub')).match(/R\$ [\d.]+,\d\d/)[0];
    const rotulos = (await p.locator('#grafico-proximos svg text').allTextContents()).map((t) => t.replace(/\u00a0/g, ' '));
    confere('mês escolhido com centavos', rotulos.includes(falta), [falta, rotulos]);
  });

  await etapa('eixo por ano', async () => {
    await p.selectOption('select[name=passo]', 'ano');
    await p.locator('input[name=p][value=tudo]').check();
    await parado();
    const rotulos = await p.locator('#grafico-evolucao svg text').allTextContents();
    confere('eixo por ano', ['2024', '2025', '2026'].every((a) => rotulos.filter((r) => r === a).length === 1)
      && !rotulos.some((r) => r.includes('dez')), rotulos);
    const sobra = await p.evaluate(() => {
      const direita = (e) => e.getBoundingClientRect().right;
      return direita(document.querySelector('#grafico-evolucao svg')) - Math.max(...[...document.querySelectorAll('#grafico-evolucao svg text')].map(direita));
    });
    confere('último ano inteiro', sobra >= 0, sobra);
  });

  await etapa('dado que não chega', async () => {
    await p.selectOption('select[name=passo]', 'dia');
    await parado();
    await p.route('**/dados/evolucao*', (r) => r.abort());
    await p.locator('#evolucao details.dobra summary').click();
    await p.locator('input[name=p][value="30d"]').check();
    await parado();
    const bloco = await texto('#evolucao');
    confere('falha avisa', bloco.includes('Tentar de novo'), bloco);
    confere('falha não deixa número velho', !/\d,\d/.test(bloco) && await texto('#evolucao [data-valor=valor]') === '—'
      && await texto('#evolucao [data-pct]') === '—', bloco);
    confere('falha não deixa gráfico velho', await p.locator('#grafico-evolucao').locator('svg, .legenda, table, .grafico-nota').count() === 0,
      await p.locator('#grafico-evolucao').innerHTML().then((h) => h.slice(0, 200)));
    await p.unroute('**/dados/evolucao*');
    await p.getByRole('button', { name: 'Tentar de novo' }).click();
    await parado();
    confere('tentar de novo', /R\$ [\d.]+,\d\d/.test(await texto('#evolucao [data-valor=valor]'))
      && await p.locator('#grafico-evolucao svg').count() === 1, await texto('#evolucao'));
  });

  await etapa('datas pelo teclado', async () => {
    const de = p.locator('input[name=de]'), pedidos = [];
    const anota = (r) => r.url().includes('/dados/evolucao') && pedidos.push(new URL(r.url()).search);
    await p.locator('input[name=p][value=datas]').check();
    await de.fill('2026-05-05');
    await parado();
    p.on('request', anota);
    // digitar por cima: o navegador esvazia o campo e passa pelos anos 0002, 0020 e 0202
    await de.focus();
    await p.keyboard.press('Backspace');
    confere('campo vazio no meio da digitação', await de.inputValue() === '' && await de.isVisible()
      && await p.locator('input[name=p][value=datas]').isChecked(), p.url());
    await p.keyboard.type('06062026', { delay: 40 });
    await parado();
    p.off('request', anota);
    confere('data digitada por cima', await de.inputValue() === '2026-06-06' && p.url().includes('p=datas&de=2026-06-06'), p.url());
    confere('não pede com ano pela metade nem o período padrão', pedidos.length && pedidos.every((q) => q.includes('de=2026-')), pedidos);
  });

  await etapa('datas apagadas', async () => {
    const de = p.locator('input[name=de]'), umAno = p.locator('input[name=p][value="1a"]');
    await de.fill('');
    await parado();
    confere('datas apagadas, ainda no campo', !await umAno.isChecked() && await de.isVisible(), p.url());
    await p.locator('#evolucao details.dobra summary').click();   // sai do campo clicando abaixo dele
    await parado();
    confere('datas apagadas', await umAno.isChecked() && p.url().includes('p=1a') && !await de.isVisible(), p.url());
    confere('o clique que saiu do campo vale', await p.locator('#evolucao details.dobra').getAttribute('open') !== null, '');
    await p.locator('input[name=p][value=datas]').check();
    await de.fill('0202-06-06');
    await p.locator('input[name=p][value="30d"]').check();
    await parado();
    confere('sair das datas para outro período', p.url().includes('p=30d') && !p.url().includes('de='), p.url());
  });

  const seguinte = '#a-pagar a[aria-label^="Mês seguinte"]';
  await etapa('dois toques na seta', async () => {
    await p.route('**/?*', async (r) => { await new Promise((ok) => setTimeout(ok, 250)); await r.continue(); });
    await p.locator(seguinte).click();
    await p.locator(seguinte).click();
    await parado();
    await p.unroute('**/?*');
    confere('dois toques na seta', p.url().includes('mes=2027-02') && (await texto('#a-pagar h2')).includes('fevereiro'),
      [p.url(), await texto('#a-pagar h2')]);
  });

  await etapa('mês que não chega', async () => {
    await p.route('**/?*', (r) => r.abort());
    await p.locator(seguinte).click();
    await p.waitForTimeout(500);
    confere('mês que não chega', (await texto('#a-pagar')).includes('Tentar de novo'), p.url());
    await p.unroute('**/?*');
    await p.locator('#a-pagar').getByRole('button', { name: 'Tentar de novo' }).click();
    await parado();
    confere('mês tentado de novo', (await texto('#a-pagar h2')).includes('março') && !(await texto('#a-pagar')).includes('Tentar de novo'),
      await texto('#a-pagar h2'));
  });

  await etapa('barras longas', async () => {     // o ano, na segunda linha, tem de caber no desenho
    await p.setViewportSize({ width: 390, height: 844 });
    await p.evaluate(() => { document.querySelector('#grafico-dividendos').dataset.url = '/dados/dividendos?ano=tudo'; });
    await p.evaluate(() => {
      const f = document.createElement('form');
      f.dataset.filtros = '#dividendos';
      document.body.append(f);
      f.requestSubmit();
    });
    await parado();
    const sobra = await p.evaluate(() => {
      const svg = document.querySelector('#grafico-dividendos svg').getBoundingClientRect();
      const anos = [...document.querySelectorAll('#grafico-dividendos svg text')].filter((t) => /^20\d\d$/.test(t.textContent));
      return anos.length ? svg.bottom - Math.max(...anos.map((t) => t.getBoundingClientRect().bottom)) : null;
    });
    confere('barras longas', sobra !== null && sobra >= 0, sobra);
  });

  confere('erros de JavaScript', !erros.length, erros);
  falhas.forEach((f) => console.log(f));
  await navegador.close();
  process.exit(falhas.length ? 1 : 0);
})();
