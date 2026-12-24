// Confere o preço automático num navegador de verdade. Quem chama é tests/test_web_navegador.py.
// Uso: node navegador_precos.js ENDERECO. Escreve uma linha por falha; 77 = navegador não disponível.
const { chromium } = require('playwright');

(async () => {
  let navegador;
  try { navegador = await chromium.launch(); } catch (e) { console.log(String(e)); process.exit(77); }
  const falhas = [], erros = [];
  const confere = (nome, certo, visto) => { if (!certo) falhas.push(nome + ': ' + JSON.stringify(visto)); };
  const p = await navegador.newPage({ viewport: { width: 1280, height: 900 } });
  p.setDefaultTimeout(4000);
  p.on('pageerror', (e) => erros.push(e.message));
  const texto = (alvo) => p.locator(alvo).first().innerText().then((t) => t.replace(/\s+/g, ' '));
  const etapa = async (nome, fazer) => { try { await fazer(); } catch (e) { falhas.push(nome + ': ' + e.message.split('\n')[0]); } };
  const esperar = (alvo, trecho) => p.waitForFunction(([a, t]) => document.querySelector(a)?.innerText.replace(/\s+/g, ' ').includes(t), [alvo, trecho]);

  // relógio da página parado: um minuto passa quando o teste manda. Cada resposta traz um preço R$ 1 maior
  await p.clock.install();
  let pedidos = 0, falhar = false, mexer = () => {};
  await p.route('**/dados/precos', async (r) => {
    pedidos += 1;
    if (falhar) { await r.abort(); return; }
    const resposta = await r.fetch(), d = await resposta.json(), a = d.posicoes.find((x) => x.ticker === 'ALFA3');
    a.preco = 3000 + 100 * pedidos;
    a.valor = 100 * a.preco;
    d.patrimonio.valor = a.valor;
    d.patrimonio.resultado = a.resultado = a.valor - 200000;
    a.resultado_pct = d.patrimonio.resultado_pct = (a.resultado / 200000) * 100;
    mexer(d, a);
    await r.fulfill({ response: resposta, json: d });
  });
  // com a máquina ocupada a resposta pode demorar: espera ela chegar e a página usar
  const emCurso = new Set();
  p.on('request', (r) => { if (r.url().endsWith('/dados/precos')) emCurso.add(r); });
  for (const fim of ['requestfinished', 'requestfailed']) p.on(fim, (r) => emCurso.delete(r));
  const passar = async (segundos) => {
    await p.clock.runFor(segundos * 1000);
    await p.waitForTimeout(150);
    for (let i = 0; emCurso.size && i < 100; i += 1) await p.waitForTimeout(50);
    await p.waitForTimeout(50);
  };
  const esconder = (sim) => p.evaluate((h) => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => h });
    document.dispatchEvent(new Event('visibilitychange'));
  }, sim);

  await etapa('muda sem recarregar', async () => {
    await p.goto(process.argv[2] + 'investimentos?ativo=ALFA3');
    await p.clock.runFor(100);
    await esperar('.topo-numero', '3.100,00');
    await p.evaluate(() => { window.mesmaPagina = true; });
    await p.locator('#lancar [name=ticker]').fill('BETA4');
    await p.locator('#lancar [name=preco]').fill('12,3');
    await passar(61);
    await esperar('.topo-numero', '3.200,00');
    confere('dois pedidos', pedidos === 2, pedidos);
    confere('não recarregou', await p.evaluate(() => window.mesmaPagina === true), '');
    confere('digitado continua', await p.locator('#lancar [name=ticker]').inputValue() === 'BETA4'
      && await p.locator('#lancar [name=preco]').inputValue() === '12,3', '');
    confere('foco continua', await p.evaluate(() => document.activeElement.name) === 'preco', '');
    const linha = await texto('#carteira tbody tr');
    confere('linha da tabela', ['R$ 32,00', 'R$ 3.200,00', '+R$ 1.200,00', '+60,0%'].every((t) => linha.includes(t)), linha);
    const ficha = await texto('#ativo .ficha-ativo');
    confere('ficha do ativo', ['R$ 32,00', 'R$ 3.200,00', '+R$ 1.200,00', '+60,0%'].every((t) => ficha.includes(t)), ficha);
    confere('total da tabela', (await texto('#carteira .sub')).includes('3.200,00'), await texto('#carteira .sub'));
    confere('diz o atraso', (await texto('.topo')).includes('atraso de 15 minutos'), await texto('.topo'));
  });

  await etapa('um ativo atrasado', async () => {
    // BETA11 falhou na busca: o preço dele é das 10:30 e o de ALFA3, das 12:00
    confere('topo avisa', (await texto('.topo')).includes('às 12:00, com atraso de 15 minutos. 1 ativo com preço atrasado'), await texto('.topo'));
    confere('bloco diz qual', (await texto('#precos')).includes('BETA11 (10:30)'), await texto('#precos'));
  });

  await etapa('de ganho para perda', async () => {
    mexer = (d, a) => { a.preco = 1500; a.valor = d.patrimonio.valor = 150000; a.resultado = d.patrimonio.resultado = -50000; a.resultado_pct = d.patrimonio.resultado_pct = -25; };
    await passar(61);
    await esperar('.topo-nota', 'Perda de −R$ 500,00 (−25,0%) sobre');
    confere('porcentagem pintada', /\bperda\b/.test(await p.locator('#carteira .cartao-pct').first().getAttribute('class'))
      && !/\bganho\b/.test(await p.locator('#carteira .cartao-pct').first().getAttribute('class')), '');
    mexer = () => {};
  });

  await etapa('aba escondida', async () => {
    const antes = pedidos;
    await esconder(true);
    await passar(300);
    confere('parou com a aba escondida', pedidos === antes, [antes, pedidos]);
    await esconder(false);
    await passar(1);
    confere('voltou e pediu na hora', pedidos === antes + 1, [antes, pedidos]);
  });

  await etapa('falhas espaçam os pedidos', async () => {
    const antes = pedidos, visto = await texto('.topo-numero');
    falhar = true;
    await passar(61);                           // falhou: a próxima só em 2 minutos, depois 4
    confere('primeira falha', pedidos === antes + 1, pedidos - antes);
    await passar(100);
    confere('esperou mais', pedidos === antes + 1, pedidos - antes);
    await passar(25);
    confere('segunda tentativa', pedidos === antes + 2, pedidos - antes);
    confere('número continua', await texto('.topo-numero') === visto, await texto('.topo-numero'));
    falhar = false;
    await passar(245);
    await passar(61);
    confere('voltou ao minuto', pedidos === antes + 4, pedidos - antes);
  });

  await etapa('bolsa fechada', async () => {
    mexer = (d) => { d.aberta = false; };
    await passar(61);
    const antes = pedidos;
    await passar(200);
    confere('fechada não pede a cada minuto', pedidos === antes, pedidos - antes);
    mexer = (d) => { d.aberta = false; d.buscando = true; };
    await passar(110);
    await passar(11);
    confere('busca em andamento volta logo', pedidos >= antes + 2, pedidos - antes);
    mexer = () => {};
  });

  await etapa('Início', async () => {
    await p.goto(process.argv[2]);
    await p.clock.runFor(100);
    await passar(1);
    const antes = await texto('.topo-outros .indicador-valor');
    await passar(61);
    confere('patrimônio muda', await texto('.topo-outros .indicador-valor') !== antes, antes);
    confere('Início diz o atraso', (await texto('.topo-outros')).includes('atraso de 15 minutos'), await texto('.topo-outros'));
  });

  confere('erros de JavaScript', !erros.length, erros);
  falhas.forEach((f) => console.log(f));
  await navegador.close();
  process.exit(falhas.length ? 1 : 0);
})();
