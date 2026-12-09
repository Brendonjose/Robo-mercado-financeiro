# Guia 10 — API do cérebro e backup diário na AWS (S3)

Tempo estimado: 25 minutos. Você vai usar o **console da AWS** e a **janela do `ssh`** (servidor).

- **API:** a "porta" por onde o executor (o seu computador com o MT5) vai conversar com o servidor
  na Fase 5. Fica em `https://SEU-ENDERECO/api/` e só aceita quem tiver o **token** (uma senha longa
  que o servidor cria sozinho e guarda no `.env`).
- **Backup:** todo dia às 23h45 o servidor copia o banco de dados e os modelos. Guarda 7 cópias nele
  mesmo e manda uma cópia para o **S3** (o "HD na nuvem" da AWS), onde ficam as dos últimos 30 dias.
  **Custo:** alguns centavos de dólar por mês (são poucos MB), pagos pelos créditos.

> 🔐 Nunca me mande o token da API, chaves da AWS ou prints do arquivo `.env`.
> Neste guia **não é criada nenhuma chave da AWS**: o servidor ganha uma "função" (IAM role)
> que só deixa ele mexer na pasta do backup.

---

## 1. Atualizar o robô e ligar a API

Conecte com `ssh` como sempre.

1. Este comando baixa o código novo e roda os testes:
   ```
   cd ~/robo-trader && bash deploy/atualizar.sh
   ```
   ✅ Esperado: `120 passed` e `Atualizado.`
2. Este comando reinstala o painel **mantendo a sua senha** e liga a API:
   ```
   bash deploy/instalar_painel.sh --manter-senha
   ```
   ✅ No fim deve aparecer `API: {"ok":true}`

## 2. Criar o "bucket" do S3 (a pasta do backup na nuvem)

1. Console da AWS → pesquise **S3** → **Criar bucket**.
2. **Região:** a **Região selecionada do seu projeto AWS**, a mesma do servidor (a sua conta usa uma
   Região só). Para confirmar: em **AWS Settings** (settings.aws.com) → **View all projects** → seu projeto →
   **Overview** → **Additional info** → **Region**. Também aparece no canto superior direito do console
   quando você abre o servidor em EC2 (ex.: `us-east-2` = Ohio). Anote o código da Região.
3. **Nome:** precisa ser único no mundo. Use algo como `robo-trader-backup-` + 6 números quaisquer
   (ex.: `robo-trader-backup-482913`). Anote o nome.
4. Deixe **"Bloquear todo o acesso público"** marcado (já vem assim). Não mude mais nada.
5. **Criar bucket**.

## 3. Dar permissão ao servidor (sem chaves)

**3.1 Criar a função:**
1. Console → pesquise **IAM** → **Funções** (Roles) → **Criar função**.
2. Tipo de entidade: **Serviço da AWS**; caso de uso: **EC2** → **Próximo**.
3. Na tela de permissões **não marque nada** → **Próximo**.
4. Nome: `robo-backup-servidor` → **Criar função**.

**3.2 Dar acesso só à pasta do backup:**
1. Abra a função `robo-backup-servidor` → **Adicionar permissões** → **Criar política em linha**.
2. Clique em **JSON**, apague o que estiver lá e cole o texto abaixo,
   **trocando `NOME-DO-BUCKET` (2 vezes) pelo nome que você anotou**:
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
         "Resource": "arn:aws:s3:::NOME-DO-BUCKET/robo-trader/*"
       },
       {
         "Effect": "Allow",
         "Action": "s3:ListBucket",
         "Resource": "arn:aws:s3:::NOME-DO-BUCKET",
         "Condition": {"StringLike": {"s3:prefix": "robo-trader/*"}}
       }
     ]
   }
   ```
3. **Próximo** → nome da política: `robo-backup-s3` → **Criar política**.

**3.3 Entregar a função ao servidor:**
1. Console → **EC2** → **Instâncias** → marque o servidor do robô.
2. **Ações** → **Segurança** → **Modificar função do IAM**.
3. Escolha `robo-backup-servidor` → **Atualizar função do IAM**.

## 4. Configurar e testar o backup

1. No servidor, abra o `.env`:
   ```
   nano .env
   ```
2. Preencha as linhas (se não existirem, acrescente no fim):
   ```
   BACKUP_BUCKET=nome-que-voce-anotou
   BACKUP_REGIAO=codigo-da-regiao-que-voce-anotou
   ```
   (ex.: `us-east-2`)
   Salvar: `Ctrl+O`, `Enter`; sair: `Ctrl+X`.
3. Este comando faz um backup agora, para testar:
   ```
   .venv/bin/python -m comum.backup
   ```
   ✅ Esperado: `Backup enviado: s3://.../robo-trader/robo_2026-...tar.gz (0.x MB); 0 antigo(s) apagado(s).`
4. Este comando mostra quando será o próximo backup automático (deve ser hoje às 23:45):
   ```
   systemctl list-timers robo-backup.timer
   ```

Se o backup falhar, chega um aviso no Telegram. Me mande o print da mensagem.

## 5. Conferir a API

No navegador (pode ser o celular), abra `https://SEU-ENDERECO.duckdns.org/api/saude`.
✅ Deve aparecer `{"ok":true}`, **sem pedir senha** (essa rota só diz que o servidor está no ar).
As outras rotas da API recusam qualquer um sem o token.

## Problemas comuns

| Mensagem | O que fazer |
| --- | --- |
| `Unable to locate credentials` / `NoCredentialsError` / "não tem permissão da AWS" | A função não foi entregue ao servidor: refaça o passo 3.3 e espere 1 minuto. Para conferir, rode no servidor o comando `bash deploy/conferir_funcao_aws.sh` (deve mostrar `robo-backup-servidor`) |
| `AccessDenied` | O nome do bucket na política (passo 3.2) não bate com o do `.env`. Confira as 2 trocas |
| `NoSuchBucket` | Nome do bucket errado no `.env` |
| `AccessDenied` de repente, num backup que funcionava | Confira se o projeto atingiu o **limite de gastos**: AWS Settings → **Billing** |
| Erro ao criar o bucket em outra Região | A sua conta só permite a Região do projeto: use a do passo 2 |
| `API:` vazio no passo 1 | Espere 1 minuto e abra `/api/saude` no navegador (passo 5) |
