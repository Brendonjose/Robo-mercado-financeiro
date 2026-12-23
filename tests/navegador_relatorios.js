// Confere Relatórios num navegador de verdade. Quem chama é tests/test_web_navegador.py.
// Uso: node navegador_relatorios.js ENDERECO. Escreve uma linha por falha; 77 = navegador não disponível.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(String(e)); process.exit(77); }
  const falhas = [], erros = [], raiz = process.argv[2].replace(/\/$/, '');
  const confere = (nome, certo, visto) => { if (!certo) falhas.push(nome + ': ' + JSON.stringify(visto)); };
  const p = await navegador.newPage({ viewport: { width: 390, height: 800 }, acceptDownloads: true });
  p.setDefaultTimeout(4000);
  p.on('pageerror', (e) => erros.push(e.message));
  const texto = (alvo) => p.locator(alvo).innerText().then((t) => t.replace(/\s+/g, ' '));
  const parado = async () => {
    await p.waitForLoadState('networkidle');
    await p.waitForFunction(() => !document.querySelector('[aria-busy]'));
  };
  const baixar = async (botao) => {
    const [arquivo] = await Promise.all([p.waitForEvent('download'), p.getByRole('button', { name: botao }).click()]);
    return arquivo.suggestedFilename();
  };
  const etapa = async (nome, fazer) => { try { await fazer(); } catch (e) { falhas.push(nome + ': ' + e.message.split('\n')[0]); } };

  await etapa('escolher e baixar', async () => {
    await p.goto(raiz + '/relatorios');
    await parado();
    await p.evaluate(() => { window.mesmaPagina = true; });
    confere('mês atual', (await texto('#previa')).includes('Dezembro de 2026'), await texto('#previa'));
    await p.getByRole('link', { name: 'Mês passado' }).click();
    await parado();
    confere('mês passado', (await texto('#previa')).includes('Novembro de 2026') && (await texto('#previa')).includes('11,11'), await texto('#previa'));
    confere('mês marcado', await p.locator('input[name=mes][value="11"]').isChecked(), null);
    confere('nome do PDF', await baixar('Baixar em PDF') === 'relatorio_2026-11.pdf', null);
    await p.locator('input[name=tipo][value=ano]').check({ force: true });
    confere('sem mês no ano', !await p.locator('.doze').isVisible() && await p.locator('select[name=ano]').isVisible(), null);
    confere('baixa o que está marcado, mesmo antes da prévia', await baixar('Baixar em Excel') === 'relatorio_2026.xlsx', null);
    await parado();
    confere('continua na página', await p.evaluate(() => window.mesmaPagina === true), p.url());
  });

  await etapa('datas invertidas', async () => {
    await p.locator('input[name=tipo][value=datas]').check({ force: true });
    await p.waitForFunction(() => document.querySelector('#previa').textContent.includes('Escolha as duas datas'));
    confere('datas em branco', await texto('#erro-datas') === '' && (await texto('#previa')).includes('Escolha as duas datas')
      && await p.getByRole('button', { name: 'Baixar em PDF' }).isDisabled(), await texto('#previa'));
    await p.fill('input[name=de]', '2026-12-10');
    await p.fill('input[name=ate]', '2026-12-01');
    await parado();
    confere('aviso', (await texto('#erro-datas')).includes('vem antes da inicial'), await texto('#erro-datas'));
    confere('guarda as datas', await p.inputValue('input[name=de]') === '2026-12-10' && await p.inputValue('input[name=ate]') === '2026-12-01', null);
    confere('não baixa', await p.getByRole('button', { name: 'Baixar em PDF' }).isDisabled(), null);
    await p.fill('input[name=ate]', '2026-12-15');
    await parado();
    confere('aviso some', await texto('#erro-datas') === '' && (await texto('#previa')).includes('De 10/12/2026 a 15/12/2026'), await texto('#previa'));
  });

  await etapa('olho', async () => {
    await p.goto(raiz + '/relatorios');
    await p.locator('[data-esconder]').click();
    const t = await texto('#previa');
    confere('prévia escondida', !/\d,\d\d/.test(t) && t.includes('Nos arquivos eles aparecem'), t);
    confere('ainda baixa', await baixar('Baixar em PDF') === 'relatorio_2026-12.pdf', null);
  });

  await etapa('preparando', async () => {
    await p.goto(raiz + '/relatorios');
    let soltar, pedidos = 0;
    const espera = new Promise((r) => { soltar = r; });
    await p.route('**/relatorios/baixar?**', async (rota) => { pedidos += 1; await espera; await rota.continue(); });
    const chegou = p.waitForEvent('download');
    await p.getByRole('button', { name: 'Baixar em PDF' }).click();
    const preparando = p.getByRole('button', { name: 'Preparando…' });
    await preparando.waitFor();
    confere('os dois param', await preparando.isDisabled() && await p.getByRole('button', { name: 'Baixar em Excel' }).isDisabled(), null);
    await p.locator('input[name=mes][value="10"]').check({ force: true });          // a prévia troca no meio
    await p.waitForFunction(() => document.querySelector('#previa').textContent.includes('Outubro'));
    confere('continua parado depois da troca', await preparando.isDisabled(), await texto('#previa'));
    soltar();
    confere('arquivo do que foi pedido', (await chegou).suggestedFilename() === 'relatorio_2026-12.pdf', null);
    await p.getByRole('button', { name: 'Baixar em PDF' }).waitFor();
    confere('volta', await p.getByRole('button', { name: 'Baixar em PDF' }).isEnabled() && pedidos === 1, pedidos);
    await p.unroute('**/relatorios/baixar?**');
    await p.route('**/relatorios/baixar?**', (rota) => rota.abort());
    await p.getByRole('button', { name: 'Baixar em Excel' }).click();
    await p.getByText('Não deu para preparar o arquivo').waitFor();
    confere('volta depois da falha', await p.getByRole('button', { name: 'Baixar em Excel' }).isEnabled(), null);
    await p.unroute('**/relatorios/baixar?**');
    confere('baixa depois da falha', await baixar('Baixar em Excel') === 'relatorio_2026-10.xlsx', null);
    confere('aviso some', !(await texto('#previa')).includes('Não deu'), await texto('#previa'));
  });

  if (erros.length) falhas.push('erros de JavaScript: ' + erros.join(' | '));
  await navegador.close();
  falhas.forEach((f) => console.log(f));
  process.exit(falhas.length ? 1 : 0);
})();
