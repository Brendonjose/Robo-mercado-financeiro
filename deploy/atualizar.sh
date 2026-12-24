#!/usr/bin/env bash
# Baixa a versão mais nova do código, roda os testes e reinicia o robô e o site.
# Se as bibliotecas ou os testes falharem, volta sozinho para a versão que estava no ar.
# Os limites que ele mudou em config/longo_prazo.yaml são mantidos.
# Uso (no servidor, dentro da pasta do projeto):  bash deploy/atualizar.sh
set -euo pipefail
cd "$(dirname "$0")/.."
DESISTIU="Nada mudou. Me mande o print desta tela."
MARCA="$(git rev-parse --git-dir)/robo-no-ar"
LIMITES="config/longo_prazo.yaml"
# Existe só do momento em que os limites dele saem do lugar até a atualização terminar:
# "meu" = o arquivo dele, intacto; "base" = a versão do robô em que ele mudou os números.
GUARDA="$(git rev-parse --git-dir)/robo-limites"

# Mostra o arquivo de uma versão do robô com os números dele. Parte sempre do original, então pode repetir.
juntar() {
    git show "$(cat "$GUARDA/base"):$LIMITES" > "$GUARDA/antes" \
        && git show "$1:$LIMITES" > "$GUARDA/nova" \
        && git merge-file -p -q "$GUARDA/meu" "$GUARDA/antes" "$GUARDA/nova"
}
por_limites() { juntar HEAD > "$GUARDA/junto" && cp "$GUARDA/junto" "$LIMITES"; }

baixar() {
    git fetch || return 1
    # a vez passada parou no meio: devolve os limites dele; se ele mexeu no arquivo depois disso, vale o de agora
    if [ -d "$GUARDA" ] && ! cmp -s "$LIMITES" "$GUARDA/junto"; then
        if git diff --quiet HEAD -- "$LIMITES"; then por_limites || return 1; else rm -rf "$GUARDA"; fi
    fi
    if [ ! -d "$GUARDA" ]; then
        # ele não mudou nada, ou a versão nova não mexe nesse arquivo: o Git resolve sozinho
        if git diff --quiet HEAD -- "$LIMITES" || git diff --quiet HEAD '@{u}' -- "$LIMITES"; then
            git merge --ff-only '@{u}'
            return
        fi
        rm -rf "$GUARDA.novo" && mkdir "$GUARDA.novo" && git rev-parse HEAD > "$GUARDA.novo/base" \
            && cp "$LIMITES" "$GUARDA.novo/meu" && mv "$GUARDA.novo" "$GUARDA" || return 1
    fi
    COPIA="$HOME/longo_prazo-copia-$(date +%Y%m%d-%H%M%S).yaml"
    cp "$LIMITES" "$COPIA" || return 1
    if ! juntar '@{u}' > /dev/null; then
        rm -rf "$GUARDA"
        echo "O arquivo dos limites ($LIMITES) foi mudado por você e também pela versão nova, no mesmo trecho."
        echo "O seu continua no lugar, com uma cópia em $COPIA"
        echo "Nada mudou. O que fazer: guia 15, fim do passo 6."
        exit 1
    fi
    git checkout -q HEAD -- "$LIMITES" && git merge --ff-only '@{u}' && por_limites && return
    por_limites && rm -rf "$GUARDA"                 # não baixou: volta o arquivo dele
    return 1
}

# 1ª parte: baixa o código novo e se reinicia com a versão nova deste script
# (sem isso, o bash continuaria executando a versão antiga que já leu).
if [ "${ROBO_SCRIPT_ATUALIZADO:-}" != "1" ]; then
    ANTES="$(git rev-parse HEAD)"
    echo "==> Baixando atualizações do GitHub"
    if ! baixar; then
        echo "$DESISTIU"
        exit 1
    fi
    exec env ROBO_SCRIPT_ATUALIZADO=1 ROBO_COMMIT_ANTERIOR="$ANTES" bash "$0" "$@"
fi

# De que versão ele veio. O script antigo não diz: aí olhamos o último passo do Git, que só conta se foi um pull
# feito depois que este processo começou (o "exec" mantém o processo). Sem isso, nada foi baixado agora.
ANTES="${ROBO_COMMIT_ANTERIOR:-}"
if [ -z "$ANTES" ]; then
    ANTES="$(git rev-parse HEAD)"
    ULTIMO="$(git log -g -1 --date=unix --format='%gd %gs' HEAD 2>/dev/null || true)"      # HEAD@{1766400000} pull ...
    QUANDO="$(sed -n 's/^HEAD@{\([0-9]*\)} pull.*/\1/p' <<<"$ULTIMO")"
    COMECO=$(( $(date +%s) - $(ps -o etimes= -p $$) - 2 ))
    if [ -n "$QUANDO" ] && [ "$QUANDO" -ge "$COMECO" ]; then
        ANTES="$(git rev-parse 'HEAD@{1}')"
    fi
