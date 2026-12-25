#!/usr/bin/env python3
"""Zero-dependency Polymarket Whale, Cluster & UMA Dispute Alert Bot.

Fetches live intelligence from Sharp (https://sharp.monis.dpdns.org):
  - GET /api/signals             (whale prints & multi-wallet clusters)
  - GET /api/disputes            (UMA Optimistic Oracle disputes)
  - GET /api/leaderboard/whales  (top weekly Polymarket whales)

Delivers rich Discord Embeds and/or Telegram HTML cards with 1-click
Quick Trade on Sharp (CLOB V2) and Copy Whales links.
Runs locally via CLI or 100% free via GitHub Actions (.github/workflows/alert.yml).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_API_BASE = "https://sharp.monis.dpdns.org"
DEFAULT_MIN_WHALE_USD = 5000.0
DEFAULT_MIN_UMA_RISK = 60
DEFAULT_STATE_FILE = ".alert_state.json"
DEFAULT_MAX_ALERTS = 12
MAX_SEEN_IDS = 1000
USER_AGENT = "polymarket-whale-alert-bot/1.0 (+https://github.com/adityawirawan002/polymarket-whale-alert-bot)"
EVM_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
MASKED_ADDR_RE = re.compile(r"^(0x[a-fA-F0-9]{4})(?:\.{2,3}|…|\*)([a-fA-F0-9]{4})$")


@dataclass
class BotConfig:
    api_base: str = DEFAULT_API_BASE
    min_whale_usd: float = DEFAULT_MIN_WHALE_USD
    min_uma_risk: int = DEFAULT_MIN_UMA_RISK
    watch_wallets: list[str] = field(default_factory=list)
    state_file: str = DEFAULT_STATE_FILE
    discord_webhook_url: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    dry_run: bool = False
    include_top_whales: bool = False
    max_alerts_per_run: int = DEFAULT_MAX_ALERTS
    timeout_seconds: float = 20.0

    @classmethod
    def from_env(cls) -> "BotConfig":
        def _float(key: str, default: float) -> float:
            raw = os.environ.get(key, "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError:
                return default

        def _int(key: str, default: int) -> int:
            raw = os.environ.get(key, "").strip()
            if not raw:
                return default
            try:
                return int(float(raw))
            except ValueError:
                return default

        def _bool(key: str, default: bool = False) -> bool:
            raw = os.environ.get(key, "").strip().lower()
            if not raw:
                return default
            return raw in ("1", "true", "yes", "on")

        wallets = parse_watch_wallets(os.environ.get("WATCH_WALLETS", ""))
        return cls(
            api_base=os.environ.get("SHARP_API_BASE", DEFAULT_API_BASE).strip().rstrip("/") or DEFAULT_API_BASE,
            min_whale_usd=_float("MIN_WHALE_USD", DEFAULT_MIN_WHALE_USD),
            min_uma_risk=_int("MIN_UMA_RISK", DEFAULT_MIN_UMA_RISK),
            watch_wallets=wallets,
            state_file=os.environ.get("STATE_FILE", DEFAULT_STATE_FILE).strip() or DEFAULT_STATE_FILE,
            discord_webhook_url=os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
            dry_run=_bool("DRY_RUN", False),
            include_top_whales=_bool("INCLUDE_TOP_WHALES", False),
            max_alerts_per_run=max(1, _int("MAX_ALERTS_PER_RUN", DEFAULT_MAX_ALERTS)),
            timeout_seconds=max(5.0, _float("HTTP_TIMEOUT_SECONDS", 20.0)),
        )


@dataclass
class AlertItem:
    alert_id: str
    category: str  # "whale" | "cluster" | "uma" | "watched_wallet" | "leaderboard"
    title: str
    summary: str
    slug: str = ""
    wallet: str = ""
    severity: str = "info"  # "info" | "high" | "critical"
    metrics: dict[str, str] = field(default_factory=dict)
    quick_trade_url: str = ""
    copy_whales_url: str = ""
    watched_match: str = ""


def parse_watch_wallets(raw: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[\s,;]+", raw or ""):
        addr = part.strip().lower()
        if addr and EVM_ADDR_RE.match(addr) and addr not in seen:
            seen.add(addr)
            out.append(addr)
    return out


def build_quick_trade_url(slug: str, api_base: str = DEFAULT_API_BASE) -> str:
    base = api_base.rstrip("/")
    if slug:
        return f"{base}/?slug={urllib.parse.quote(slug, safe='')}&src=alert-bot"
    return f"{base}/?src=alert-bot"


def build_copy_whales_url(wallet: str = "", api_base: str = DEFAULT_API_BASE) -> str:
    base = api_base.rstrip("/")
    if wallet and EVM_ADDR_RE.match(wallet):
        return f"{base}/?tab=copy&wallet={urllib.parse.quote(wallet, safe='')}&src=alert-bot"
    return f"{base}/?tab=copy&src=alert-bot"


def fmt_usd(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "$0"
    sign = "-" if num < 0 else ""
    n = abs(num)
    if n >= 1_000_000:
        return f"{sign}${n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{sign}${n:,.0f}"
    return f"{sign}${n:,.2f}"


def fmt_cents(price: Any) -> str:
    try:
        p = float(price)
    except (TypeError, ValueError):
        return "—"
    return f"{p * 100:.1f}¢"


def short_wallet(addr: str) -> str:
    if addr and EVM_ADDR_RE.match(addr):
        return f"{addr[:6]}…{addr[-4:]}"
    return addr or "masked"


def match_watched_wallet(watch_wallets: list[str], *candidates: Any) -> str:
    """Match watched 0x addresses against full addresses, signal IDs, or masked 0x1234…abcd values."""
    if not watch_wallets:
        return ""
    for cand in candidates:
        if not cand:
            continue
        text = str(cand).strip()
        low = text.lower()
        for w in watch_wallets:
            if w == low or w in low:
                return w
        m = MASKED_ADDR_RE.match(text)
        if m:
            prefix = m.group(1).lower()
            suffix = m.group(2).lower()
            for w in watch_wallets:
                if w.startswith(prefix) and w.endswith(suffix):
                    return w
    return ""


def load_state(path: str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {"seen": [], "updated_at": None}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("seen"), list):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"seen": [], "updated_at": None}


def save_state(path: str, seen_order: list[str]) -> None:
    trimmed = seen_order[-MAX_SEEN_IDS:]
    payload = {
        "seen": trimmed,
        "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    p = Path(path)
    if p.parent and str(p.parent) not in ("", "."):
        p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def http_get_json(url: str, timeout: float = 20.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from {url}")
    return data


def http_post_json(url: str, payload: dict[str, Any], timeout: float = 20.0) -> tuple[int, str]:
    encoded = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", errors="replace")


def fetch_sharp_feeds(config: BotConfig) -> dict[str, Any]:
    base = config.api_base.rstrip("/")
    feeds: dict[str, Any] = {"signals": {}, "disputes": {}, "whales": {}, "errors": []}
    endpoints = [
        ("signals", f"{base}/api/signals"),
        ("disputes", f"{base}/api/disputes"),
        ("whales", f"{base}/api/leaderboard/whales?limit=15"),
    ]
    for key, url in endpoints:
        try:
            feeds[key] = http_get_json(url, timeout=config.timeout_seconds)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            feeds["errors"].append(f"{key}: {exc}")
    return feeds


def evaluate_alerts(
    signals_payload: dict[str, Any],
    disputes_payload: dict[str, Any],
    whales_payload: dict[str, Any],
    config: BotConfig,
    seen_ids: set[str],
) -> list[AlertItem]:
    """Filter live Sharp feeds into deduplicated AlertItem objects."""
    alerts: list[AlertItem] = []
    base = config.api_base.rstrip("/")

    # 1. Whale prints & multi-wallet convergence clusters
    for sig in signals_payload.get("signals") or []:
        if not isinstance(sig, dict):
            continue
        sig_id = str(sig.get("id") or "").strip()
        if not sig_id:
            continue
        alert_key = f"signal:{sig_id}"
        if alert_key in seen_ids:
            continue

        notional = float(sig.get("notionalUsd") or 0.0)
        kind = str(sig.get("kind") or "trade").lower()
        watched = match_watched_wallet(
            config.watch_wallets,
            sig.get("wallet"),
            sig.get("walletMasked"),
            sig_id,
        )
        if not watched and notional < config.min_whale_usd:
            continue

        slug = str(sig.get("slug") or (sig.get("market") or {}).get("slug") or "").strip()
        question = str(sig.get("question") or (sig.get("market") or {}).get("question") or slug or "Polymarket Market").strip()
        side = str(sig.get("side") or "BUY").upper()
        outcome = str(sig.get("outcome") or "YES").strip()
        price = fmt_cents(sig.get("price"))
        liq = fmt_usd(sig.get("liquidityUsd") or (sig.get("market") or {}).get("liquidityUsd"))
        sharp_score = sig.get("sharpScore")
        wallet_count = int(sig.get("walletCount") or 1)

        if watched:
            category = "watched_wallet"
            prefix = "🎯 Watched Whale Print"
            severity = "critical"
        elif kind == "cluster":
            category = "cluster"
            prefix = f"🧲 Whale Cluster ({wallet_count} wallets)"
            severity = "high" if notional >= config.min_whale_usd * 2 else "info"
        else:
            category = "whale"
            prefix = "🐋 Whale Print"
            severity = "high" if notional >= config.min_whale_usd * 2 else "info"

        wallet_display = short_wallet(watched) if watched else str(sig.get("walletMasked") or sig.get("wallet") or f"{wallet_count} wallets")
        metrics = {
            "Action": f"{side} {outcome} @ {price}",
            "Notional": fmt_usd(notional),
            "Sharp Score": f"{sharp_score}/100" if sharp_score is not None else "—",
            "Liquidity": liq,
            "Wallet": wallet_display,
        }
        alerts.append(
            AlertItem(
                alert_id=alert_key,
                category=category,
                title=f"{prefix}: {question}",
                summary=f"{side} {outcome} for {fmt_usd(notional)} @ {price} (Sharp {sharp_score}/100, Liq {liq})",
                slug=slug,
                wallet=watched,
                severity=severity,
                metrics=metrics,
                quick_trade_url=build_quick_trade_url(slug, base),
                copy_whales_url=build_copy_whales_url(watched, base),
                watched_match=watched,
            )
        )

    # 2. UMA Optimistic Oracle disputes
    for disp in disputes_payload.get("opportunities") or []:
        if not isinstance(disp, dict):
            continue
        disp_id = str(disp.get("id") or disp.get("slug") or "").strip()
        if not disp_id:
            continue
        dispute_score = int(float(disp.get("disputeScore") or 0))
        if dispute_score < config.min_uma_risk:
            continue
        rounds = int(disp.get("disputeRounds") or 0)
        status = str(disp.get("status") or disp.get("umaResolutionStatus") or "proposed").lower()
        # Include rounds & status in dedup key so an escalation re-alerts once
        alert_key = f"uma:{disp_id}:{status}:r{rounds}"
        if alert_key in seen_ids:
            continue

        slug = str(disp.get("slug") or "").strip()
        question = str(disp.get("question") or slug or "UMA Market").strip()
        spread_pct = disp.get("challengeSpreadPct")
        spread_str = f"{float(spread_pct):.1f}%" if spread_pct is not None else "—"
        vol_str = fmt_usd(disp.get("volumeUsd"))
        flags = ", ".join(disp.get("flags") or []) or status.upper()
        severity = "critical" if status == "disputed" or dispute_score >= 80 else "high"

        metrics = {
            "Status": f"{status.upper()} ({rounds} rounds)",
            "UMA Risk Score": f"{dispute_score}/100",
            "YES / NO": f"{fmt_cents(disp.get('yesPrice'))} / {fmt_cents(disp.get('noPrice'))}",
            "Challenge Spread": spread_str,
            "Volume": vol_str,
            "Flags": flags,
        }
        alerts.append(
            AlertItem(
                alert_id=alert_key,
                category="uma",
                title=f"⚖️ UMA Oracle Dispute: {question}",
                summary=f"{status.upper()} ({rounds} rounds) · Risk {dispute_score}/100 · Spread {spread_str} · Vol {vol_str}",
                slug=slug,
                severity=severity,
                metrics=metrics,
                quick_trade_url=build_quick_trade_url(slug, base),
                copy_whales_url=build_copy_whales_url("", base),
            )
        )

    # 3. Leaderboard whales (always check WATCH_WALLETS; optionally include top 3 weekly whales)
    for whale in whales_payload.get("whales") or []:
        if not isinstance(whale, dict):
            continue
        addr = str(whale.get("address") or "").strip().lower()
        rank = int(whale.get("rank") or 0)
        watched = match_watched_wallet(config.watch_wallets, addr)
        is_top_digest = config.include_top_whales and 1 <= rank <= 3
        if not watched and not is_top_digest:
            continue

        day_bucket = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        alert_key = f"whale-lb:{addr or rank}:r{rank}:{day_bucket}"
        if alert_key in seen_ids:
            continue

        name = str(whale.get("name") or short_wallet(addr)).strip()
        pnl = fmt_usd(whale.get("pnlUsd"))
        vol = fmt_usd(whale.get("volumeUsd"))
        copy_url = build_copy_whales_url(addr, base)
        prefix = "🎯 Watched Whale on Weekly Leaderboard" if watched else f"🏆 Top #{rank} Weekly Polymarket Whale"
        metrics = {
            "Trader": f"{name} ({short_wallet(addr)})",
            "Weekly Rank": f"#{rank}",
            "Weekly PnL": pnl,
            "Weekly Volume": vol,
        }
        alerts.append(
            AlertItem(
                alert_id=alert_key,
                category="watched_wallet" if watched else "leaderboard",
                title=f"{prefix}: {name}",
                summary=f"Rank #{rank} · Weekly PnL {pnl} on {vol} volume",
                wallet=addr,
                severity="high" if watched else "info",
                metrics=metrics,
                quick_trade_url=build_quick_trade_url("", base),
                copy_whales_url=copy_url,
                watched_match=watched,
            )
        )

    # Prioritize watched wallets & critical alerts first
    priority = {"watched_wallet": 0, "uma": 1, "cluster": 2, "whale": 3, "leaderboard": 4}
    alerts.sort(key=lambda a: (priority.get(a.category, 9), 0 if a.severity == "critical" else 1))
    return alerts[: config.max_alerts_per_run]


def format_discord_embed(alert: AlertItem) -> dict[str, Any]:
    color_map = {
        "watched_wallet": 0x818CF8,  # indigo
        "uma": 0xEF4444 if alert.severity == "critical" else 0xF59E0B,  # red / amber
        "cluster": 0x38BDF8,  # cyan
        "whale": 0x10B981,  # emerald
        "leaderboard": 0x34D399,  # green
    }
    fields = [
        {"name": k, "value": str(v), "inline": True}
        for k, v in alert.metrics.items()
    ]
    links = (
        f"[⚡ Quick Trade on Sharp (CLOB V2)]({alert.quick_trade_url})  ·  "
        f"[🐋 Copy Whales]({alert.copy_whales_url})"
    )
    fields.append({"name": "Execute (Non-Custodial CLOB V2)", "value": links, "inline": False})
    return {
        "title": alert.title[:256],
        "url": alert.quick_trade_url if alert.slug else alert.copy_whales_url,
        "description": alert.summary[:2000],
        "color": color_map.get(alert.category, 0x10B981),
        "fields": fields,
        "footer": {"text": "Sharp Polymarket Alert Bot · sharp.monis.dpdns.org · Non-custodial CLOB V2"},
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def format_discord_payload(alerts: list[AlertItem]) -> dict[str, Any]:
    return {
        "username": "Sharp Polymarket Alerts",
        "embeds": [format_discord_embed(a) for a in alerts[:10]],
    }


def format_telegram_html(alert: AlertItem) -> str:
    lines = [f"<b>{html.escape(alert.title)}</b>", ""]
    for k, v in alert.metrics.items():
        lines.append(f"• <b>{html.escape(k)}:</b> <code>{html.escape(str(v))}</code>")
    lines.append("")
    qt = html.escape(alert.quick_trade_url, quote=True)
    cw = html.escape(alert.copy_whales_url, quote=True)
    lines.append(
        f'<a href="{qt}">⚡ Quick Trade on Sharp (CLOB V2)</a>  |  '
        f'<a href="{cw}">🐋 Copy Whales</a>'
    )
    return "\n".join(lines)


def deliver_alerts(alerts: list[AlertItem], config: BotConfig) -> dict[str, Any]:
    report: dict[str, Any] = {"discord_sent": 0, "telegram_sent": 0, "errors": []}
    if not alerts or config.dry_run:
        return report

    if config.discord_webhook_url:
        # Discord accepts up to 10 embeds per webhook POST
        for i in range(0, len(alerts), 10):
            chunk = alerts[i : i + 10]
            try:
                http_post_json(
                    config.discord_webhook_url,
                    format_discord_payload(chunk),
                    timeout=config.timeout_seconds,
                )
                report["discord_sent"] += len(chunk)
                if i + 10 < len(alerts):
                    time.sleep(0.5)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
                report["errors"].append(f"discord: {exc}")

    if config.telegram_bot_token and config.telegram_chat_id:
        tg_url = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
        for idx, alert in enumerate(alerts):
            body = {
                "chat_id": config.telegram_chat_id,
                "text": format_telegram_html(alert),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            try:
                http_post_json(tg_url, body, timeout=config.timeout_seconds)
                report["telegram_sent"] += 1
                if idx + 1 < len(alerts):
                    time.sleep(0.35)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
                report["errors"].append(f"telegram: {exc}")

    return report


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Free zero-server Polymarket Whale, Cluster & UMA Dispute Alert Bot (Discord & Telegram)."
    )
    p.add_argument("--dry-run", action="store_true", help="Fetch live feeds and print alerts without sending webhooks or mutating state.")
    p.add_argument("--min-whale-usd", type=float, default=None, help=f"Minimum whale/cluster USD notional (default: {DEFAULT_MIN_WHALE_USD:g}).")
    p.add_argument("--min-uma-risk", type=int, default=None, help=f"Minimum UMA disputeScore 0-100 (default: {DEFAULT_MIN_UMA_RISK}).")
    p.add_argument("--watch-wallets", type=str, default=None, help="Comma-separated 0x wallets to mirror/alert.")
    p.add_argument("--state-file", type=str, default=None, help=f"Dedup state JSON path (default: {DEFAULT_STATE_FILE}).")
    p.add_argument("--include-whales", action="store_true", help="Also emit daily alerts for top 3 weekly leaderboard whales.")
    p.add_argument("--max-alerts", type=int, default=None, help=f"Maximum alerts per run (default: {DEFAULT_MAX_ALERTS}).")
    p.add_argument("--json", action="store_true", dest="as_json", help="Print machine-readable JSON summary.")
    return p


def run_bot(config: BotConfig, as_json: bool = False) -> int:
    state = load_state(config.state_file)
    seen_list: list[str] = [str(x) for x in state.get("seen", []) if isinstance(x, str)]
    seen_set = set(seen_list)

    feeds = fetch_sharp_feeds(config)
    alerts = evaluate_alerts(
        feeds.get("signals", {}),
        feeds.get("disputes", {}),
        feeds.get("whales", {}),
        config,
        seen_set,
    )
    delivery = deliver_alerts(alerts, config)

    has_sink = bool(config.discord_webhook_url or (config.telegram_bot_token and config.telegram_chat_id))
    should_save = (not config.dry_run) and bool(alerts) and (not delivery["errors"] or delivery["discord_sent"] > 0 or delivery["telegram_sent"] > 0 or not has_sink)
    if should_save:
        for a in alerts:
            if a.alert_id not in seen_set:
                seen_set.add(a.alert_id)
                seen_list.append(a.alert_id)
        save_state(config.state_file, seen_list)

    summary = {
        "ok": len(feeds["errors"]) < 3 and len(delivery["errors"]) == 0,
        "dry_run": config.dry_run,
        "api_base": config.api_base,
        "filters": {
            "min_whale_usd": config.min_whale_usd,
            "min_uma_risk": config.min_uma_risk,
            "watch_wallets": config.watch_wallets,
            "include_top_whales": config.include_top_whales,
        },
        "counts": {
            "signals_fetched": len(feeds.get("signals", {}).get("signals") or []),
            "disputes_fetched": len(feeds.get("disputes", {}).get("opportunities") or []),
            "whales_fetched": len(feeds.get("whales", {}).get("whales") or []),
            "alerts_triggered": len(alerts),
        },
        "delivery": delivery,
        "feed_errors": feeds["errors"],
        "alerts": [
            {
                "id": a.alert_id,
                "category": a.category,
                "title": a.title,
                "summary": a.summary,
                "quick_trade_url": a.quick_trade_url,
                "copy_whales_url": a.copy_whales_url,
            }
            for a in alerts
        ],
    }

    if as_json:
        print(json.dumps(summary, indent=2))
    else:
        mode = "DRY_RUN" if config.dry_run else "LIVE"
        print(
            f"[sharp-alert-bot:{mode}] fetched signals={summary['counts']['signals_fetched']} "
            f"disputes={summary['counts']['disputes_fetched']} whales={summary['counts']['whales_fetched']} "
            f"-> triggered={len(alerts)}"
        )
        for idx, a in enumerate(alerts, 1):
            print(f"  {idx}. [{a.category.upper()}] {a.title}")
            print(f"     {a.summary}")
            print(f"     Quick Trade: {a.quick_trade_url}")
            print(f"     Copy Whales: {a.copy_whales_url}")
        if config.dry_run and alerts:
            print("\n--- Sample Telegram HTML Card ---")
            print(format_telegram_html(alerts[0]))
        if not config.dry_run and not has_sink and alerts:
            print("[note] No DISCORD_WEBHOOK_URL or TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID configured; state updated locally.")
        if feeds["errors"]:
            print(f"[warn] feed errors: {feeds['errors']}", file=sys.stderr)
        if delivery["errors"]:
            print(f"[error] delivery errors: {delivery['errors']}", file=sys.stderr)

    return 0 if summary["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    cfg = BotConfig.from_env()
    if args.dry_run:
        cfg.dry_run = True
    if args.min_whale_usd is not None:
        cfg.min_whale_usd = args.min_whale_usd
    if args.min_uma_risk is not None:
        cfg.min_uma_risk = args.min_uma_risk
    if args.watch_wallets is not None:
        cfg.watch_wallets = parse_watch_wallets(args.watch_wallets)
    if args.state_file is not None:
        cfg.state_file = args.state_file
    if args.include_whales:
        cfg.include_top_whales = True
    if args.max_alerts is not None:
        cfg.max_alerts_per_run = max(1, args.max_alerts)
    return run_bot(cfg, as_json=args.as_json)


if __name__ == "__main__":
    raise SystemExit(main())
