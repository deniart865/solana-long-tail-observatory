#!/usr/bin/env python3
"""Solana Long Tail Observatory — data pipeline.

Answers one question with CoinGecko data: is Solana's long tail alive?

Modules
-------
1. Breadth Index  — share of Solana-ecosystem tokens (CoinGecko category
   `solana-ecosystem`, top 250 by market cap, stablecoins excluded) that are
   positive over 24h / 7d / 30d, plus median returns and advance/decline.
2. Launchpad Survival (cross-section) — age-bucketed snapshot of Solana
   onchain pools from CoinGecko's onchain API (new + trending pools):
   how much real liquidity (reserve_in_usd) pools of each age still hold,
   split by DEX. With COINGECKO_API_KEY set (e.g. the hackathon Analyst
   key), it additionally samples historical cohorts via the pools list
   endpoint for true 7d/30d survival rates.
3. Solana vitals — recent TPS from the public Solana RPC.

Stdlib only. Keyless by default (CoinGecko public API). Set
COINGECKO_API_KEY in the environment (see .env.example) to use the
pro API base and unlock cohort mode.

Usage:  python3 observatory.py [--out data/latest.json]
Writes data/latest.json and appends a compact record to data/history.json.
"""

import argparse
import json
import os
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"
SOLANA_RPC = "https://api.mainnet-beta.solana.com"
USER_AGENT = "solana-long-tail-observatory/1.0 (+https://github.com/deniart865)"

# Stablecoins excluded from breadth (flat by design; documented in README).
STABLE_IDS = {
    "tether", "usd-coin", "dai", "first-digital-usd", "ethena-usde",
    "paypal-usd", "true-usd", "frax", "usdd", "pax-dollar", "gemini-dollar",
    "binance-usd", "usds", "sky", "usd1-wlfi", "mountain-protocol-usdm",
    "falcon-usd", "usdtb", "buidl", "ondo-us-dollar-yield",
}
STABLE_SYMBOLS = {"usdt", "usdc", "dai", "fdusd", "usde", "pyusd", "tusd",
                  "frax", "usdd", "usdp", "gusd", "busd", "usds", "usd1",
                  "usdm", "usdf", "usdtb"}

AGE_BUCKETS = [
    ("<1h", 0, 1),
    ("1-24h", 1, 24),
    ("1-7d", 24, 24 * 7),
    ("7-30d", 24 * 7, 24 * 30),
    ("30d+", 24 * 30, None),
]


def http_json(url, payload=None, headers=None, timeout=30):
    h = {"accept": "application/json", "User-Agent": USER_AGENT}
    if headers:
        h.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class CoinGecko:
    def __init__(self, api_key=None):
        self.key = api_key or os.environ.get("COINGECKO_API_KEY", "").strip()
        self.base = PRO_BASE if self.key else PUBLIC_BASE

    def get(self, path, params=""):
        url = f"{self.base}{path}" + (f"?{params}" if params else "")
        headers = {}
        if self.key:
            headers["x-cg-pro-api-key"] = self.key
        return http_json(url, headers=headers)


def is_stable(coin):
    return coin.get("id") in STABLE_IDS or (coin.get("symbol") or "").lower() in STABLE_SYMBOLS