fi

# Enquanto os serviços não reiniciam, esta marca guarda a versão que está no ar. Se a conexão cair no meio,
# a próxima execução ainda sabe para onde voltar.
if [ -s "$MARCA" ]; then ANTES="$(cat "$MARCA")"; fi
echo "$ANTES" > "$MARCA"

FALHOU=""
reiniciar() {       # um serviço que não volta não impede os outros
    local serv
    for serv in robo-telegram robo-painel robo-api; do
        if [ "$serv" = robo-telegram ] || systemctl is-enabled --quiet "$serv" 2>/dev/null; then
            echo "==> Reiniciando $serv"
            sudo systemctl restart "$serv" || FALHOU="$FALHOU $serv"
        fi
    done
}

voltar() {
    echo "==> Algo falhou. Voltando para a versão que estava no ar"
    # os limites dele saem da frente, a não ser que o arquivo tenha sido mexido depois de juntado
    if [ -d "$GUARDA" ] && cmp -s "$LIMITES" "$GUARDA/junto"; then git checkout -q HEAD -- "$LIMITES"; fi
    # --keep: se ele mudou algum arquivo no servidor, o Git se recusa a voltar em vez de apagar a mudança
    if [ "$(git rev-parse HEAD)" != "$ANTES" ] && ! git reset --keep "$ANTES"; then
        if [ -d "$GUARDA" ] && git diff --quiet HEAD -- "$LIMITES"; then por_limites; fi
        echo "Não voltei para a versão anterior, para não apagar um arquivo que foi mudado neste servidor."
        echo "Não reinicie nada. Me mande o print desta tela."
        exit 1
    fi
    if [ -d "$GUARDA" ] && git diff --quiet HEAD -- "$LIMITES"; then por_limites; fi
    rm -rf "$GUARDA"
    .venv/bin/pip install --quiet -r requirements.txt || echo "Aviso: não consegui reinstalar as bibliotecas da versão anterior."
    reiniciar
    rm -f "$MARCA"
    [ -z "$FALHOU" ] || echo "Aviso: não reiniciou:$FALHOU"
    echo "$DESISTIU"
    exit 1
}

echo "==> Instalando bibliotecas novas (se houver)"
.venv/bin/pip install --quiet -r requirements.txt || voltar
echo "==> Rodando os testes"
.venv/bin/python -m pytest -q || voltar
echo "==> Guardando um backup"
.venv/bin/python -m comum.backup || echo "Aviso: o backup de agora falhou; ele roda de novo às 23:45."

echo "==> Reinstalando serviços e agendamentos (se mudaram)"
PASTA="$(pwd)"; USUARIO="$(whoami)"
instalar() {
    sed "s|__PASTA__|$PASTA|g; s|__USUARIO__|$USUARIO|g" "deploy/$1" \
        | sudo tee "/etc/systemd/system/$1" >/dev/null || FALHOU="$FALHOU $1"
}
for arq in robo-telegram.service robo-coleta.service robo-coleta.timer robo-backup.service robo-backup.timer robo-vigia.service robo-vigia.timer robo-semanal.service robo-semanal.timer robo-ir.service robo-ir.timer robo-patrimonio.service robo-patrimonio.timer robo-longo-prazo.service robo-longo-prazo.timer; do
    instalar "$arq"
done
for serv in robo-painel robo-api; do
    if systemctl is-enabled --quiet "$serv" 2>/dev/null; then instalar "$serv.service"; fi
done
instalar robo-ciclo-mes.service
instalar robo-ciclo-mes.timer
sudo systemctl daemon-reload || FALHOU="$FALHOU daemon-reload"
sudo systemctl enable --now robo-coleta.timer robo-backup.timer robo-vigia.timer robo-semanal.timer robo-ir.timer robo-patrimonio.timer robo-longo-prazo.timer >/dev/null \
    || FALHOU="$FALHOU agendamentos"
sudo systemctl enable --now robo-ciclo-mes.timer >/dev/null || FALHOU="$FALHOU robo-ciclo-mes.timer"
reiniciar
rm -f "$MARCA"
if [ -d "$GUARDA" ]; then echo "==> Seus limites foram mantidos. O arquivo de antes está na sua pasta pessoal: longo_prazo-copia-..."; fi
rm -rf "$GUARDA"
sudo systemctl --no-pager --lines=0 status robo-telegram | head -3 || true

echo "==> Atualizando preços e a foto do patrimônio (o site já está no ar)"
timeout 600 .venv/bin/python -m cerebro.rotina_pessoal \
    || echo "Aviso: a rotina do patrimônio falhou; ela roda de novo às 20:00."
if [ -n "$FALHOU" ]; then
    echo "A versão nova entrou, mas isto falhou:$FALHOU"
    echo "Me mande o print desta tela."
    exit 1
fi
echo "Atualizado."
