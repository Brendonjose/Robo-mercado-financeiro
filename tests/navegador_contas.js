// Confere A pagar e Gastos num navegador de verdade. Quem chama é tests/test_web_navegador.py.
// Uso: node navegador_contas.js ENDERECO EXTRATO.csv. Escreve uma linha por falha; 77 = navegador não disponível.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(String(e)); process.exit(77); }
  const falhas = [], erros = [], raiz = process.argv[2].replace(/\/$/, '');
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
  const abre = async (caminho) => { await p.goto(raiz + caminho); await parado(); };
  const etapa = async (nome, fazer) => { try { await fazer(); } catch (e) { falhas.push(nome + ': ' + e.message.split('\n')[0]); } };

  await etapa('pagar e desfazer', async () => {
    await abre('/apagar');
    const item = p.locator('li[data-item^="fixa"]');
    await item.locator('summary').click();
    await item.getByRole('button', { name: 'Salvar pagamento' }).click();
    await parado();
    confere('aviso do pagamento', (await texto('.aviso')).includes('Pagamento gravado: Internet'), await texto('.aviso'));
    confere('aviso sai do endereço', !p.url().includes('aviso='), p.url());
    await p.locator('#contas .dobra-pagas > summary').click();
    await p.locator('li[data-item^="fixa"]').getByRole('button', { name: /Desfazer/ }).click();
    await parado();
    confere('desfeito', (await texto('.aviso')).includes('desfeito') && await p.locator('.dobra-pagas').count() === 0, await texto('.aviso'));
  });

  await etapa('mês sem recarregar', async () => {
    await abre('/apagar');
    await p.evaluate(() => { window.mesmaPagina = true; });
    for (const passo of [1, 2]) await p.locator('#topo [data-passo="1"]').click({ noWaitAfter: true });
    await parado();
    confere('dois meses à frente', (await texto('#topo h1')).includes('fevereiro de 2027') && p.url().includes('mes=2027-02'), await texto('#topo h1'));
    confere('sem recarregar', await p.evaluate(() => window.mesmaPagina === true), null);
    confere('lista do mês', (await texto('#contas')).includes('fev'), await texto('#contas'));
    await p.selectOption('select[name=origem]', 'parcela');
    await parado();
    confere('filtro', await p.locator('#contas li[data-item^="fixa"]').count() === 0 && await p.locator('#contas li[data-item]').count() === 1, await texto('#contas'));
  });

  await etapa('lançar com campos que mudam', async () => {
    await abre('/');
    await p.locator('.suspenso summary', { hasText: 'Lançar' }).first().click();
    await p.getByRole('link', { name: 'Gasto', exact: true }).click();
    await parado();
    confere('destino escondido', !await p.locator('select[name=conta_destino_id]').isVisible(), null);
    await p.locator('input[name=tipo][value=transferencia]').check({ force: true });
    confere('destino aparece', await p.locator('select[name=conta_destino_id]').isEnabled()
      && !await p.locator('select[name=categoria]').first().isVisible(), null);
    await p.locator('input[name=tipo][value=despesa]').check({ force: true });
    await p.fill('input[name=valor]', '45,90');
    await p.fill('input[name=descricao]', 'Papelaria Nova');
    await p.getByRole('button', { name: 'Salvar lançamento' }).click();
    await parado();
    confere('gasto na lista', (await texto('#lancamentos')).includes('Papelaria Nova'), await texto('.aviso'));
  });

  await etapa('buscar', async () => {
    confere('gráficos', await p.locator('.grafico-tela svg').count() === 2, await p.locator('.grafico-tela svg').count());
    await p.fill('input[name=q]', 'papel');
    await p.press('input[name=q]', 'Enter');
    await parado();
    confere('busca filtra tudo', p.url().includes('q=papel') && (await texto('#lancamentos')).includes('1 lançamento')
      && (await texto('#resumo [data-valor=despesas]')).includes('45,90'), await texto('#resumo'));
  });

  await etapa('categoria escolhida', async () => {
    await abre('/gastos');
    const vistos = () => p.locator('#resumo .indicador:visible .indicador-rotulo').allInnerTexts();
    confere('as três somas', (await vistos()).length === 3, await vistos());
    await p.selectOption('select[name=categoria]', 'Mercado');
    await parado();
    confere('só despesas', (await vistos()).join() === 'Despesas', await vistos());
    await p.selectOption('select[name=categoria]', '');
    await parado();
    confere('as três de novo', (await vistos()).length === 3, await vistos());
  });

  await etapa('ver mais guarda o filtro', async () => {
    await p.fill('input[name=q]', 'café');
    await p.press('input[name=q]', 'Enter');
    await parado();
    await p.evaluate(() => { window.mesmaPagina = true; });
    confere('30 à vista', await p.locator('#lancamentos li.lancamento').count() === 30, await p.locator('#lancamentos li.lancamento').count());
    await p.getByRole('link', { name: 'Ver mais lançamentos' }).click();
    await parado();
    confere('os 40, com a busca', await p.locator('#lancamentos li.lancamento').count() === 40 && p.url().includes('n=60')
      && new URL(p.url()).searchParams.get('q') === 'café' && await p.evaluate(() => window.mesmaPagina === true), p.url());
  });

  await etapa('olho', async () => {
    const cor = (c) => c.evaluate((x) => getComputedStyle(x).webkitTextFillColor);
    await abre('/gastos/lancamentos/novo');
    await p.fill('input[name=valor]', '12,34');
    await p.fill('input[name=descricao]', 'Lanche');
    await p.evaluate(() => document.documentElement.classList.add('esconder'));
    const valor = p.locator('input[name=valor]'), escondido = 'rgba(0, 0, 0, 0)';
    confere('campo coberto', await cor(valor) === escondido, await cor(valor));
    await valor.focus();
    confere('campo à vista ao digitar', await cor(valor) !== escondido, await cor(valor));
    await p.locator('[data-esconder]').first().evaluate((b) => { document.documentElement.classList.remove('esconder'); b.click(); });
    await p.getByRole('button', { name: 'Salvar lançamento' }).click();
    await parado();
    confere('aviso sem o valor', (await texto('.aviso')).includes('Gasto de') && !(await texto('.aviso')).includes('12'), await texto('.aviso'));
    await p.evaluate(() => { localStorage.clear(); });
  });

  await etapa('importar extrato', async () => {
    await abre('/gastos/importar');
    await p.selectOption('select[name=conta_id]', { index: 1 });
    await p.setInputFiles('input[name=arquivo]', process.argv[3]);
    await p.getByRole('button', { name: 'Enviar e conferir' }).click();
    await parado();
    const par = p.locator('input[type=checkbox][name^=par_]'), ler = () => texto('[data-saldo]');
    confere('par certo marcado', await par.isChecked(), null);
    const conferencia = p.url(), marcado = await ler(), esperas = [];
    // três respostas: a primeira chega por último e tem de ser ignorada
    await p.route('**/gastos/importar/saldo', async (r) => { const n = esperas.push(1); if (n === 1) await new Promise((ok) => setTimeout(ok, 700)); await r.continue(); });
    const chegou = () => p.waitForResponse('**/gastos/importar/saldo');
    const primeira = chegou();
    await par.uncheck();
    confere('sem número enquanto espera', !(await ler()).includes('R$'), await ler());
    await par.check();
    await p.waitForFunction(() => document.querySelector('[data-saldo]').textContent.includes('R$'));
    confere('volta ao saldo de antes', await ler() === marcado, await ler());
    await primeira;
    await p.waitForTimeout(900);
    confere('resposta atrasada ignorada', await ler() === marcado, await ler());
    await par.uncheck();
    await p.waitForFunction((antes) => { const t = document.querySelector('[data-saldo]').textContent; return t.includes('R$') && t !== antes; }, marcado);
    await p.unroute('**/gastos/importar/saldo');
    await p.route('**/gastos/importar/saldo', (r) => r.abort());
    await par.check();
    await p.waitForFunction(() => document.querySelector('[data-saldo]').textContent.includes('Não deu'));
    confere('sem número quando falha', !(await ler()).includes('R$'), await ler());
    await p.unroute('**/gastos/importar/saldo');
    await p.getByRole('button', { name: 'Salvar extrato' }).click();
    await parado();
    confere('resultado', (await texto('main')).includes('1 lançamento novo') && (await texto('main')).includes('1 já estava no site'), await texto('main'));
    await p.goBack();
    await parado();
    confere('voltar não diz que nada foi gravado', !(await texto('main')).includes('Nada foi gravado') && (await texto('main')).includes('já foi salvo'), await texto('main'));
    confere('mudou de endereço', p.url() !== conferencia, p.url());
  });

  await etapa('cabe no celular', async () => {
    await p.setViewportSize({ width: 360, height: 780 });
    for (const c of ['/apagar', '/gastos']) {
      await abre(c);
      const cortados = await p.evaluate(() => [...document.querySelectorAll('.filtro-lista select')].filter((s) => {
        const e = getComputedStyle(s), tela = document.createElement('canvas').getContext('2d');
        tela.font = e.fontWeight + ' ' + e.fontSize + ' ' + e.fontFamily;
        return tela.measureText(s.selectedOptions[0].text).width > s.clientWidth - parseFloat(e.paddingLeft) - parseFloat(e.paddingRight);
      }).map((s) => s.selectedOptions[0].text));
      confere('filtro cortado em ' + c, cortados.length === 0, cortados);
    }
    await p.setViewportSize({ width: 390, height: 844 });
    for (const c of ['/apagar', '/gastos', '/gastos/contas', '/gastos/lancamentos/novo', '/apagar/dividas/nova', '/apagar/fixas/nova', '/gastos/importar', '/gastos/regras']) {
      await abre(c);
      const sobra = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      confere('rola de lado em ' + c, sobra <= 0, sobra);
    }
    await abre('/apagar');
    await p.locator('li[data-item^="fixa"] summary').click();
    const [painel, barra] = await p.evaluate(() => [document.querySelector('details[open] .painel').getBoundingClientRect(),
      [...document.querySelectorAll('nav')].find((n) => getComputedStyle(n).position === 'fixed').getBoundingClientRect()].map((r) => [r.top, r.bottom]));
    confere('formulário acima da barra', painel[0] >= 0 && painel[1] <= barra[0], [painel, barra]);
  });

  confere('erros de script', erros.length === 0, erros);
  await navegador.close();
  falhas.forEach((f) => console.log(f));
  process.exit(falhas.length ? 1 : 0);
})();
