#!/usr/bin/env python3
"""Fetch public Binance spot and USDⓈ-M futures market data.

The normal output is JSON. A watch invocation emits newline-delimited JSON so an
agent can consume each fresh snapshot as it arrives. The helper intentionally
uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from email.message import Message
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SPOT_BASES = (
    "https://api.binance.com",
    "https://data-api.binance.vision",
)
# Binance documents these as alternate USDⓈ-M Futures API hosts. The data-api
# domain is a spot-data fallback and is not used for futures requests.
FUTURES_BASES = (
    "https://fapi.binance.com",
    "https://fapi1.binance.com",
    "https://fapi2.binance.com",
    "https://fapi3.binance.com",
    "https://fapi4.binance.com",
)
USER_AGENT = "binance-price-skill/1.1"
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{3,30}$")
TIMEFRAMES = ("1m", "5m", "10m")

COMMON_SPOT_SYMBOLS = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XAUTUSDT",  # gold-backed asset
    "MUBUSDT",
    "NVDABUSDT",
    "SNDKBUSDT",
    "SKHYBUSDT",
    "SPCXBUSDT",
    "AAPLBUSDT",
    "GOOGLBUSDT",
)
COMMON_FUTURES_SYMBOLS = (
    "CLUSDT",
    "ZHIPUUSDT",
    "ANTHROPICUSDT",
    "OPENAIUSDT",
)
PRESETS = {
    "spot-common": {
        "market": "spot",
        "symbols": COMMON_SPOT_SYMBOLS,
        "description": "常用现货：BTC、ETH、SOL、BNB、XAUT（黄金）及用户给出的股票类币对",
    },
    "futures-common": {
        "market": "futures",
        "symbols": COMMON_FUTURES_SYMBOLS,
        "description": "常用 USDⓈ-M 合约：CLUSDT、ZHIPUUSDT、ANTHROPICUSDT、OPENAIUSDT",
    },
}

MARKET_PATHS = {
    "spot": {
        "latest": "/api/v3/ticker/price",
        "24hr": "/api/v3/ticker/24hr",
        "avg-price": "/api/v3/avgPrice",
        "depth": "/api/v3/depth",
        "klines": "/api/v3/klines",
    },
    "futures": {
        "latest": "/fapi/v1/ticker/price",
        "24hr": "/fapi/v1/ticker/24hr",
        "avg-price": "/fapi/v1/avgPrice",
        "depth": "/fapi/v1/depth",
        "klines": "/fapi/v1/klines",
        "mark-price": "/fapi/v1/premiumIndex",
    },
}


class BinanceRequestError(RuntimeError):
    """Raised when all configured Binance API hosts fail."""


def configure_stdio() -> None:
    """Keep JSON/help output usable on Windows consoles with a legacy code page."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def millis_to_utc(value: Any) -> str:
    try:
        return datetime.fromtimestamp(int(value) / 1000, timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
    except (TypeError, ValueError, OSError, OverflowError):
        return str(value)


def normalize_symbol(raw: str) -> str:
    """Normalize common pair spellings and bare assets to a USDT symbol."""
    # This also makes input such as XAUT(黄金) convenient without treating the
    # explanatory parenthetical as part of the symbol.
    value = re.split(r"[（(]", raw.strip(), maxsplit=1)[0]
    value = re.sub(r"[\s/_-]+", "", value.upper())
    if not value:
        raise ValueError(f"empty symbol in {raw!r}")
    if not value.endswith("USDT"):
        value = f"{value}USDT"
    if not SYMBOL_PATTERN.fullmatch(value):
        raise ValueError(
            f"invalid symbol {raw!r}; use a Binance symbol such as BTCUSDT or BTC/USDT"
        )
    return value


def split_symbols(values: Iterable[str]) -> list[str]:
    symbols: list[str] = []
    seen: set[str] = set()
    for value in values:
        for item in value.split(","):
            if not item.strip():
                continue
            symbol = normalize_symbol(item)
            if symbol not in seen:
                symbols.append(symbol)
                seen.add(symbol)
    return symbols


def positive_float(value: str) -> float:
    try:
        result = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from exc
    if result <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return result


def bounded_int(value: str) -> int:
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected an integer, got {value!r}") from exc
    if result < 1:
        raise argparse.ArgumentTypeError("value must be at least 1")
    return result


def depth_limit(value: str) -> int:
    result = bounded_int(value)
    if result > 5000:
        raise argparse.ArgumentTypeError("depth limit must be between 1 and 5000")
    return result


def response_error_text(exc: HTTPError) -> str:
    """Return a short useful message from a Binance HTTP error body."""
    try:
        body = exc.read(2048).decode("utf-8", errors="replace").strip()
    except OSError:
        body = ""
    if body:
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and ("code" in parsed or "msg" in parsed):
                return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
        except json.JSONDecodeError:
            pass
        return body[:300]
    return str(exc.reason or "HTTP error")


def _content_type(headers: Message) -> str:
    return headers.get_content_type() if headers else ""


def bases_for_market(market: str) -> tuple[str, ...]:
    if market == "spot":
        return SPOT_BASES
    if market == "futures":
        return FUTURES_BASES
    raise ValueError(f"unsupported market: {market}")


def request_json(
    path: str,
    params: dict[str, Any] | None,
    timeout: float,
    bases: tuple[str, ...],
) -> tuple[Any, str, str]:
    """Request JSON, trying each configured host in order."""
    query = urlencode({key: value for key, value in (params or {}).items() if value is not None})
    errors: list[str] = []

    for base in bases:
        url = f"{base}{path}"
        if query:
            url = f"{url}?{query}"
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="GET",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read()
                content_type = _content_type(response.headers)
            if not raw:
                raise BinanceRequestError(f"{base}: empty response")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise BinanceRequestError(
                    f"{base}: response was not valid JSON (content-type {content_type or 'unknown'})"
                ) from exc
            if not isinstance(payload, (dict, list)):
                raise BinanceRequestError(f"{base}: response JSON was not an object or array")
            return payload, url, base
        except HTTPError as exc:
            errors.append(f"{base}: HTTP {exc.code} ({response_error_text(exc)})")
        except (URLError, TimeoutError, OSError, BinanceRequestError) as exc:
            errors.append(f"{base}: {exc}")

    tried = "; ".join(errors) if errors else "no response"
    raise BinanceRequestError(f"Binance request failed for {path}: {tried}")


def market_request(
    market: str,
    resource: str,
    params: dict[str, Any] | None,
    timeout: float,
) -> tuple[Any, str, str]:
    try:
        path = MARKET_PATHS[market][resource]
    except KeyError as exc:
        raise ValueError(f"{resource} is not supported for {market}") from exc
    return request_json(path, params, timeout, bases_for_market(market))


def attach_meta(
    payload: Any,
    *,
    fetched_at: str,
    endpoint: str,
    source: str,
    mode: str,
    market: str,
    symbol: str | None,
    extra: dict[str, Any] | None = None,
) -> Any:
    meta: dict[str, Any] = {
        "fetched_at_utc": fetched_at,
        "source": source,
        "endpoint": endpoint,
        "mode": mode,
        "market": market,
    }
    if market == "futures":
        meta["contract_type"] = "USDⓈ-M futures"
    if symbol is not None:
        meta["requested_symbol"] = symbol
    if extra:
        meta.update(extra)

    if isinstance(payload, dict):
        result = dict(payload)
        result["_meta"] = meta
        return result
    return {"data": payload, "_meta": meta}


def decimal_value(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Binance returned a non-numeric value: {value!r}") from exc


def format_decimal(value: Decimal, places: int = 8) -> str:
    quantum = Decimal(1).scaleb(-places)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    text = format(rounded, "f").rstrip("0").rstrip(".")
    return text or "0"


def extract_price(payload: Any, symbol: str) -> str:
    if not isinstance(payload, dict):
        raise TypeError(f"latest-price response for {symbol} was not an object")
    raw_price = payload.get("price")
    if raw_price is None:
        raw_price = payload.get("lastPrice")
    if raw_price is None:
        raise ValueError(f"latest-price response for {symbol} did not contain price")
    return str(raw_price)


def fetch_one(
    mode: str,
    market: str,
    symbol: str,
    timeout: float,
    limit: int,
) -> Any:
    if mode == "mark-price" and market != "futures":
        raise ValueError("mark-price is available only for futures")
    params: dict[str, Any] = {"symbol": symbol}
    if mode == "depth":
        params["limit"] = limit
    fetched_at = utc_now()
    payload, endpoint, source = market_request(market, mode, params, timeout)
    return attach_meta(
        payload,
        fetched_at=fetched_at,
        endpoint=endpoint,
        source=source,
        mode=mode,
        market=market,
        symbol=symbol,
    )


def fetch_all_prices(market: str, timeout: float) -> Any:
    fetched_at = utc_now()
    payload, endpoint, source = market_request(market, "latest", None, timeout)
    return attach_meta(
        payload,
        fetched_at=fetched_at,
        endpoint=endpoint,
        source=source,
        mode="all-prices",
        market=market,
        symbol=None,
    )


def validate_kline_rows(payload: Any, symbol: str) -> list[list[Any]]:
    if not isinstance(payload, list):
        raise TypeError(f"kline response for {symbol} was not an array")
    rows: list[list[Any]] = []
    for row in payload:
        if not isinstance(row, list) or len(row) < 8:
            raise TypeError(f"kline response for {symbol} contained an invalid row")
        rows.append(row)
    if not rows:
        raise ValueError(f"kline response for {symbol} was empty")
    return rows


def aggregate_kline_rows(rows: list[list[Any]], interval_ms: int) -> list[list[Any]]:
    """Aggregate consecutive lower-timeframe Binance klines into larger candles."""
    groups: dict[int, list[list[Any]]] = {}
    for row in rows:
        open_time = int(row[0])
        bucket = (open_time // interval_ms) * interval_ms
        groups.setdefault(bucket, []).append(row)

    aggregated: list[list[Any]] = []
    for bucket, group in sorted(groups.items()):
        highs = [decimal_value(row[2]) for row in group]
        lows = [decimal_value(row[3]) for row in group]
        volume = sum((decimal_value(row[5]) for row in group), Decimal(0))
        quote_volume = sum((decimal_value(row[7]) for row in group), Decimal(0))
        first = group[0]
        last = group[-1]
        aggregated.append(
            [
                bucket,
                str(first[1]),
                format_decimal(max(highs)),
                format_decimal(min(lows)),
                str(last[4]),
                format_decimal(volume),
                int(last[6]),
                format_decimal(quote_volume),
                sum(int(row[8]) for row in group),
            ]
        )
    return aggregated


def fetch_klines(
    market: str,
    symbol: str,
    timeframe: str,
    limit: int,
    timeout: float,
) -> tuple[list[list[Any]], str, str, str]:
    """Fetch direct klines or synthesize 10m candles from 5m klines."""
    fetched_interval = "5m" if timeframe == "10m" else timeframe
    request_limit = max(1, limit)
    if timeframe == "10m":
        # Fetch a little extra so grouping still returns the requested number
        # when the first returned 5m candle starts partway through a 10m bucket.
        request_limit = max(4, limit * 2 + 2)
    payload, endpoint, source = market_request(
        market,
        "klines",
        {"symbol": symbol, "interval": fetched_interval, "limit": request_limit},
        timeout,
    )
    rows = validate_kline_rows(payload, symbol)
    if timeframe == "10m":
        rows = aggregate_kline_rows(rows, 10 * 60 * 1000)[-limit:]
    return rows, endpoint, source, fetched_interval


def fetch_short_term(
    market: str,
    symbol: str,
    timeframe: str,
    timeout: float,
) -> dict[str, Any]:
    fetched_at = utc_now()
    rows, kline_endpoint, kline_source, fetched_interval = fetch_klines(
        market, symbol, timeframe, 3 if timeframe != "10m" else 2, timeout
    )
    if not rows:
        raise ValueError(f"no {timeframe} kline available for {symbol}")

    price_payload, price_endpoint, price_source = market_request(
        market, "latest", {"symbol": symbol}, timeout
    )
    latest_price = extract_price(price_payload, symbol)
    row = rows[-1]
    opening = str(row[1])
    latest_decimal = decimal_value(latest_price)
    opening_decimal = decimal_value(opening)
    change = latest_decimal - opening_decimal
    percent = (change / opening_decimal * Decimal(100)) if opening_decimal else Decimal(0)

    meta: dict[str, Any] = {
        "fetched_at_utc": fetched_at,
        "source": kline_source,
        "endpoint": kline_endpoint,
        "price_source": price_source,
        "price_endpoint": price_endpoint,
        "mode": "short-term",
        "market": market,
        "timeframe": timeframe,
        "kline_interval_used": fetched_interval,
        "current_candle_included": True,
        "requested_symbol": symbol,
    }
    if market == "futures":
        meta["contract_type"] = "USDⓈ-M futures"

    return {
        "symbol": symbol,
        "market": market,
        "timeframe": timeframe,
        "latestPrice": latest_price,
        "open": opening,
        "high": str(row[2]),
        "low": str(row[3]),
        "close": latest_price,
        "priceChange": format_decimal(change),
        "priceChangePercent": format_decimal(percent),
        "volume": str(row[5]),
        "quoteVolume": str(row[7]),
        "windowStartUtc": millis_to_utc(row[0]),
        "windowEndUtc": millis_to_utc(row[6]),
        "_meta": meta,
    }


def fetch_klines_result(
    market: str,
    symbol: str,
    timeframe: str,
    limit: int,
    timeout: float,
) -> Any:
    fetched_at = utc_now()
    rows, endpoint, source, fetched_interval = fetch_klines(
        market, symbol, timeframe, limit, timeout
    )
    return attach_meta(
        rows,
        fetched_at=fetched_at,
        endpoint=endpoint,
        source=source,
        mode="klines",
        market=market,
        symbol=symbol,
        extra={
            "timeframe": timeframe,
            "kline_interval_used": fetched_interval,
            "candle_count": len(rows),
        },
    )


def error_result(
    mode: str,
    market: str,
    symbol: str | None,
    error: Exception,
    timeframe: str | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "fetched_at_utc": utc_now(),
        "mode": mode,
        "market": market,
    }
    if symbol is not None:
        meta["requested_symbol"] = symbol
    if timeframe:
        meta["timeframe"] = timeframe
    if market == "futures":
        meta["contract_type"] = "USDⓈ-M futures"
    result: dict[str, Any] = {
        "market": market,
        "error": str(error),
        "_meta": meta,
    }
    if symbol is not None:
        result["symbol"] = symbol
    return result


def fetch_task(
    mode: str,
    market: str,
    symbol: str,
    timeout: float,
    limit: int,
    timeframe: str,
) -> Any:
    if mode == "short-term":
        return fetch_short_term(market, symbol, timeframe, timeout)
    if mode == "klines":
        return fetch_klines_result(market, symbol, timeframe, limit, timeout)
    return fetch_one(mode, market, symbol, timeout, limit)


def fetch_snapshot(
    mode: str,
    markets: list[str],
    symbols: list[str],
    timeout: float,
    limit: int,
    timeframe: str,
    all_prices: bool,
) -> Any:
    task_count = len(markets) if all_prices else len(markets) * len(symbols)
    results: list[Any] = []
    for market in markets:
        if all_prices:
            try:
                results.append(fetch_all_prices(market, timeout))
            except (BinanceRequestError, TypeError, ValueError) as exc:
                if task_count == 1:
                    raise
                results.append(error_result("all-prices", market, None, exc))
            continue

        for symbol in symbols:
            try:
                results.append(fetch_task(mode, market, symbol, timeout, limit, timeframe))
            except (BinanceRequestError, TypeError, ValueError) as exc:
                if task_count == 1:
                    raise
                # Presets and multi-market requests should show unavailable
                # symbols next to successful ones rather than hiding the rest.
                results.append(
                    error_result(
                        mode,
                        market,
                        symbol,
                        exc,
                        timeframe if mode in ("short-term", "klines") else None,
                    )
                )

    return results[0] if len(results) == 1 else results


def resolve_markets(requested_market: str | None, preset: str | None) -> list[str]:
    if preset:
        implied_market = str(PRESETS[preset]["market"])
        if requested_market not in (None, implied_market):
            raise ValueError(f"preset {preset} must be used with --market {implied_market}")
        return [implied_market]
    market = requested_market or "spot"
    return ["spot", "futures"] if market == "both" else [market]


def resolve_symbols(args: argparse.Namespace, preset: str | None) -> list[str]:
    raw_values = [*args.symbols, *args.symbol]
    if preset:
        raw_values.extend(PRESETS[preset]["symbols"])
    symbols = split_symbols(raw_values)
    return symbols or ["BTCUSDT"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch public Binance spot and USDⓈ-M futures market data as JSON.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "symbols",
        nargs="*",
        help="trading pairs or bare assets, for example BTCUSDT, BTC/USDT, or BTC",
    )
    parser.add_argument(
        "-s",
        "--symbol",
        "--symbols",
        action="append",
        default=[],
        help="additional pair; may be repeated or comma-separated",
    )
    parser.add_argument(
        "--market",
        "--venue",
        choices=("spot", "futures", "both"),
        default=None,
        help="spot, USDⓈ-M futures, or both",
    )
    parser.add_argument(
        "--contract",
        "--futures",
        dest="market",
        action="store_const",
        const="futures",
        help="shortcut for --market futures",
    )
    parser.add_argument(
        "--preset",
        choices=tuple(PRESETS),
        help="query one of the built-in common-symbol groups",
    )
    parser.add_argument(
        "--list-presets",
        action="store_true",
        help="print built-in symbol groups and exit",
    )
    parser.add_argument(
        "--mode",
        choices=("latest", "24hr", "avg-price", "depth", "mark-price", "short-term", "klines"),
        default="latest",
        help="market-data operation; mark-price is futures-only",
    )
    parser.add_argument(
        "--timeframe",
        "--short-term",
        dest="timeframe",
        choices=TIMEFRAMES,
        help="short-term candle window; 10m is aggregated from two 5m candles",
    )
    parser.add_argument(
        "--all",
        dest="all_prices",
        action="store_true",
        help="return all latest symbol prices for the selected market(s)",
    )
    parser.add_argument(
        "--limit",
        type=depth_limit,
        default=10,
        help="order-book depth or number of klines",
    )
    parser.add_argument(
        "--timeout",
        type=positive_float,
        default=10.0,
        help="per-host HTTPS timeout in seconds",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="poll repeatedly and emit one JSON object per line",
    )
    parser.add_argument(
        "--interval",
        type=positive_float,
        default=5.0,
        help="seconds between polling requests when --watch is selected",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="number of watch updates; 0 means until interrupted",
    )
    return parser


def emit(value: Any, *, newline_delimited: bool = False) -> None:
    if newline_delimited:
        print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)
    else:
        print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_presets:
        emit(PRESETS)
        return 0
    if args.count < 0:
        parser.error("--count cannot be negative")
    if args.watch and args.interval < 0.5:
        parser.error("--interval must be at least 0.5 seconds to avoid an aggressive polling loop")

    mode = args.mode
    if args.timeframe and mode == "latest":
        # Convenience form: --timeframe 5m means a short-term view.
        mode = "short-term"
    if args.timeframe and mode not in ("short-term", "klines"):
        parser.error("--timeframe/--short-term is only valid with short-term or klines mode")
    timeframe = args.timeframe or "1m"
    if mode in ("short-term", "klines") and timeframe not in TIMEFRAMES:
        parser.error(f"timeframe must be one of: {', '.join(TIMEFRAMES)}")
    if args.watch and mode not in ("latest", "24hr", "short-term"):
        parser.error("--watch supports latest, 24hr, and short-term modes")
    if args.all_prices and (
        args.symbols
        or args.symbol
        or args.preset
        or mode != "latest"
        or args.timeframe
        or args.watch
    ):
        parser.error("--all cannot be combined with symbols, presets, timeframe, watch, or another mode")

    try:
        markets = resolve_markets(args.market, args.preset)
        symbols = resolve_symbols(args, args.preset)
        if args.preset and args.all_prices:
            parser.error("--all cannot be combined with a preset")

        if not args.watch:
            result = fetch_snapshot(
                mode,
                markets,
                symbols,
                args.timeout,
                args.limit,
                timeframe,
                args.all_prices,
            )
            emit(result)
            return 0

        update = 0
        while args.count == 0 or update < args.count:
            result = fetch_snapshot(
                mode,
                markets,
                symbols,
                args.timeout,
                args.limit,
                timeframe,
                False,
            )
            emit(result, newline_delimited=True)
            update += 1
            if args.count == 0 or update < args.count:
                time.sleep(args.interval)
        return 0
    except (TypeError, ValueError, BinanceRequestError) as exc:
        print(f"binance-price error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nbinance-price: stopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