def breadth_module(cg):
    coins = cg.get(
        "/coins/markets",
        "vs_currency=usd&category=solana-ecosystem&order=market_cap_desc"
        "&per_page=250&page=1&price_change_percentage=7d,30d",
    )
    universe = [c for c in coins if not is_stable(c)]
    total_mcap = sum(c.get("market_cap") or 0 for c in universe)

    def stats(field):
        vals = [c.get(field) for c in universe if c.get(field) is not None]
        if not vals:
            return {"count": 0, "pct_up": None, "median_pct": None,
                    "adv": 0, "dec": 0, "flat": 0}
        up = sum(1 for v in vals if v > 0)
        down = sum(1 for v in vals if v < 0)
        return {
            "count": len(vals),
            "pct_up": round(100.0 * up / len(vals), 1),
            "median_pct": round(statistics.median(vals), 2),
            "adv": up, "dec": down, "flat": len(vals) - up - down,
        }

    def movers(field, n=5, reverse=True):
        rows = [c for c in universe if c.get(field) is not None]
        rows.sort(key=lambda c: c[field], reverse=reverse)
        return [{
            "symbol": (c.get("symbol") or "").upper(),
            "name": c.get("name"),
            "change_pct": round(c[field], 2),
            "market_cap": c.get("market_cap"),
            "price_usd": c.get("current_price"),
        } for c in rows[:n]]

    near_ath = sum(1 for c in universe
                   if (c.get("ath_change_percentage") or -100) > -10)
    return {
        "universe_size": len(universe),
        "excluded_stablecoins": len(coins) - len(universe),
        "total_market_cap_usd": total_mcap,
        "windows": {
            "24h": stats("price_change_percentage_24h"),
            "7d": stats("price_change_percentage_7d_in_currency"),
            "30d": stats("price_change_percentage_30d_in_currency"),
        },
        "breadth_index_30d": stats("price_change_percentage_30d_in_currency")["pct_up"],
        "near_ath_count": near_ath,
        "top_gainers_30d": movers("price_change_percentage_30d_in_currency"),
        "top_losers_30d": movers("price_change_percentage_30d_in_currency", reverse=False),
    }


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def pool_row(p, now):
    a = p.get("attributes", {})
    created = parse_ts(a.get("pool_created_at"))
    age_h = (now - created).total_seconds() / 3600.0 if created else None
    reserve = a.get("reserve_in_usd")
    try:
        reserve = float(reserve) if reserve is not None else None
    except (TypeError, ValueError):
        reserve = None
    dex = (p.get("relationships", {}).get("dex", {}).get("data", {}) or {}).get("id")
    return {
        "name": a.get("name"),
        "dex": dex,
        "created_at": a.get("pool_created_at"),
        "age_hours": round(age_h, 2) if age_h is not None else None,
        "reserve_usd": reserve,
        "volume_24h_usd": (a.get("volume_usd") or {}).get("h24"),
    }


def bucket_of(age_h):
    if age_h is None:
        return None
    for label, lo, hi in AGE_BUCKETS:
        if age_h >= lo and (hi is None or age_h < hi):
            return label
    return None


def survival_cross_section(cg):
    now = datetime.now(timezone.utc)
    pools = {}
    for path in ("/onchain/networks/solana/new_pools",
                 "/onchain/networks/solana/trending_pools"):
        try:
            d = cg.get(path)
            for p in d.get("data", []):
                pools[p.get("id")] = pool_row(p, now)
        except Exception as e:  # keep going with whatever we got
            print(f"warn: {path} failed: {e}", file=sys.stderr)
        time.sleep(1.5)
    rows = [r for r in pools.values() if r["age_hours"] is not None]

    buckets = {}
    for label, _, _ in AGE_BUCKETS:
        in_b = [r for r in rows if bucket_of(r["age_hours"]) == label]
        with_res = [r["reserve_usd"] for r in in_b if r["reserve_usd"] is not None]
        buckets[label] = {
            "pools": len(in_b),
            "with_reserve_data": len(with_res),
            "median_reserve_usd": round(statistics.median(with_res), 2) if with_res else None,
            "alive_10k": sum(1 for v in with_res if v >= 10_000),
            "alive_1k": sum(1 for v in with_res if v >= 1_000),
        }

    by_dex = {}
    for r in rows:
        dex = r["dex"] or "unknown"
        d = by_dex.setdefault(dex, {"pools": 0, "reserves": []})
        d["pools"] += 1
        if r["reserve_usd"] is not None:
            d["reserves"].append(r["reserve_usd"])
    dex_summary = {
        dex: {
            "pools": d["pools"],
            "median_reserve_usd": round(statistics.median(d["reserves"]), 2) if d["reserves"] else None,
        } for dex, d in sorted(by_dex.items(), key=lambda kv: -kv[1]["pools"])
    }

    top_survivors = sorted(
        [r for r in rows if r["reserve_usd"] is not None],
        key=lambda r: -r["reserve_usd"])[:8]
    return {
        "pools_sampled": len(rows),
        "age_buckets": buckets,
        "by_dex": dex_summary,
        "top_survivors": top_survivors,
        "methodology": (
            "Cross-sectional snapshot from CoinGecko onchain new+trending pools. "
            "Trending pools over-represent survivors (survivorship bias) — treat "
            "older buckets as an upper bound. With COINGECKO_API_KEY set, cohort "
            "mode samples pools created 7d/30d ago via the pools list endpoint "
            "for unbiased survival rates."
        ),
    }


