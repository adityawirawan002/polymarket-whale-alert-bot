"""Unit and live-smoke tests for polymarket-whale-alert-bot."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import alert_bot

SAMPLE_SIGNALS = {
    "ok": True,
    "signals": [
        {
            "id": "trade:0xabc:Spurs:BUY:0x958bdb8aa30b8e5bd1fe4ee071f309c84e97f826:1798224887:8500",
            "kind": "trade",
            "question": "Spurs vs. Knicks <Christmas Day>",
            "slug": "nba-sas-nyk-2026-12-25",
            "outcome": "Spurs",
            "side": "BUY",
            "price": 0.71,
            "notionalUsd": 6250.5,
            "liquidityUsd": 242318.89,
            "wallet": "0x958b…f826",
            "walletMasked": "0x958b…f826",
            "walletCount": 1,
            "sharpScore": 64,
        },
        {
            "id": "cluster:0x01b1:Knicks:BUY:1798224883",
            "kind": "cluster",
            "question": "Spread: Spurs (-5.5)",
            "slug": "nba-sas-nyk-2026-12-25-spread-away-5pt5",
            "outcome": "Knicks",
            "side": "BUY",
            "price": 0.5311,
            "notionalUsd": 2495.25,
            "liquidityUsd": 53596.91,
            "walletCount": 3,
            "sharpScore": 45,
        },
        {
            "id": "trade:0xdef:BTC:YES:0x4bff30af91642dc7d2b19a8664378fe55c45fc26:1798224900:1200",
            "kind": "trade",
            "question": "Bitcoin above $120k in Jan 2027?",
            "slug": "btc-above-120k-jan-2027",
            "outcome": "Yes",
            "side": "BUY",
            "price": 0.42,
            "notionalUsd": 1200.0,
            "liquidityUsd": 88000.0,
            "wallet": "0x4bff…fc26",
            "walletMasked": "0x4bff…fc26",
            "walletCount": 1,
            "sharpScore": 31,
        },
    ],
}

SAMPLE_DISPUTES = {
    "ok": True,
    "opportunities": [
        {
            "id": "1144471",
            "slug": "will-satoshi-move-any-bitcoin-in-2026",
            "question": "Will Satoshi move any Bitcoin in 2026?",
            "status": "disputed",
            "disputeRounds": 15,
            "yesPrice": 0.0135,
            "noPrice": 0.9865,
            "challengeSpreadPct": 1.35,
            "disputeScore": 85,
            "volumeUsd": 23969150.55,
            "flags": ["ACTIVE_DISPUTE", "MULTI_ROUND_DISPUTE"],
        },
        {
            "id": "2222222",
            "slug": "low-risk-proposal",
            "question": "Low risk proposed market",
            "status": "proposed",
            "disputeRounds": 0,
            "yesPrice": 0.99,
            "noPrice": 0.01,
            "challengeSpreadPct": 0.2,
            "disputeScore": 35,
            "volumeUsd": 5000.0,
            "flags": ["PROPOSED"],
        },
    ],
}

SAMPLE_WHALES = {
    "ok": True,
    "whales": [
        {
            "rank": 1,
            "address": "0x4bff30af91642dc7d2b19a8664378fe55c45fc26",
            "shortAddress": "0x4bff…fc26",
            "name": "Sassy-Bucket",
            "pnlUsd": 2063635.99,
            "volumeUsd": 14178183.25,
        }
    ],
}


class TestAlertBotOffline(unittest.TestCase):
    def test_thresholds_filter_signals_and_uma(self) -> None:
        cfg = alert_bot.BotConfig(min_whale_usd=5000.0, min_uma_risk=60)
        alerts = alert_bot.evaluate_alerts(SAMPLE_SIGNALS, SAMPLE_DISPUTES, SAMPLE_WHALES, cfg, set())
        ids = {a.alert_id for a in alerts}
        self.assertEqual(len(alerts), 2)
        self.assertIn("signal:trade:0xabc:Spurs:BUY:0x958bdb8aa30b8e5bd1fe4ee071f309c84e97f826:1798224887:8500", ids)
        self.assertIn("uma:1144471:disputed:r15", ids)

    def test_dedup_prevents_repeat_alerts_and_state_roundtrip(self) -> None:
        cfg = alert_bot.BotConfig(min_whale_usd=5000.0, min_uma_risk=60)
        first = alert_bot.evaluate_alerts(SAMPLE_SIGNALS, SAMPLE_DISPUTES, SAMPLE_WHALES, cfg, set())
        self.assertEqual(len(first), 2)

        with tempfile.TemporaryDirectory() as tmp:
            state_path = str(Path(tmp) / "state.json")
            alert_bot.save_state(state_path, [a.alert_id for a in first])
            loaded = alert_bot.load_state(state_path)
            second = alert_bot.evaluate_alerts(
                SAMPLE_SIGNALS, SAMPLE_DISPUTES, SAMPLE_WHALES, cfg, set(loaded["seen"])
            )
            self.assertEqual(second, [])

    def test_watch_wallets_match_masked_signal_and_leaderboard(self) -> None:
        watched = "0x4bff30af91642dc7d2b19a8664378fe55c45fc26"
        cfg = alert_bot.BotConfig(
            min_whale_usd=10000.0,
            min_uma_risk=95,
            watch_wallets=[watched],
        )
        alerts = alert_bot.evaluate_alerts(SAMPLE_SIGNALS, SAMPLE_DISPUTES, SAMPLE_WHALES, cfg, set())
        # Matches the $1,200 trade despite MIN_WHALE_USD=10000 AND matches leaderboard whale
        self.assertEqual(len(alerts), 2)
        self.assertTrue(all(a.category == "watched_wallet" for a in alerts))
        self.assertTrue(all(a.watched_match == watched for a in alerts))
        self.assertTrue(any(f"wallet={watched}&src=alert-bot" in a.copy_whales_url for a in alerts))

    def test_masked_wallet_matching_helper(self) -> None:
        w = "0x958bdb8aa30b8e5bd1fe4ee071f309c84e97f826"
        self.assertEqual(alert_bot.match_watched_wallet([w], "0x958b…f826"), w)
        self.assertEqual(alert_bot.match_watched_wallet([w], "0x958b...f826"), w)
        self.assertEqual(alert_bot.match_watched_wallet([w], "0x1111…2222"), "")

    def test_discord_embed_and_telegram_html_formatting(self) -> None:
        cfg = alert_bot.BotConfig(min_whale_usd=5000.0, min_uma_risk=60)
        alerts = alert_bot.evaluate_alerts(SAMPLE_SIGNALS, SAMPLE_DISPUTES, SAMPLE_WHALES, cfg, set())
        whale_alert = next(a for a in alerts if a.category == "whale")

        payload = alert_bot.format_discord_payload([whale_alert])
        self.assertEqual(len(payload["embeds"]), 1)
        embed = payload["embeds"][0]
        self.assertIn("Spurs vs. Knicks", embed["title"])
        self.assertEqual(
            embed["url"],
            "https://sharp.monis.dpdns.org/?slug=nba-sas-nyk-2026-12-25&src=alert-bot",
        )
        exec_field = embed["fields"][-1]["value"]
        self.assertIn("⚡ Quick Trade on Sharp (CLOB V2)", exec_field)
        self.assertIn("?slug=nba-sas-nyk-2026-12-25&src=alert-bot", exec_field)
        self.assertIn("?tab=copy&src=alert-bot", exec_field)

        tg_html = alert_bot.format_telegram_html(whale_alert)
        self.assertIn("&lt;Christmas Day&gt;", tg_html)
        self.assertIn("⚡ Quick Trade on Sharp (CLOB V2)", tg_html)
        self.assertIn("🐋 Copy Whales", tg_html)
        self.assertIn("https://sharp.monis.dpdns.org/?slug=nba-sas-nyk-2026-12-25&amp;src=alert-bot", tg_html)

    def test_env_config_parsing(self) -> None:
        old = {k: os.environ.get(k) for k in ("MIN_WHALE_USD", "MIN_UMA_RISK", "WATCH_WALLETS", "DRY_RUN")}
        try:
            os.environ["MIN_WHALE_USD"] = "12500"
            os.environ["MIN_UMA_RISK"] = "75"
            os.environ["WATCH_WALLETS"] = "0x4bff30af91642dc7d2b19a8664378fe55c45fc26, invalid_wallet"
            os.environ["DRY_RUN"] = "1"
            cfg = alert_bot.BotConfig.from_env()
            self.assertEqual(cfg.min_whale_usd, 12500.0)
            self.assertEqual(cfg.min_uma_risk, 75)
            self.assertEqual(cfg.watch_wallets, ["0x4bff30af91642dc7d2b19a8664378fe55c45fc26"])
            self.assertTrue(cfg.dry_run)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class TestAlertBotLiveSmoke(unittest.TestCase):
    def test_live_dry_run_against_sharp(self) -> None:
        if os.environ.get("SKIP_LIVE_TESTS") == "1":
            self.skipTest("SKIP_LIVE_TESTS=1")
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            state_path = str(Path(tmp) / "live_state.json")
            with redirect_stdout(buf):
                rc = alert_bot.main(["--dry-run", "--json", "--state-file", state_path])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertTrue(out["ok"])
            self.assertTrue(out["dry_run"])
            self.assertGreater(out["counts"]["disputes_fetched"], 0)
            self.assertGreater(out["counts"]["whales_fetched"], 0)
            self.assertFalse(Path(state_path).exists())


if __name__ == "__main__":
    unittest.main()
