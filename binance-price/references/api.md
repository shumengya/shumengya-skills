# Binance spot and USDⓈ-M futures market-data notes

Use this reference when the main workflow needs endpoint or stream details. All endpoints below are public market data and do not require an API key.

## REST hosts

Spot primary and fallback:

```text
https://api.binance.com
https://data-api.binance.vision
```

USDⓈ-M futures primary and documented alternates:

```text
https://fapi.binance.com
https://fapi1.binance.com
https://fapi2.binance.com
https://fapi3.binance.com
https://fapi4.binance.com
```

Do not assume the spot `data-api` host supports futures endpoints. The helper selects hosts by market.

## Spot endpoints

| Data | Endpoint | Important response fields |
| --- | --- | --- |
| Latest spot price | `/api/v3/ticker/price?symbol=BTCUSDT` | `symbol`, `price` |
| 24-hour ticker | `/api/v3/ticker/24hr?symbol=BTCUSDT` | `lastPrice`, `priceChange`, `priceChangePercent`, `highPrice`, `lowPrice`, `volume`, `quoteVolume`, `openTime`, `closeTime` |
| Five-minute average | `/api/v3/avgPrice?symbol=BTCUSDT` | `mins`, `price`, `closeTime` |
| Order-book depth | `/api/v3/depth?symbol=BTCUSDT&limit=10` | `lastUpdateId`, `bids`, `asks` |
| Candles | `/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=3` | arrays containing open time, open/high/low/close, volume, close time, quote volume, and trade count |
| Every symbol's latest price | `/api/v3/ticker/price` | array of `{symbol, price}` |

## USDⓈ-M futures endpoints

| Data | Endpoint | Important response fields |
| --- | --- | --- |
| Latest contract price | `/fapi/v1/ticker/price?symbol=BTCUSDT` | `symbol`, `price` |
| 24-hour futures ticker | `/fapi/v1/ticker/24hr?symbol=BTCUSDT` | `lastPrice`, `priceChangePercent`, `highPrice`, `lowPrice`, `volume`, `quoteVolume`, `openTime`, `closeTime` |
| Mark/index/funding data | `/fapi/v1/premiumIndex?symbol=BTCUSDT` | `markPrice`, `indexPrice`, `lastFundingRate`, `nextFundingTime`, `interestRate` |
| Futures depth | `/fapi/v1/depth?symbol=BTCUSDT&limit=10` | `lastUpdateId`, `bids`, `asks` |
| Futures candles | `/fapi/v1/klines?symbol=BTCUSDT&interval=5m&limit=3` | same kline array layout as spot |

The latest-price response is a current snapshot and does not include an exchange event timestamp. Add and report the local UTC fetch time. The 24-hour ticker's `closeTime` and the kline close time are exchange timestamps in milliseconds; convert them to UTC when presenting them.

## Supported short-term windows

Binance provides native `1m` and `5m` kline intervals. It does not provide a native `10m` interval in the public kline interval set. For a 10-minute view, fetch consecutive `5m` klines and aggregate them into a synthetic candle:

- window open = first 5m open
- open = first candle's open
- high = maximum of the two highs
- low = minimum of the two lows
- close/current price = latest ticker price for the live view
- volume and quote volume = sums
- window end = second candle's close time

Label the result as `10m (aggregated from 5m)` and indicate that the latest window may still be incomplete. Do not present a synthetic candle as an exchange-native 10m candle.

## WebSocket streams

Spot ticker streams:

```text
wss://stream.binance.com:9443/ws/btcusdt@ticker
wss://stream.binance.com:9443/stream?streams=btcusdt@ticker/ethusdt@ticker
```

USDⓈ-M futures ticker streams:

```text
wss://fstream.binance.com/ws/btcusdt@ticker
wss://fstream.binance.com/stream?streams=btcusdt@ticker/clusdt@ticker
```

Stream names are lowercase. A combined-stream response wraps an event like `{ "stream": "btcusdt@ticker", "data": {...} }`. Common ticker fields include `s` (symbol), `c` (last price), `p` (price change), `P` (percentage change), `h`/`l` (high/low), and `E` (event time in milliseconds). Do not confuse event time with local receipt time.

Other useful streams include `@trade`, `@bookTicker`, and `@kline_1m`. Use WebSocket only for a requested continuous feed; use REST for a one-time snapshot or a bounded short observation.

## User watchlists

The helper includes these convenience presets. They are not availability guarantees; always verify with the relevant API response:

- Spot: `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XAUTUSDT`, `MUBUSDT`, `NVDABUSDT`, `SNDKBUSDT`, `SKHYBUSDT`, `SPCXBUSDT`, `AAPLBUSDT`, `GOOGLBUSDT`
- Futures: `CLUSDT`, `ZHIPUUSDT`, `ANTHROPICUSDT`, `OPENAIUSDT`

## Limits and errors

Keep ordinary lookups small and avoid tight polling loops. Binance's public REST limits use request weights and can change; a commonly cited spot limit is around 1,200 requests per minute. HTTP errors normally contain a JSON body such as `{ "code": -1121, "msg": "Invalid symbol." }`; surface that message instead of substituting a cached or guessed value.
