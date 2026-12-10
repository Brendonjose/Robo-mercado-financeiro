"""Painel web do robô (Streamlit). Feito para abrir no celular.

No servidor ele só escuta dentro da própria máquina (127.0.0.1). Quem recebe o
acesso de fora é o Caddy, que cuida do HTTPS e pede login e senha.

Rodar localmente para testar:
    streamlit run cerebro/painel/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # raiz do projeto (o Streamlit não põe sozinho)

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from cerebro.painel import dados as D
from comum.config import carregar_config
from comum.estado import EstadoRobo

AZUL, CINZA = "#257de0", "#8a8a8a"
NOMES_MOTIVO = {"stop": "stop", "alvo": "alvo", "prazo": "prazo", "gap": "abriu abaixo do stop",
                "sinal": "sinal de saída", "fim": "fim do teste"}

def _br(quando) -> str:
    """'2026-12-09 18:45:09' -> '09/12/2026 18:45'."""
    return pd.Timestamp(quando).strftime("%d/%m/%Y %H:%M") if quando else "?"


st.set_page_config(page_title="Robô Trader B3", page_icon="📈", layout="centered")
estado = EstadoRobo()
painel = D.ler()
capital = carregar_config().risco.capital_inicial

st.header("📈 Robô Trader B3")
st.caption("Fase 4 — carteira **simulada**. Nenhuma ordem real é enviada.")

# ---------- status e botão parar/retomar ----------
s = estado.status()
desde = _br(s["atualizado_em"])
if s["ligado"]:
    st.success(f"🟢 **LIGADO** desde {desde}  \n{s['motivo']}")
else:
    st.error(f"🔴 **PARADO** desde {desde}  \n{s['motivo']}")

with st.expander("Parar / retomar o robô"):
    if s["ligado"]:
        confirmar = st.checkbox("Confirmo que quero PARAR o robô")
        if st.button("⏹ Parar", type="primary", disabled=not confirmar):
            estado.parar("parado pelo painel")
            st.rerun()
    else:
        confirmar = st.checkbox("Confirmo que quero RETOMAR o robô")
        if st.button("▶️ Retomar", disabled=not confirmar):
            estado.retomar("retomado pelo painel")
            st.rerun()

# ---------- resultados ----------
pat = painel.patrimonio
if len(pat) == 0:
    st.info("Ainda não há decisão registrada. Ela sai todo dia útil às 21h30, depois da coleta.")
else:
    st.subheader("Resultado")
    st.metric("Patrimônio", D.rs(float(pat.iloc[-1])), f"{D.rs(float(pat.iloc[-1]) - capital, True)} desde o início")
    periodos = D.resultado_periodos(pat)
    colunas = st.columns(3)
    for col, nome in zip(colunas, ["Último pregão", "Semana", "Mês"]):
        valor, pct = periodos[nome]
        col.metric(nome, D.rs(valor, True), f"{pct:+.2f}%".replace(".", ","))

    st.subheader("Curva de capital")
    if len(pat) < 2:
        st.caption("A curva aparece a partir do segundo pregão simulado.")
    curva = pat.rename_axis("Data").reset_index(name="Patrimônio")
    linha = alt.Chart(curva).mark_line(color=AZUL, strokeWidth=2).encode(
        x=alt.X("Data:T", title=None, axis=alt.Axis(format="%d/%m")),
        y=alt.Y("Patrimônio:Q", title="R$", scale=alt.Scale(zero=False), axis=alt.Axis(format=",.0f")),
        tooltip=[alt.Tooltip("Data:T", format="%d/%m/%Y"), alt.Tooltip("Patrimônio:Q", format=",.2f")])
    base = alt.Chart(pd.DataFrame({"y": [capital]})).mark_rule(color=CINZA, strokeDash=[4, 4]).encode(y="y:Q")
    if len(pat) >= 2:
        st.altair_chart(linha + base, use_container_width=True)
    st.caption(f"Linha tracejada: capital inicial ({D.rs(capital)}). O caixa parado rende CDI.")

# ---------- posições e próximas compras ----------
st.subheader("Posições abertas")
if len(painel.posicoes):
    pos = painel.posicoes.rename(columns={"ativo": "Ação", "entrada": "Entrada", "qtd": "Qtd",
                                          "preco_entrada": "Preço entrada", "stop": "Stop", "alvo": "Alvo",
                                          "valor_atual": "Valor atual", "dias": "Pregões"})
    st.dataframe(pos, hide_index=True, use_container_width=True,
                 column_config={c: st.column_config.NumberColumn(format="R$ %.2f")
                                for c in ["Preço entrada", "Stop", "Alvo", "Valor atual"]})
else:
    st.write("Nenhuma.")

st.subheader("Conta demo (executor no MT5)")
real = estado.carteira_real()
if real:
    st.write(f"Capital do robô {D.rs(real['capital'])} · caixa {D.rs(real['caixa'])} · "
             f"atualizado em {_br(real['data_hora'])}")
    if real["posicoes"]:
        st.dataframe(pd.DataFrame(real["posicoes"]).rename(columns={
            "ativo": "Ação", "qtd": "Qtd", "preco_medio": "Preço médio", "preco_atual": "Preço atual",
            "stop": "Stop", "alvo": "Alvo"}), hide_index=True, use_container_width=True,
            column_config={c: st.column_config.NumberColumn(format="R$ %.2f")
                           for c in ["Preço médio", "Preço atual", "Stop", "Alvo"]})
    else:
        st.write("Nenhuma posição na conta demo.")
    st.caption("Compare com 'Posições abertas' (simulação): as duas devem andar juntas.")
else:
    st.write("O executor ainda não enviou a carteira (começa na Fase 5).")

st.subheader("Compras previstas para o próximo pregão")
if len(painel.candidatos):
    cand = painel.candidatos.assign(prob=lambda d: 100 * d["prob"]).rename(columns={
        "ativo": "Ação", "qtd": "Qtd (aprox.)", "preco_ref": "Preço ref.", "stop_ref": "Stop",
        "alvo_ref": "Alvo", "prob": "Confiança %"})
    st.dataframe(cand, hide_index=True, use_container_width=True,
                 column_config={**{c: st.column_config.NumberColumn(format="R$ %.2f")
                                   for c in ["Preço ref.", "Stop", "Alvo"]},
                                "Confiança %": st.column_config.NumberColumn(format="%.0f%%")})
else:
    st.write("Nenhuma (nenhuma ação passou a régua ou não há vaga).")

# ---------- histórico ----------
st.subheader("Histórico de operações")
op = painel.operacoes
if len(op):
    acerto = 100 * (op["resultado"] > 0).mean()
    st.write(f"{len(op)} operações · {acerto:.0f}% de acerto · resultado {D.rs(op['resultado'].sum(), True)}")
    hist = op.sort_values("saida", ascending=False).assign(motivo=lambda d: d["motivo"].map(NOMES_MOTIVO).fillna(d["motivo"]))
    hist = hist[["ativo", "entrada", "saida", "qtd", "resultado", "retorno_pct", "motivo"]].rename(columns={
        "ativo": "Ação", "entrada": "Entrada", "saida": "Saída", "qtd": "Qtd", "resultado": "Resultado",
        "retorno_pct": "Retorno %", "motivo": "Motivo da saída"})
    st.dataframe(hist, hide_index=True, use_container_width=True,
                 column_config={"Resultado": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Retorno %": st.column_config.NumberColumn(format="%.1f%%")})
else:
    st.write("Nenhuma operação encerrada ainda.")

# ---------- status técnico ----------
st.subheader("Status")
modelo = D.modelo_info()
dec = painel.decisao
linhas = []
if dec:
    linhas.append(f"**Última decisão:** pregão de {pd.Timestamp(dec['data']):%d/%m/%Y} (gerada em {_br(dec['gerado_em'])}), "
                  f"{int(dec['sinais'])} sinal(is)")
if modelo:
    linhas.append(f"**Modelo:** {modelo['versao']} · treinado em {_br(modelo.get('treinado_em'))} · "
                  f"próximo retreino em {D.proximo_retreino(modelo['trimestre'])}")
contato = estado.ultimo_contato()
if contato:
    mt5 = "MT5 conectado" if contato["mt5_conectado"] else "⚠️ MT5 DESCONECTADO"
    linhas.append(f"**Executor:** último contato em {_br(contato['data_hora'])} · {mt5}")
else:
    linhas.append("**Executor (MT5):** ainda não conectado — entra na Fase 5 (conta demo)")
st.markdown("  \n".join(linhas))

with st.expander("Últimos eventos (parar, retomar, avisos)"):
    ev = estado.ultimos_eventos(15)
    if ev:
        st.dataframe(pd.DataFrame(ev).rename(columns={"data_hora": "Quando", "tipo": "Tipo", "detalhe": "Detalhe"}),
                     hide_index=True, use_container_width=True)
    else:
        st.write("Nenhum.")

# ---------- relatórios semanal e de IR ----------
st.subheader("Relatórios")
for tipo, titulo in [("semanal", "📅 Relatório semanal (simulado x MT5)"), ("ir", "🧾 Imposto de renda do mês")]:
    with st.expander(titulo):
        r = estado.ultimo_relatorio(tipo)
        if r:
            st.caption(f"Gerado em {_br(r['data_hora'])}")
            st.text(r["texto"])
        else:
            st.write("Ainda não gerado (o semanal sai na segunda às 11h; o de IR, no dia 5 de cada mês).")
with st.expander("🧾 IR mês a mês (tabela para o contador)"):
    try:
        from cerebro.relatorios import ir as IR
        from comum.config import env as _env
        ap = IR.apurar(estado.negocios(demo=_env("CONTA_MT5", "demo") != "real"), IR.RegrasIR.do_arquivo(),
                       ate_mes=str(pd.Timestamp.today().to_period("M")))
        if ap.meses.empty:
            st.write("Nenhuma venda registrada ainda.")
        else:
            st.dataframe(ap.meses, hide_index=True, use_container_width=True)
            st.download_button("Baixar vendas (CSV)", ap.vendas.to_csv(index=False, sep=";", decimal=","),
                               file_name="ir_vendas.csv", mime="text/csv")
    except Exception as e:                     # o painel nunca cai por causa do relatório
        st.write(f"Não consegui calcular agora: {type(e).__name__}")

# ---------- backtest e pesquisa ----------
rel = D.relatorio_mais_recente()
with st.expander("Relatório do backtest"):
    if rel:
        st.caption(f"Arquivo {rel.name}")
        components.html(rel.read_text(encoding="utf-8"), height=900, scrolling=True)
    else:
        st.write("Nenhum relatório no servidor. Para gerar: `python -m cerebro.modelos.relatorio_backtest`")

with st.expander("O que o robô está pesquisando"):
    st.markdown("- **Day trade:** guardando o histórico intradiário do MT5 (1, 5 e 15 minutos) para um backtest "
                "com pote separado e teto de perda mensal.\n"
                "- **Swing:** acompanhando se a carteira simulada repete o resultado do backtest.")
