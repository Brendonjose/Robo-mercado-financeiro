"""Bot do Telegram do robô.

Como rodar (na pasta do projeto, com o ambiente virtual ativado):
    python -m cerebro.telegram.bot
"""

from __future__ import annotations

import logging
import sys

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from cerebro.telegram import cmd_longo_prazo, comandos
from comum.config import ErroConfiguracao, carregar_config, carregar_env, env
from comum.estado import EstadoRobo
from comum.logs import configurar_logs

log = logging.getLogger("telegram_bot")


def criar_app(token: str, chat_autorizado: str) -> Application:
    cfg = carregar_config()
    estado = EstadoRobo()
    ambiente = env("AMBIENTE", "desenvolvimento")

    def protegido(acao, com_args: bool = False):
        """Envolve um comando: só o chat autorizado é atendido.

        com_args=True: a ação recebe a lista de palavras depois do comando
        (ex.: "/gasto 50 mercado" -> ["50", "mercado"])."""
        async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            chat_id = update.effective_chat.id
            comando = update.message.text if update.message else "?"
            if not chat_autorizado:
                log.info("Chat %s pediu %s, mas TELEGRAM_CHAT_ID não está configurado", chat_id, comando)
                await update.message.reply_text(comandos.texto_chat_nao_configurado(chat_id))
                return
            if not comandos.chat_autorizado(chat_id, chat_autorizado):
                log.warning("Comando %s RECUSADO de chat não autorizado %s", comando, chat_id)
                return  # não responde a estranhos
            log.info("Comando %s recebido do chat autorizado", comando)
            try:
                resposta = acao(list(context.args or [])) if com_args else acao()
            except Exception:
                log.exception("Comando %s falhou", comando)
                resposta = "⚠️ Não consegui gerar isso agora. O erro ficou registrado no log do servidor."
            if isinstance(resposta, cmd_longo_prazo.Resposta):          # vem com botões
                await update.message.reply_text(resposta.texto[:4000], reply_markup=resposta.teclado())
            else:
                for parte in comandos.em_partes(resposta):
                    await update.message.reply_text(parte)
            log.info("Resposta enviada para %s", comando)
        return handler

    async def avisar_inicio(app: Application) -> None:
        if chat_autorizado:
            await app.bot.send_message(chat_id=int(chat_autorizado),
                                       text="🤖 Bot iniciado. Envie /status para ver a situação.")

    app = Application.builder().token(token).post_init(avisar_inicio).build()
    app.add_handler(CommandHandler(["start", "ajuda", "help"], protegido(comandos.texto_inicio)))
    app.add_handler(CommandHandler("status", protegido(lambda: comandos.texto_status(estado, cfg, ambiente))))
    app.add_handler(CommandHandler("parar", protegido(lambda: comandos.executar_parar(estado))))
    app.add_handler(CommandHandler("retomar", protegido(lambda: comandos.executar_retomar(estado))))
    app.add_handler(CommandHandler("resumo", protegido(lambda: comandos.texto_resumo(estado))))
    app.add_handler(CommandHandler(["posicao", "posicoes"], protegido(lambda: comandos.texto_posicao(estado))))
    app.add_handler(CommandHandler("semana", protegido(lambda: comandos.texto_semana(estado))))
    app.add_handler(CommandHandler("ir", protegido(lambda: comandos.texto_ir(estado))))
    # sistema pessoal: cada módulo registra os próprios comandos
    from cerebro.telegram import cmd_financas, cmd_investimentos
    cmd_financas.registrar(app, protegido)
    cmd_investimentos.registrar(app, protegido)
    cmd_longo_prazo.registrar(app, protegido, chat_autorizado)
    return app


def main() -> int:
    carregar_env()
    configurar_logs("telegram.log")
    token = env("TELEGRAM_TOKEN")
    if not token:
        print("ERRO: TELEGRAM_TOKEN está vazio no arquivo .env.\n"
              "Siga o guia docs/guias/02-criar-bot-telegram.md.")
        return 1
    chat = env("TELEGRAM_CHAT_ID")
    if chat and not chat.lstrip("-").isdigit():
        print("ERRO: TELEGRAM_CHAT_ID deve ser só números (pode começar com '-').")
        return 1
    try:
        app = criar_app(token, chat)
    except ErroConfiguracao as e:
        print(f"ERRO de configuração: {e}")
        return 1
    log.info("Bot iniciando (chat autorizado configurado: %s)", "sim" if chat else "não")
    print("Bot rodando. Para encerrar, aperte Ctrl+C.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
