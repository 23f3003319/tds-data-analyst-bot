"""Telegram bot + HTTP server for public run logs."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import config
from agent.runner import run_agent
from logger.run_logger import RunLogger

logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("bot")

# Per-chat conversation history for multi-turn questions
_chat_history: dict[int, list[str]] = {}
_processing: set[int] = set()


def _build_response(answer: object, run_log: RunLogger) -> str:
    payload = {
        "answer": answer,
        "log_url": run_log.url(config.PUBLIC_BASE_URL),
    }
    return json.dumps(payload, ensure_ascii=False)


async def handle_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return

    chat_id = update.effective_chat.id
    text = (update.message.text or "").strip()
    if not text:
        return

    if chat_id in _processing:
        await update.message.reply_text("Still working on your previous question. Please wait.")
        return

    _processing.add(chat_id)
    history = _chat_history.setdefault(chat_id, [])
    history.append(text)
    question = history[-1]

    await update.message.chat.send_action("typing")

    run_log = RunLogger(config.LOGS_DIR)
    run_log.log("telegram_message", chat_id=chat_id, text=text, turn=len(history))

    try:
        answer = await asyncio.to_thread(run_agent, question, run_log)
        response_text = _build_response(answer, run_log)
        run_log.log("telegram_reply", response=response_text)
        await update.message.reply_text(response_text)
    except Exception as exc:
        log.exception("Agent failed for chat %s", chat_id)
        run_log.log("error", message=str(exc))
        error_payload = _build_response({"error": str(exc)}, run_log)
        await update.message.reply_text(error_payload)
    finally:
        _processing.discard(chat_id)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "Send me a data-analysis question. I reply with one JSON object: "
            '{"answer": ..., "log_url": "..."}'
        )


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat:
        _chat_history.pop(update.effective_chat.id, None)
    if update.message:
        await update.message.reply_text("Conversation reset.")


def create_telegram_app() -> Application:
    app = (
        Application.builder()
        .token(config.TELEGRAM_BOT_TOKEN)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_question))
    return app


telegram_app = create_telegram_app()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if config.BOT_MODE == "polling":
        await telegram_app.initialize()
        await telegram_app.start()
        await telegram_app.updater.start_polling(drop_pending_updates=True)
        log.info("Telegram bot started in polling mode")
    else:
        await telegram_app.initialize()
        await telegram_app.start()
        webhook_url = f"{config.PUBLIC_BASE_URL}{config.WEBHOOK_PATH}"
        await telegram_app.bot.set_webhook(
            url=webhook_url,
            secret_token=config.WEBHOOK_SECRET or None,
            drop_pending_updates=True,
        )
        log.info("Telegram webhook set to %s", webhook_url)

    yield

    if config.BOT_MODE == "polling":
        await telegram_app.updater.stop()
    await telegram_app.stop()
    await telegram_app.shutdown()


app = FastAPI(title="TDS Data Analyst Bot", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/runs/{run_id}.jsonl")
async def get_run_log(run_id: str) -> FileResponse:
    safe_id = re.sub(r"[^a-f0-9]", "", run_id.lower())
    if not safe_id:
        raise HTTPException(status_code=400, detail="Invalid run id")
    log_path = config.LOGS_DIR / f"{safe_id}.jsonl"
    if not log_path.exists():
        raise HTTPException(status_code=404, detail="Run log not found")
    return FileResponse(log_path, media_type="application/x-ndjson")


@app.post(config.WEBHOOK_PATH)
async def telegram_webhook(request: Request) -> dict[str, bool]:
    if config.WEBHOOK_SECRET:
        token = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if token != config.WEBHOOK_SECRET:
            raise HTTPException(status_code=403, detail="Invalid webhook secret")

    data = await request.json()
    update = Update.de_json(data, telegram_app.bot)
    await telegram_app.process_update(update)
    return {"ok": True}
