# Guia 9 — Painel web no celular (HTTPS + senha)

Tempo estimado: 20 minutos. Você vai usar o **site do DuckDNS**, o **console da AWS** e a **janela do `ssh`** (servidor).

> O que há em cada tela e como começar a usar está no [guia 14](14-site-pessoal.md). Este guia é só para **instalar**.

Como funciona, em uma frase: o painel roda escondido dentro do servidor e o **Caddy** (programa gratuito)
fica na porta da frente, pedindo **usuário e senha** e criptografando a conexão (**HTTPS**, o cadeado
no navegador) com um certificado gratuito que ele mesmo renova.

> 🔐 A senha do painel você só digita no servidor (passo 4) e no celular. **Nunca mande para mim.**
> Ela não fica gravada em lugar nenhum: o servidor guarda só um "embaralhado" dela (hash).

---

## 1. Apontar o seu endereço do DuckDNS para o servidor

1. Entre em **duckdns.org** com a sua conta.
2. Na linha do seu domínio, no campo **current ip**, digite o IP fixo do servidor: `3.149.30.129`
3. Clique em **update ip**. Deve aparecer "updated" e o IP novo na linha.

> Como o IP do servidor é fixo (Elastic IP), não precisa de nenhum programa para atualizar o DuckDNS.

## 2. Abrir as portas 80 e 443 na AWS

O celular precisa alcançar o servidor pela web. A porta **443** é a do HTTPS; a **80** é usada só para
o certificado ser emitido e para redirecionar quem digitar `http://` para `https://`.

1. Console da AWS → **EC2** → **Instâncias** → clique no servidor do robô.
2. Aba **Segurança** → clique no **grupo de segurança** (algo como `sg-...`).
3. **Editar regras de entrada** → **Adicionar regra**:
   - Tipo **HTTP**, Origem **Qualquer local-IPv4** (`0.0.0.0/0`)
4. **Adicionar regra** de novo:
   - Tipo **HTTPS**, Origem **Qualquer local-IPv4** (`0.0.0.0/0`)
5. **Salvar regras**. Não mexa na regra do **SSH** (ela continua só para o seu IP).

## 3. Atualizar o robô no servidor

Conecte com `ssh` como sempre. Este comando baixa o código novo, instala o que for preciso e roda os testes:
```
cd ~/robo-trader && bash deploy/atualizar.sh
```
✅ Esperado: uma linha terminando em `passed` e, no fim, `Atualizado.`

## 4. Instalar o painel

Este comando instala o Caddy, configura o HTTPS e liga o painel:
```
bash deploy/instalar_painel.sh
```
Ele vai perguntar:
1. **Endereço do DuckDNS** — o seu, por ex. `meurobo.duckdns.org` (sem `https://`).
2. **Nome de usuário** — o que você quiser, ex. `brendon`.
3. **Senha** — **mínimo 12 caracteres**, duas vezes. Ela não aparece enquanto você digita (é normal).
   Use uma senha nova, que você não usa em outro lugar. Anote no seu gerenciador de senhas.

✅ No fim aparece: `PRONTO! Abra no celular: https://...`

> Esqueceu a senha ou quer trocar? Rode `bash deploy/instalar_painel.sh` de novo. Para reinstalar com a mesma senha,
> rode `bash deploy/instalar_painel.sh --manter-senha`.

## 5. Abrir no celular

1. No navegador do celular, abra `https://SEU-ENDERECO.duckdns.org`
2. Vai aparecer uma janela pedindo **usuário e senha**. Digite os do passo 4.
3. O site abre no **Início**. O robô (situação, posições, compras previstas, curva, histórico e modelo) fica em
   **Robô**; no celular, em **Mais**, na barra de baixo.
4. Dica: no menu do navegador, **"Adicionar à tela inicial"** cria um ícone como se fosse um aplicativo.

> A curva de capital aparece a partir do segundo pregão simulado.

## 6. Testar o botão parar/retomar

1. Em **Robô**, marque **Quero parar as compras novas** e toque em **Parar compras novas**.
2. No Telegram, envie `/status`: deve aparecer 🔴 PARADO ("parado pelo site").
3. Volte ao site, marque a confirmação e toque em **Retomar compras** (ou `/retomar` no Telegram).

Me mande um **print do painel no celular** (pode cobrir o endereço, se quiser).

## Problemas comuns

| O que aparece | O que fazer |
| --- | --- |
| `aponta para '...', mas este servidor é ...` | O IP no DuckDNS está errado: refaça o passo 1, espere 1 minuto e rode o script de novo |
| O site não abre / demora e falha | Confira as regras 80 e 443 do passo 2 |
| Aviso de "conexão não segura" no 1º acesso | Espere 1 minuto (o certificado está sendo emitido) e recarregue |
| Pede a senha toda hora | Normal em aba anônima; numa aba comum o navegador lembra |
| Painel com erro | No servidor: `sudo journalctl -u robo-painel -n 50` e me mande o print |
