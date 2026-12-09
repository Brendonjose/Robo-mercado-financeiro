# Guia 7 — Testar o MetaTrader 5 (conta demo da Rico)

Tempo estimado: 15 minutos. Tudo no **seu notebook Windows** (o MT5 não roda no servidor Linux).

> ⚠️ **Não faça este guia na janela do `ssh`** (onde aparece `ubuntu@ip-...`): isso é o servidor da AWS. Use o **Prompt de Comando do Windows**, com o ambiente virtual ativado (no início da linha aparece `(.venv)`).
> Para atualizar o **servidor**, o comando é outro: `cd ~/robo-trader && bash deploy/atualizar.sh`.

> O teste **só lê dados**: não envia nenhuma ordem.
>
> 🔐 Nunca mande para ninguém (nem para mim) o login, a senha ou o número da conta do MT5.

---

## 1. Deixar o MT5 aberto e logado
1. Abra o MetaTrader 5 da Rico e entre na **conta demo**.
2. No canto inferior direito deve aparecer a barra de conexão com números (ex.: `123/4 kb`). Se aparecer "Sem conexão", o login não funcionou.

## 2. Liberar mais histórico (recomendado)
O MT5 guarda poucas barras por padrão. Para medir tudo o que a Rico oferece:
1. Menu **Ferramentas** → **Opções** → aba **Gráficos**.
2. Em **Máx. barras no gráfico**, escolha **Ilimitado** (ou o maior número da lista) → **OK**.
3. Feche e abra o MT5 de novo (e confira que continua logado).

## 3. Atualizar o projeto
Abra o **Prompt de Comando** na pasta do projeto e ative o ambiente virtual, como no Guia 1.

Este comando baixa as minhas atualizações:
```
git pull
```
Este comando instala as bibliotecas novas (inclusive a do MetaTrader 5):
```
pip install -r requirements.txt
```
> Se der erro na instalação do `MetaTrader5`, rode `python --version` e me mande o número da versão.

## 4. Rodar o teste
Este comando conecta no MT5 aberto e mede quanto histórico a Rico entrega:
```
python -m executor.corretoras.teste_mt5
```
Não precisa preencher nada no `.env`: o teste usa o MT5 que já está aberto e logado.

## 5. Me mandar o resultado
O resumo aparece na tela e fica salvo em `logs\teste_mt5.txt`. Ele **não tem senhas**, só:
- o nome do servidor e se a conta é DEMO;
- quais ativos foram encontrados (PETR4, VALE3, WIN...);
- quantas barras de 1, 5 e 15 minutos, 1 hora e diário existem, e desde quando.

Copie o texto (ou mande um print) aqui no chat.

### Se aparecer "Não conectou ao MT5"
- Confira se o MT5 está **aberto** e **logado** (passo 1).
- Se tiver mais de um MetaTrader instalado, me avise: aí preenchemos `MT5_CAMINHO` no `.env` com o caminho do `terminal64.exe` da Rico.
