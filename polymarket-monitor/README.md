# Polymarket Position Monitor

A small, reliable program that watches your Polymarket positions 24/7 and pushes
alerts to your iPhone (via **Telegram** by default, or **Twilio SMS** if you
prefer) when conditions you define are met.

It is **read-only**: it uses only Polymarket's public APIs and your *public*
wallet address. It never asks for a private key and can never move funds or
place a trade.

---

## What it alerts you on

| Rule | Fires when… |
|------|-------------|
| `gain_pct` | a position's P/L rises to/above your % target (e.g. +25%) |
| `loss_pct` | a position's P/L falls to/below your % limit (e.g. −20%) |
| `profit_target` | cash P/L reaches a dollar target (e.g. +$100) |
| `loss_limit` | cash P/L hits a dollar loss (e.g. −$100) |
| `prob_change` | the market probability moves by N points since the last alert |
| `resolved` | a market you hold resolves |
| `volume_change` | a market's volume swings by a set % |
| `liquidity_change` | a market's liquidity swings by a set % |

Each rule has a **cooldown** so you're never spammed, and "change" rules
re-baseline after firing so the next alert needs a fresh move.

---

## Why these design choices (the short version)

* **Polling, not webhooks.** Polymarket has no way to push *your-position*
  events to you, so the only correct design is to poll the public APIs on an
  interval, diff against the last snapshot, and alert on changes.
* **No private key, ever.** The Gamma and Data APIs are fully public. Reading
  positions needs only your public address. This removes the single biggest
  security risk a tool like this could have.
* **Telegram over SMS by default.** Telegram is free, needs no carrier
  registration, and pushes to your iPhone. Twilio SMS works too and is
  included, but US SMS now requires A2P 10DLC registration (paperwork + a small
  monthly fee) and ~$0.0083/message plus ~$1.15/month for the number. SMS's one
  real edge is that it reaches you with no internet/app — so the tool supports
  running **both** at once. Flip a flag in `.env`.
* **SQLite for state.** Zero setup, single file, survives restarts, prevents
  duplicate alerts.

---

## Project plan / build phases

1. **Phase 1 — Identify & read positions.** Wire up the Data API client, list
   positions for your wallet. (Files: `polymarket.py`.)
2. **Phase 2 — State & de-duplication.** Persist snapshots and cooldowns so
   alerts don't repeat. (`state.py`.)
3. **Phase 3 — Rules engine.** Evaluate positions against your thresholds.
   (`rules.py`, fully unit-tested.)
4. **Phase 4 — Notifications.** Pluggable channels: Telegram, Twilio, console.
   (`notifiers/`.)
5. **Phase 5 — Loop & resilience.** Tie it together with retries, graceful
   shutdown, error isolation. (`main.py`.)
6. **Phase 6 — Deploy.** Run it 24/7 via systemd, Docker, or a launcher script.

---

## Folder structure

```
polymarket-monitor/
├── README.md                 ← this file
├── requirements.txt          ← Python dependencies
├── .env.example              ← copy to .env, holds secrets (gitignored)
├── config.yaml.example       ← copy to config.yaml, holds rules/thresholds
├── .gitignore
├── Dockerfile                ← container build (works on x86 and ARM/Pi)
├── docker-compose.yml        ← one-command deploy
├── run.sh                    ← Linux/macOS/Pi launcher
├── run.bat                   ← Windows launcher
├── src/
│   ├── __init__.py
│   ├── main.py               ← entry point + monitor loop
│   ├── config.py             ← loads & validates .env + config.yaml
│   ├── polymarket.py         ← read-only API client (Data + Gamma)
│   ├── state.py              ← SQLite snapshots + alert cooldowns
│   ├── rules.py              ← the alert decision logic
│   ├── logging_setup.py
│   └── notifiers/
│       ├── __init__.py
│       ├── base.py           ← Notifier interface
│       ├── telegram.py       ← recommended channel
│       ├── twilio_sms.py     ← optional SMS channel
│       └── console.py        ← always-on log channel
├── systemd/
│   └── polymarket-monitor.service
└── tests/
    └── test_rules.py         ← unit tests (no network)
```

---

## Required accounts & APIs

