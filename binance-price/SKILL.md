---
name: binance-price
description: Fetch and present current public Binance（币安）spot and USDⓈ-M futures data for agents, including latest price, contract price, mark price, 24-hour ticker, order-book depth, 1m/5m/10m short-term views, and bounded live monitoring. Use this skill whenever the user asks for a Binance/币安现货或合约价格、BTC/ETH/SOL/BNB/XAUT or any trading-pair quote, futures/contract price, ticker, 1分钟/5分钟/10分钟短线行情, 涨跌幅, 实时行情, or price monitoring—even if they do not name an API. Prefer the bundled script, report fresh source/time, and never invent an unavailable symbol or provide trading advice.
compatibility: Requires outbound HTTPS access and Python 3.9+ for the bundled helper; public spot and USDⓈ-M market-data endpoints do not require a Binance API key.
---

# Binance Price

Use Binance's public market-data APIs to obtain a fresh snapshot and report exactly what was returned. This skill covers both spot and USDⓈ-M futures. It is for market-data lookup, not trading, investment, or financial advice.

## Choose the market and operation

1. **Choose the venue.**
   - `spot` is the default and uses Binance spot symbols such as `BTCUSDT`.
   - `futures` means Binance USDⓈ-M futures, using the same common symbols where available. It reports the futures contract's last price; use `mark-price` when the user specifically asks for mark/index/funding information.
   - `both` fetches both venues and labels every result with `market`. Never merge a spot price and a futures price into one number.
2. **Choose the operation.**
   - "最新价", "current price", "多少钱", or a one-time "实时价格" means `latest`.
   - "24h 行情", "涨跌幅", "最高/最低", volume, or a fuller ticker means `24hr`.
   - "标记价格", "指数价", or funding context for futures means `mark-price`.
   - "1分钟/5分钟/10分钟短线", "短线看一下", or a short-term trend means `short-term` with `--timeframe 1m`, `5m`, or `10m`.
   - Use `klines` only when the caller wants the underlying candle records rather than a compact short-term summary.
   - Use a WebSocket stream only when the caller explicitly wants continuous updates. A REST response is a snapshot, not a tick-by-tick stream.
3. **Resolve symbols.**
   - Normalize `BTC`, `BTC/USDT`, `BTC-USDT`, and `btc usdt` to `BTCUSDT`. A bare asset is interpreted as its USDT pair and that assumption should be stated when it matters.
   - `XAUT` means `XAUTUSDT` (the gold-backed asset). Keep user-supplied symbols such as `CLUSDT`, `ZHIPUUSDT`, `ANTHROPICUSDT`, and `OPENAIUSDT` unchanged.
   - For an ambiguous asset or quote currency, ask a short clarification rather than silently changing the pair.
   - A symbol in the user's preferred list is not proof that Binance currently lists it. If the API returns `Invalid symbol`, report it as unavailable; do not substitute a similarly named asset.

## Use the bundled helper

Run the script relative to this skill directory. It uses only the Python standard library, emits machine-readable JSON, tries the documented host fallbacks, and adds `_meta` fields with UTC fetch time, source, venue, and endpoint.

### Latest spot, futures, or both

```bash
python scripts/binance_price.py BTCUSDT
python scripts/binance_price.py --market futures BTCUSDT
python scripts/binance_price.py --market both BTC ETH SOL
```

`--contract` and `--futures` are shortcuts for `--market futures`. Multiple symbols can be positional or supplied with `--symbols BTC,ETH`.

### 24-hour ticker and futures mark price

```bash
python scripts/binance_price.py --market spot --mode 24hr BTC ETH
python scripts/binance_price.py --market futures --mode 24hr CLUSDT
python scripts/binance_price.py --market futures --mode mark-price BTCUSDT
```

For a futures result, label the venue as USDⓈ-M futures. Do not call the futures last price a spot price.

### One-, five-, and ten-minute short-term views

```bash
python scripts/binance_price.py --market spot --mode short-term --timeframe 1m BTC ETH SOL
python scripts/binance_price.py --market futures --mode short-term --timeframe 5m CLUSDT
python scripts/binance_price.py --market both --short-term 10m BTCUSDT
```

