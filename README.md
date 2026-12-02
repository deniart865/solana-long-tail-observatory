# Solana Long Tail Observatory

**One question, answered with CoinGecko data: is Solana's long tail alive?**

A live analytics product for the Long Tail hackathon (CoinGecko API ×
Superteam), Analytics / Data & Media track. It measures the health of
Solana's long tail three ways:

1. **Breadth Index** — what share of Solana-ecosystem tokens (CoinGecko
   category `solana-ecosystem`, top 250 by market cap, stablecoins excluded)
   is actually rising over 24h / 7d / 30d, plus median returns and
   advance/decline. One shareable number per window.
2. **Launchpad Survival** — an age-bucketed cross-section of Solana onchain
   pools (CoinGecko onchain API): how much real liquidity (reserve in USD)
   pools of each age still hold, split by DEX. With an API key, it also
   samples true 7d/30d cohorts for unbiased survival rates.
3. **Solana vitals** — recent TPS and slot from the public Solana RPC.

## Run it (2 minutes, no API key needed)

```bash
python3 observatory.py          # stdlib only; writes data/latest.json
python3 -m http.server 8000     # then open http://localhost:8000
```

The dashboard (`index.html`, vanilla JS, no dependencies) reads
`data/latest.json`. A committed sample dataset is included, so the page
renders before you regenerate anything.

## Optional: Analyst key mode

Copy `.env.example` to `.env`, set `COINGECKO_API_KEY`, and export it before
running. Key mode uses the pro API base and unlocks cohort survival sampling
(pools created ~7d/~30d ago via the pools list endpoint, which is key-gated).
Keyless mode uses CoinGecko's public API and covers everything else.

## How CoinGecko API is used

- `GET /coins/markets?category=solana-ecosystem&price_change_percentage=7d,30d`
  — the breadth universe and returns (core of the product).
- `GET /onchain/networks/solana/new_pools` and
  `GET /onchain/networks/solana/trending_pools` — pool age, reserve, DEX.
- Key mode: `GET /onchain/networks/solana/pools?sort=pool_created_at_desc`
  — historical cohort sampling for 7d/30d survival rates.

All CoinGecko data shown in the UI is attributed ("Data provided by
CoinGecko", linked) per the CoinGecko attribution guide.

## How Solana is used

- Onchain data: every pool in the survival module is a Solana pool from
  CoinGecko's onchain API (network `solana`), with DEX attribution
  (PumpSwap, pump.fun, Raydium, Orca, Meteora, …).
- Ecosystem scope: the breadth universe is Solana-ecosystem tokens.
- Live network reads: TPS/slot from the public Solana mainnet RPC
  (`getRecentPerformanceSamples`).

## Methodology & honesty notes

- Stablecoins are excluded from breadth by an explicit id/symbol list in
  `observatory.py` (they are flat by design and would inflate "up" counts).
- Pool survival keyless mode is a **cross-sectional snapshot**: trending
  pools over-represent survivors, so older age buckets are an upper bound.
  This bias is stated in the UI and here; key mode's cohort sampling removes
  it. No numbers are fabricated — every figure is computed from API
  responses at generation time and stamped in `data/latest.json`.
- `data/history.json` accumulates one compact record per run, so the
  Breadth Index becomes a time series the longer the tool runs.

## Sample finding (generated 2026-12-02)

Breadth 30d = **17.6%** of 240 ecosystem tokens positive (median token
**−17.9%** over 30d), while 7d breadth is **72.9%** — a sharp short-term
bounce inside a weak month. Newborn pools (<1h) hold a median reserve of
~$1.7k; the few pools still trending after 30d+ hold a median of ~$0.5M.

## Screenshots

See `screenshots/` (dashboard overview + breadth/survival detail).

## Built during the hackathon

All code and data in this repo were built from 1 Dec 2026 onward for the
Long Tail hackathon. License: MIT.
