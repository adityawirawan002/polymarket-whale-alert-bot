# `polymarket-whale-alert-bot`

**100% free, zero-server Polymarket Whale, Multi-Wallet Cluster & UMA Optimistic Oracle Dispute Alert Bot** for Discord and Telegram — powered by [Sharp (`sharp.monis.dpdns.org`)](https://sharp.monis.dpdns.org/?src=alert-bot) and GitHub Actions.

- **Zero Dependencies**: Pure Python 3.10+ standard library (`urllib`, `json`, `html`, `argparse`).
- **Zero Hosting Cost**: Runs every 15 minutes inside your own GitHub repository via `.github/workflows/alert.yml`, with automatic deduplication persisted in GitHub Actions cache.
- **Direct 1-Click Execution**: Every Discord Embed and Telegram HTML card includes **`⚡ Quick Trade on Sharp (CLOB V2)`** and **`🐋 Copy Whales`** deep-links.
- **Watch Specific Wallets**: Add any Polymarket `0x...` whale addresses to `WATCH_WALLETS` to get instant mirror alerts even below your `MIN_WHALE_USD` floor.

---

## 60-Second Fork & Deploy (GitHub Actions)

1. **Fork** this repository on GitHub.
2. Open **Settings → Secrets and variables → Actions → Secrets** and add one or both destinations:
   - `DISCORD_WEBHOOK_URL` — your Discord channel webhook URL
   - `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` — from `@BotFather` + your chat/group/channel ID
3. *(Optional)* Under **Settings → Secrets and variables → Actions → Variables**, customize `MIN_WHALE_USD`, `MIN_UMA_RISK`, `WATCH_WALLETS`, or `INCLUDE_TOP_WHALES`.
4. Go to the **Actions** tab → enable workflows → click **Polymarket Whale & UMA Alerts → Run workflow** to test immediately. After that, it runs automatically every 15 minutes (`*/15 * * * *`).

---

## Local CLI Usage

```bash
# Preview live alerts without posting webhooks or saving state
DRY_RUN=1 python3 alert_bot.py

# Or pass explicit CLI flags
python3 alert_bot.py --dry-run --min-whale-usd 2500 --min-uma-risk 60 --include-whales

# Watch specific top Polymarket whales
WATCH_WALLETS="0x4bff30af91642dc7d2b19a8664378fe55c45fc26" DRY_RUN=1 python3 alert_bot.py

# Machine-readable JSON output
python3 alert_bot.py --dry-run --json
```

---

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `DISCORD_WEBHOOK_URL` | *(empty)* | Discord incoming webhook URL (rich color-coded Embeds) |
| `TELEGRAM_BOT_TOKEN` | *(empty)* | Telegram bot token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | *(empty)* | Target Telegram user, group, or channel ID |
| `MIN_WHALE_USD` | `5000` | Minimum USD notional for whale prints & multi-wallet clusters |
| `MIN_UMA_RISK` | `60` | Minimum UMA `disputeScore` (`0–100`) to trigger dispute alerts |
| `WATCH_WALLETS` | *(empty)* | Comma-separated `0x...` wallets to mirror (bypasses `MIN_WHALE_USD`) |
| `INCLUDE_TOP_WHALES` | `0` | Set to `1` to also emit a daily digest of top 3 weekly leaderboard whales |
| `STATE_FILE` | `.alert_state.json` | JSON file storing seen alert IDs so alerts never duplicate |
| `MAX_ALERTS_PER_RUN` | `12` | Cap alerts per run to respect Discord/Telegram rate limits |
| `DRY_RUN` | `0` | Set to `1` to preview alerts in stdout without sending webhooks |
| `SHARP_API_BASE` | `https://sharp.monis.dpdns.org` | Sharp API base URL |

---

## Sample Alert Preview

**Discord Embed / Telegram HTML Card:**

```text
⚖️ UMA Oracle Dispute: Will Satoshi move any Bitcoin in 2026?

• Status: DISPUTED (15 rounds)
• UMA Risk Score: 85/100
• YES / NO: 1.4¢ / 98.7¢
• Challenge Spread: 1.4%
• Volume: $23.97M
• Flags: ACTIVE_DISPUTE, MULTI_ROUND_DISPUTE, HIGH_VOLUME

⚡ Quick Trade on Sharp (CLOB V2)  |  🐋 Copy Whales
```

---

## Live RSS 2.0 & JSON Feed 1.1 Alternative

Need zero-setup polling without configuring Discord or Telegram webhooks? Subscribe any RSS reader, agent loop, or automation workflow directly to **Sharp v2.4.0** live syndication feeds (whales, UMA OracleWatch disputes, and **89 live Polymarket Perps** at [`sharp.monis.dpdns.org/perps`](https://sharp.monis.dpdns.org/perps)):

- **RSS 2.0:** [`https://sharp.monis.dpdns.org/feed.xml`](https://sharp.monis.dpdns.org/feed.xml)
- **JSON Feed 1.1:** [`https://sharp.monis.dpdns.org/feed.json`](https://sharp.monis.dpdns.org/feed.json)

---

## Transparent Builder Fee Disclosure

Links inside alerts route to [Sharp (`sharp.monis.dpdns.org`)](https://sharp.monis.dpdns.org/?src=alert-bot), a **100% non-custodial** Polymarket CLOB V2 terminal where your wallet signs EIP-712 orders locally (zero custody, zero KYC). Orders routed through Sharp's active Polymarket CLOB V2 Builder Code carry a transparent protocol builder fee of **`15 bps` taker / `5 bps` maker**. Running this alert bot and reading live signals/disputes is completely free.

---

## Testing

```bash
python3 -m unittest discover -s tests -v
```

---

## Sharp Polymarket Ecosystem

### 1-Click Live Non-Custodial Terminals
- **Sharp Polymarket CLOB V2, Copy Whales & 89 Perps:** [`https://sharp.monis.dpdns.org/`](https://sharp.monis.dpdns.org/?src=alert-bot) · [`/perps`](https://sharp.monis.dpdns.org/perps)
- **Solana Rug-Shield Swap & Top-50 Safety Terminal:** [`https://swap.monis.dpdns.org/`](https://swap.monis.dpdns.org/)
- **AgentRoute 59-Chain Cross-Chain Bridge & DEX Router:** [`https://route.monis.dpdns.org/`](https://route.monis.dpdns.org/)

### Companion CLI, MCP & Widget Packages
- **Polymarket Whale & UMA CLI:** `npx @moni73/sharp-poly-cli@1.4.2`
- **Solana Rug-Shield MCP Server:** `npx @moni73/solana-rug-swap-mcp@1.0.2`
- **DeFi Agent Toolkit:** `npx @moni73/defi-agent-tools@1.3.1`
- **59-Chain Embeddable Swap Widget & CLI:** `npx @moni73/swap-widget@1.1.0` (built-in `--preset polymarket-base` for 1-click Polygon USDC funding)
- **Local Copy-Trading Bot:** [adityawirawan002/polymarket-copy-trading-bot](https://github.com/adityawirawan002/polymarket-copy-trading-bot)
- **Official MCP Registry Server:** `io.github.adityawirawan002/sharp-polymarket` (`https://sharp.monis.dpdns.org/mcp`)

### Live Feeds & Hugging Face Open Datasets
- **Live RSS 2.0 & JSON Feed 1.1:** [`/feed.xml`](https://sharp.monis.dpdns.org/feed.xml) · [`/feed.json`](https://sharp.monis.dpdns.org/feed.json)
- **Polymarket Whale, UMA & Perps Snapshot:** [`Moni73/polymarket-whale-uma-perps-snapshot`](https://huggingface.co/datasets/Moni73/polymarket-whale-uma-perps-snapshot)
- **Solana Rug-Safety & DeFi Funding Snapshot:** [`Moni73/solana-rug-safety-and-defi-funding-snapshot`](https://huggingface.co/datasets/Moni73/solana-rug-safety-and-defi-funding-snapshot)
- **Hugging Face Whale Space:** [Moni73/polymarket-whale-radar](https://huggingface.co/spaces/Moni73/polymarket-whale-radar)