`--timeframe`/`--short-term` accepts exactly `1m`, `5m`, or `10m`. Binance's public kline API does not provide a native 10-minute interval, so the helper combines two consecutive 5-minute candles. It reports the current price, window open/high/low, change and percentage, volume, and UTC window bounds. The latest candle can still be in progress; say so instead of presenting it as a closed candle.

### Common-symbol presets

```bash
python scripts/binance_price.py --preset spot-common --mode latest
python scripts/binance_price.py --preset futures-common --mode short-term --timeframe 5m
python scripts/binance_price.py --list-presets
```

The built-in spot preset contains `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XAUTUSDT`, `MUBUSDT`, `NVDABUSDT`, `SNDKBUSDT`, `SKHYBUSDT`, `SPCXBUSDT`, `AAPLBUSDT`, and `GOOGLBUSDT`. The futures preset contains `CLUSDT`, `ZHIPUUSDT`, `ANTHROPICUSDT`, and `OPENAIUSDT`. These are convenience watchlists, not availability guarantees; multi-symbol requests return an explicit error record for symbols that Binance rejects while preserving successful results.

### Bounded monitoring

```bash
python scripts/binance_price.py --market futures --watch --interval 5 --count 3 CLUSDT
python scripts/binance_price.py --market spot --watch --short-term 1m --interval 5 --count 3 BTCUSDT
```

`--watch` emits newline-delimited JSON. Use it only when monitoring is requested and give it a finite `--count` whenever possible. Do not start an unbounded process for an ordinary lookup. For a genuine continuous feed, use the WebSocket guidance below instead.

## Direct REST endpoints

Use the bundled script first. If it is unavailable, use HTTPS with URL-encoded query parameters. Public market data needs no API key.

### Spot

- Latest: `https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT`
- 24-hour ticker: `https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT`
- Average price: `https://api.binance.com/api/v3/avgPrice?symbol=BTCUSDT`
- Depth: `https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=10`
- Klines: `https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=3`
- All latest prices: `https://api.binance.com/api/v3/ticker/price`

### USDⓈ-M futures

- Latest contract price: `https://fapi.binance.com/fapi/v1/ticker/price?symbol=BTCUSDT`
- 24-hour ticker: `https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=BTCUSDT`
- Mark/index/funding data: `https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT`
- Depth: `https://fapi.binance.com/fapi/v1/depth?symbol=BTCUSDT&limit=10`
- Klines: `https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m&limit=3`

The spot fallback host is `https://data-api.binance.vision`. Futures uses the documented `fapi.binance.com` alternate hosts; do not apply the spot `data-api` host to futures without verifying the endpoint.

## WebSocket streams

For spot, use:

- One pair: `wss://stream.binance.com:9443/ws/btcusdt@ticker`
- Multiple pairs: `wss://stream.binance.com:9443/stream?streams=btcusdt@ticker/ethusdt@ticker`

For USDⓈ-M futures, use:

- One pair: `wss://fstream.binance.com/ws/btcusdt@ticker`
- Multiple pairs: `wss://fstream.binance.com/stream?streams=btcusdt@ticker/clusdt@ticker`

Stream names use lowercase symbols. `@ticker` is an approximately once-per-second rolling ticker; use `@trade` for individual trades, `@bookTicker` for best bid/ask, and `@kline_1m` for one-minute candle events. If the environment cannot keep a WebSocket open, say so and use finite REST polling rather than claiming that a single request is a live subscription.

## Response and failure rules

Match the user's language and keep ordinary lookups concise. Include:

- Venue (`spot` or `USDⓈ-M futures`) and exact symbol.
- Latest price or requested fields, preserving API raw numeric strings.
- For short-term views: timeframe, current price, window open/high/low, absolute and percentage change, volume, and UTC window bounds.
- UTC fetch time and actual source/endpoint. For the latest-price endpoint, the local fetch time is necessary because the response has no exchange event timestamp.
- A note that the latest candle may be in progress. For synthetic 10m data, state that it was built from 5m candles.

If Binance returns an error, expose the API error and the requested market/symbol. Never use a stale value from memory, a previous turn, or this document as a substitute for a failed fresh request. Keep ordinary requests small and avoid aggressive polling; REST limits and request weights can change. Do not infer buy/sell actions or provide financial advice.

See `references/api.md` for field-level endpoint notes and the 10-minute aggregation detail.
