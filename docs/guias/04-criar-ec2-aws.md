# Guia 4 — Preparar a conta AWS e criar o servidor (EC2)

Tempo estimado: 45 minutos. Você faz isso **uma vez só**.

> 🔐 **Regras de ouro:** nunca mande para ninguém (nem para mim no chat) a senha da AWS, códigos de verificação, chaves de acesso ou o arquivo `.pem`.
>
> O console da AWS muda de visual de tempos em tempos. Se um botão estiver com outro nome, procure algo parecido ou me mande um print.

---

## Parte 1 — Proteger a conta (10 min)

### 1.1 Verificação em duas etapas (MFA)
**MFA** é o código extra do celular, além da senha. Sem ele, quem descobrir sua senha pode gastar no seu cartão.
1. Entre em https://console.aws.amazon.com com o e-mail da conta (usuário raiz, ou *root*).
2. Clique no seu nome (canto superior direito) → **Security credentials** (Credenciais de segurança).
3. Em **Multi-factor authentication (MFA)** → **Assign MFA device**.
4. Escolha **Authenticator app**, dê um nome (ex.: `celular`) e leia o QR Code com um app autenticador (Google Authenticator, Microsoft Authenticator ou Authy).
5. Digite dois códigos seguidos do app e confirme.

### 1.2 Conferir os créditos
1. Na barra de busca do topo, digite **Billing** e abra **Billing and Cost Management**.
2. Procure **Credits** (Créditos) e anote **o valor** e **a data de validade**.

📋 *Me conte a data de validade dos créditos.*

### 1.3 Alerta de orçamento
Assim você recebe um e-mail se o gasto passar do esperado.
1. Ainda no Billing, menu lateral → **Budgets** → **Create budget**.
2. Escolha **Use a template** → **Monthly cost budget**.
3. Nome: `robo-mensal`. Valor: **20** (dólares). E-mail: o seu.
4. Clique em **Create budget**.

> Os créditos pagam a conta, mas o alerta mostra quanto você está **consumindo**. Pelo plano, o gasto esperado é de ~US$ 18/mês.

---

## Parte 2 — Criar o servidor (25 min)

### 2.1 Escolher a região
No canto superior direito, ao lado do seu nome, escolha **US East (N. Virginia) — us-east-1**.

Por que não São Paulo? Em São Paulo o servidor custa ~50% mais caro, e o "cérebro" não precisa estar perto da B3: ele não envia ordens. O executor, que envia ordens, será decidido na Fase 5.

### 2.2 Lançar a instância
**Instância** é o nome que a AWS dá a um servidor.
1. Na busca do topo, digite **EC2** e abra.
2. Clique em **Launch instance** (Executar instância).
3. Preencha:

| Campo | O que colocar |
| --- | --- |
| **Name** | `robo-cerebro` |
| **Application and OS Images** | **Ubuntu** → **Ubuntu Server 24.04 LTS** → Architecture: **64-bit (Arm)** |
| **Instance type** | **t4g.small** (2 GB de memória). Se não aparecer ou estiver bloqueado, me mande um print |
| **Key pair** | **Create new key pair** → Nome: `robo-aws` → Tipo: **ED25519** → Formato: **.pem** → **Create**. O arquivo `robo-aws.pem` será baixado: **guarde bem, é a chave da porta do servidor** |
| **Network settings** → **Edit** | Deixe **Auto-assign public IP: Enable**. Em *Firewall*, escolha **Create security group**, nome `robo-cerebro-sg`. Na regra de **SSH**, em *Source type*, escolha **Custom** e digite o seu IP de casa com `/32` no final (veja o seu IP em https://checkip.amazonaws.com — ex.: `203.0.113.10/32`). **Não** use "My IP": ele às vezes pega um endereço IPv6 e a conexão não funciona |
| | **Não** marque HTTP/HTTPS por enquanto (o painel vem depois) |
| **Configure storage** | **30** GiB, tipo **gp3** |

4. Clique em **Launch instance**.

> O **security group** é o firewall da AWS: o porteiro que decide quem entra. Com "My IP", só a internet da sua casa consegue entrar no servidor. Se a sua internet trocar de IP (acontece com algumas operadoras), a conexão vai recusar. Aí é só editar essa regra e escolher **My IP** de novo.

### 2.3 Fixar o endereço do servidor (Elastic IP)
Sem isso, o endereço do servidor muda toda vez que ele for desligado e religado.
1. No menu lateral do EC2 → **Elastic IPs** → **Allocate Elastic IP address** → **Allocate**.
2. Selecione o IP criado → **Actions** → **Associate Elastic IP address**.
3. Em *Instance*, escolha `robo-cerebro` → **Associate**.
4. **Anote esse IP** (ex.: `3.85.120.45`). É o endereço do seu servidor.

> Enquanto estiver ligado ao servidor, o Elastic IP custa o mesmo que um IP comum (já está na estimativa). **Se um dia apagar o servidor, libere o Elastic IP também**, senão ele continua cobrando.

---

## Parte 3 — Primeira conexão pelo seu notebook (10 min)

### 3.1 Guardar a chave
1. No Explorador de Arquivos, abra `C:\Users\brend` e crie uma pasta chamada `.ssh` (com o ponto), se ela não existir.
2. Mova o `robo-aws.pem` da pasta Downloads para `C:\Users\brend\.ssh\`.

### 3.2 Proteger a chave
Abra o **Prompt de Comando**. Este comando faz o Windows deixar só o seu usuário ler a chave (sem isso, a conexão é recusada):
```
icacls "%USERPROFILE%\.ssh\robo-aws.pem" /inheritance:r /grant:r "%USERNAME%:R"
```

### 3.3 Conectar
Este comando abre uma conexão segura com o servidor. Troque `SEU_IP` pelo Elastic IP anotado:
```
ssh -i "%USERPROFILE%\.ssh\robo-aws.pem" ubuntu@SEU_IP
```
- Na primeira vez ele pergunta `Are you sure you want to continue connecting?`. Digite `yes` e aperte Enter.
- Se aparecer algo como `ubuntu@ip-172-...:~$`, **você está dentro do servidor**. 🎉
- Para sair do servidor, digite `exit`.

### Se der `Connection timed out`
O pedido nem chega ao servidor: quase sempre é o firewall (security group).
1. Abra https://checkip.amazonaws.com e anote seu IP (formato `203.0.113.10`).
2. EC2 → Instâncias → `robo-cerebro` → aba **Segurança** → clique no grupo de segurança → **Regras de entrada**.
3. A regra **SSH** precisa ter a origem `SEU_IP/32`, com a versão do IP **IPv4**. Se estiver diferente (ou aparecer **IPv6**), clique em **Editar regras de entrada**, troque a origem para **Personalizado** → `SEU_IP/32` → **Salvar regras**.

Algumas operadoras trocam o IP de casa de tempos em tempos: se um dia voltar a dar timeout, repita esses passos.

**SSH** é a "linha de comando remota": tudo o que você digitar nessa janela roda no servidor da AWS, não no seu notebook.

Próximo passo: [Guia 5 — Instalar o robô no servidor](05-instalar-robo-no-servidor.md).