def survival_cohorts(cg):
    """Analyst-key mode: sample pools created ~7d and ~30d ago via the
    pools list endpoint (requires API key; 401 keyless) and measure how
    many still hold >= $1k / >= $10k reserve today."""
    now = datetime.now(timezone.utc)
    targets = {"7d": 24 * 7, "30d": 24 * 30}
    found = {k: [] for k in targets}
    for page in range(1, 41):
        d = cg.get("/onchain/networks/solana/pools",
                   f"sort=pool_created_at_desc&page={page}")
        rows = [pool_row(p, now) for p in d.get("data", [])]
        if not rows:
            break
        for r in rows:
            if r["age_hours"] is None:
                continue
            for k, target_h in targets.items():
                if abs(r["age_hours"] - target_h) <= 12:
                    found[k].append(r)
        oldest = min((r["age_hours"] for r in rows if r["age_hours"] is not None),
                     default=0)
        if oldest > 24 * 31:
            break
        time.sleep(1.2)
    out = {}
    for k, rows in found.items():
        with_res = [r["reserve_usd"] for r in rows if r["reserve_usd"] is not None]
        n = len(with_res)
        out[k] = {
            "cohort_pools_with_reserve": n,
            "survival_1k_pct": round(100.0 * sum(1 for v in with_res if v >= 1_000) / n, 1) if n else None,
            "survival_10k_pct": round(100.0 * sum(1 for v in with_res if v >= 10_000) / n, 1) if n else None,
            "median_reserve_usd": round(statistics.median(with_res), 2) if n else None,
        }
    return out


def solana_vitals():
    d = http_json(SOLANA_RPC, payload={
        "jsonrpc": "2.0", "id": 1,
        "method": "getRecentPerformanceSamples", "params": [10]})
    samples = d.get("result") or []
    tps_vals = [s["numTransactions"] / s["samplePeriodSecs"]
                for s in samples if s.get("samplePeriodSecs")]
    return {
        "slot": samples[0]["slot"] if samples else None,
        "tps_avg": round(statistics.mean(tps_vals), 1) if tps_vals else None,
        "samples": len(samples),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/latest.json")
    ap.add_argument("--history", default="data/history.json")
    args = ap.parse_args()

    cg = CoinGecko()
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "api_mode": "pro (key)" if cg.key else "public (keyless)",
        "breadth": breadth_module(cg),
        "survival": survival_cross_section(cg),
        "solana": solana_vitals(),
    }
    if cg.key:
        try:
            result["survival"]["cohorts"] = survival_cohorts(cg)
        except Exception as e:
            result["survival"]["cohorts_error"] = str(e)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)

    record = {
        "generated_at": result["generated_at"],
        "breadth_index_30d": result["breadth"]["breadth_index_30d"],
        "pct_up_7d": result["breadth"]["windows"]["7d"]["pct_up"],
        "pct_up_24h": result["breadth"]["windows"]["24h"]["pct_up"],
        "pools_sampled": result["survival"]["pools_sampled"],
        "tps_avg": result["solana"]["tps_avg"],
    }
    history = []
    if os.path.exists(args.history):
        try:
            history = json.load(open(args.history))
        except (ValueError, OSError):
            history = []
    history.append(record)
    with open(args.history, "w") as f:
        json.dump(history, f, indent=2)

    print(f"wrote {args.out} + {args.history}")
    print(f"Breadth Index (30d): {record['breadth_index_30d']}% of "
          f"{result['breadth']['universe_size']} Solana-ecosystem tokens up")
    print(f"Pools sampled: {record['pools_sampled']} | TPS avg: {record['tps_avg']}")


if __name__ == "__main__":
    main()
