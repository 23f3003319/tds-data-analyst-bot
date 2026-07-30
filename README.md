# TDS Data Analyst Telegram Bot

An LLM-powered Telegram bot that answers data-analysis questions (MOSPI, public datasets, inline data) and replies with **exactly one JSON object**:

```json
{"answer": <value>, "log_url": "https://your-host/runs/<id>.jsonl"}
```

## Architecture

```
Telegram message
    → main.py (bot handler)
    → agent/runner.py (OpenAI + tool loop)
    → agent/tools.py (fetch URL, download, execute Python/pandas)
    → logger/run_logger.py (JSONL run log)
    → JSON reply + public log URL served at /runs/{id}.jsonl
```

## Setup

1. Create a bot via [@BotFather](https://t.me/BotFather) (`/newbot`).
2. Get an [OpenAI API key](https://platform.openai.com/api-keys).
3. Copy `.env.example` to `.env` and fill in values.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Set `PUBLIC_BASE_URL=http://localhost:8000` for local runs.
If you already created your bot, also set `TELEGRAM_BOT_USERNAME` to your BotFather username without the `@` symbol.

## Test with the grading pipeline

Clone the [public grading pipeline](https://github.com/Jivraj-18/tds-p1-t2-2026-telegram-bot) and point it at your bot:

```bash
git clone https://github.com/Jivraj-18/tds-p1-t2-2026-telegram-bot.git grading-pipeline
cd grading-pipeline
pip install -r requirements.txt
```

Create `students.csv`:

```csv
email,github_url,telegram_bot_username
you@example.com,https://github.com/you/tds-data-analyst-bot,your_bot_username
```

Use `../evals/questions.json` from this repo (or copy questions into the pipeline's `evals/questions.json`). Note: grading compares the **full parsed JSON** — for local tests you may need to adjust `grade.py` to compare only the `answer` field if using `log_url: ANY`.

Run the pipeline:

```bash
python generate.py --students students.csv
python collect.py --students students.csv
python grade.py --students students.csv
```

## Deploy (Render)

1. Push this repo to **public** GitHub.
2. [Render](https://render.com) → New → Blueprint → connect repo (`render.yaml`).
3. Set secrets: `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY`, `PUBLIC_BASE_URL` (your Render URL, e.g. `https://tds-data-analyst-bot.onrender.com`).
4. Use **Starter** plan or higher so the service stays awake during grading.
5. Optional: add [UptimeRobot](https://uptimerobot.com) pinging `/health` every 5 minutes on free tiers.

Docker:

```bash
docker build -t tds-data-analyst-bot .
docker run -p 8000:8000 --env-file .env tds-data-analyst-bot
```

## Register for grading

Submit (comma-separated):

```
https://github.com/<you>/tds-data-analyst-bot, your_bot_username
```

(`your_bot_username` must end in `bot`, without `@`.)
Example: `https://github.com/yourname/tds-data-analyst-bot, dataanalystbot`

## Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | yes | From BotFather |
| `OPENAI_API_KEY` | yes | OpenAI API key |
| `PUBLIC_BASE_URL` | yes | Deployed base URL (for `log_url` and webhook) |
| `OPENAI_MODEL` | no | Default `gpt-4o-mini` |
| `BOT_MODE` | no | `polling` (default) or `webhook` |
| `MAX_AGENT_STEPS` | no | Agent tool loop limit (default 20) |

## Commands

- `/start` — usage hint
- `/reset` — clear multi-turn conversation history