| Thing | Cost | Needed for |
|-------|------|-----------|
| Polymarket public wallet address | free | reading your positions |
| Gamma + Data APIs | free, no key | positions, volume, liquidity |
| Telegram bot (via @BotFather) | free | notifications (recommended) |
| Twilio account + number | ~$1.15/mo + ~$0.0083/SMS + 10DLC | SMS notifications (optional) |
| Host (Pi / VPS / Oracle free tier) | $0–$6/mo | running it 24/7 |

---

## Step-by-step setup

### 1. Get the code and install Python 3.10+
Put the folder anywhere on your machine/Pi/server.

### 2. Configure secrets
```bash
cp .env.example .env
```
Edit `.env`:
* Set `POLYMARKET_WALLET_ADDRESS` to your **public** address (the one your
  positions show under on polymarket.com — either your EOA or proxy works).

### 3. Set up Telegram (recommended, ~5 min)
1. In Telegram, open a chat with **@BotFather**, send `/newbot`, follow the
   prompts. Copy the **bot token** it gives you (`123456:ABC...`).
2. Send your new bot any message (e.g. "hi") so it's allowed to message you.
3. Visit `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser and
   find `"chat":{"id":<NUMBER>}`. That number is your **chat id**.
4. Put `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.

### 4. (Optional) Set up Twilio SMS instead of / alongside Telegram
1. Create a Twilio account, buy an SMS-capable number.
2. For US numbers, complete **A2P 10DLC** brand + campaign registration in the
   Twilio console (required, takes a little time to approve).
3. In `.env`, set `TWILIO_ENABLED=true` and fill in the four `TWILIO_*` values.
4. `pip install twilio` (already in `requirements.txt`).

### 5. Tune your rules
```bash
cp config.yaml.example config.yaml
```
Edit thresholds and remove any rules you don't want. Defaults: +25%/−20%,
±$100, 10-point probability moves, 50% volume/liquidity swings, 60s polling,
1-hour cooldown.

### 6. Run it
```bash
# Linux / macOS / Raspberry Pi
./run.sh

# Windows
run.bat
```
You should see `Polled N position(s).` in the logs. Set a low threshold
temporarily (e.g. `gain_pct: 0.1`) to confirm a test alert reaches your phone,
then set it back.

### 7. Test without touching anything live
```bash
python -m unittest tests.test_rules -v
```

---

## Deployment for 24/7 operation

### Option A — Docker (recommended, works on cloud or Pi)
```bash
mkdir -p data                 # persistent SQLite state
docker compose up -d --build  # build and run in the background
docker compose logs -f        # watch logs
docker compose down           # stop
```
`restart: unless-stopped` brings it back after crashes and host reboots.

### Option B — Linux / Raspberry Pi with systemd
```bash
./run.sh                       # once, to create the .venv and config
# edit systemd/polymarket-monitor.service to match your username/path
sudo cp systemd/polymarket-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now polymarket-monitor
journalctl -u polymarket-monitor -f   # live logs
```

### Option C — Windows
Run `run.bat` in a terminal for a quick start. To keep it running 24/7 across
reboots, either:
* run it inside **Docker Desktop** (Option A), or
* use **Task Scheduler**: create a task "At startup" that runs
  `run.bat` with "Run whether user is logged on or not".

### Free hosting tip
**Oracle Cloud Always Free** offers an ARM VM at $0/month indefinitely — ample
for this. Otherwise any ~$4–6/month VPS, or a Raspberry Pi you already own
(~$5/year electricity).

---

## Security notes

* `.env`, `config.yaml`, and `state.db` are git-ignored. Never commit them.
* No private key is used or stored. If anything ever asks for one to *monitor*,
  refuse — reading positions is public.
* The container runs as a non-root user and exposes no inbound ports (outbound
  HTTPS only).
* Rotate your Telegram bot token / Twilio auth token if you ever suspect
  exposure (both are revocable from their dashboards).

---

## Costs at a glance

* **API:** $0 (public endpoints).
* **Telegram:** $0.
* **Twilio (if used):** ~$1.15/mo number + ~$0.0083/SMS + 10DLC registration.
* **Hosting:** $0 (Oracle free tier / your own Pi) to ~$6/mo (small VPS).

For a personal monitor with a 1-hour cooldown, even on Twilio you'd realistically
spend pennies a month on messages.

---

## Extending it

Adding a channel (Discord, email, Pushover) is one new file in `notifiers/`
implementing `Notifier.send()`, plus a couple of lines in `main._build_notifiers`.
The core loop and rules don't change.
```
