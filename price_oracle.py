import os, json, time, statistics, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from fastapi import HTTPException

_PRICE_CACHE = {"ts": 0, "data": None}

def _fetch_json(url: str, headers: dict = None, method: str = "GET", body: bytes = None, timeout: int = 4):
    hdrs = {"User-Agent": "NexTrade/3.0", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def _get_live_usd_kes() -> float:
    try:
        fx = _fetch_json("https://open.er-api.com/v6/latest/USD", timeout=4)
        rate = float(fx["rates"]["KES"])
        if 80.0 < rate < 250.0:
            return round(rate, 2)
    except Exception:
        pass
    return float(os.getenv("USD_KES_RATE", "129.50"))

def _poll_binance():
    symbols = '["BTCUSDT","ETHUSDT","SOLUSDT"]'
    rows = _fetch_json(f"https://api.binance.com/api/v3/ticker/24hr?symbols={urllib.parse.quote(symbols)}", timeout=4)
    by_sym = {r["symbol"]: r for r in rows}
    return "Binance", {
        "BTC": float(by_sym["BTCUSDT"]["lastPrice"]),
        "ETH": float(by_sym["ETHUSDT"]["lastPrice"]),
        "SOL": float(by_sym["SOLUSDT"]["lastPrice"]),
        "btc_chg": round(float(by_sym["BTCUSDT"]["priceChangePercent"]), 2),
        "eth_chg": round(float(by_sym["ETHUSDT"]["priceChangePercent"]), 2)
    }

def _poll_bybit():
    data = _fetch_json("https://api.bybit.com/v5/market/tickers?category=spot", timeout=4)
    by_sym = {r["symbol"]: r for r in data.get("result", {}).get("list", [])}
    return "Bybit", {
        "BTC": float(by_sym["BTCUSDT"]["lastPrice"]),
        "ETH": float(by_sym["ETHUSDT"]["lastPrice"]),
        "SOL": float(by_sym["SOLUSDT"]["lastPrice"]),
        "btc_chg": round(float(by_sym["BTCUSDT"].get("price24hPcnt", 0)) * 100, 2),
        "eth_chg": round(float(by_sym["ETHUSDT"].get("price24hPcnt", 0)) * 100, 2)
    }

def _poll_kucoin():
    data = _fetch_json("https://api.kucoin.com/api/v1/market/allTickers", timeout=4)
    by_sym = {r["symbol"]: r for r in data.get("data", {}).get("ticker", [])}
    return "KuCoin", {
        "BTC": float(by_sym["BTC-USDT"]["last"]),
        "ETH": float(by_sym["ETH-USDT"]["last"]),
        "SOL": float(by_sym["SOL-USDT"]["last"]),
        "btc_chg": round(float(by_sym["BTC-USDT"].get("changeRate", 0)) * 100, 2),
        "eth_chg": round(float(by_sym["ETH-USDT"].get("changeRate", 0)) * 100, 2)
    }

def _poll_coinbase():
    rates = _fetch_json("https://api.coinbase.com/v2/exchange-rates?currency=USD", timeout=4)["data"]["rates"]
    return "Coinbase", {
        "BTC": round(1.0 / float(rates["BTC"]), 2),
        "ETH": round(1.0 / float(rates["ETH"]), 2),
        "SOL": round(1.0 / float(rates["SOL"]), 2)
    }

def _poll_derive():
    data = _fetch_json(
        "https://api.derive.xyz/public/get_tickers",
        headers={"Content-Type": "application/json"},
        method="POST",
        body=json.dumps({"instrument_type": "perp"}).encode("utf-8"),
        timeout=4
    )
    tickers = data.get("result", {}).get("tickers", {})
    res = {"BTC": float(tickers["BTC-PERP"]["index_price"]), "ETH": float(tickers["ETH-PERP"]["index_price"])}
    if "SOL-PERP" in tickers:
        res["SOL"] = float(tickers["SOL-PERP"]["index_price"])
    return "Derive", res

def _poll_metamask():
    wbtc = "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599"
    weth = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
    url = f"https://price.api.cx.metamask.io/v2/chains/1/spot-prices?tokenAddresses={wbtc},{weth}&vsCurrency=USD"
    data = _fetch_json(url, timeout=4)
    return "MetaMask", {"BTC": float(data[wbtc.lower()]["usd"]), "ETH": float(data[weth.lower()]["usd"])}

def _poll_bitvalve():
    bv_url = os.getenv("BITVALVE_API_URL", "https://www.bitvalve.com/api/rates").strip()
    data = _fetch_json(bv_url, timeout=3)
    res = {
        "BTC": float(data.get("BTC", {}).get("USD") or data.get("btc_usd")),
        "ETH": float(data.get("ETH", {}).get("USD") or data.get("eth_usd"))
    }
    if data.get("SOL", {}).get("USD") or data.get("sol_usd"):
        res["SOL"] = float(data.get("SOL", {}).get("USD") or data.get("sol_usd"))
    return "BitValve", res


def _poll_kraken():
    data = _fetch_json("https://api.kraken.com/0/public/Ticker?pair=XBTUSD,ETHUSD,SOLUSD", timeout=4)["result"]
    return "Kraken", {
        "BTC": float(data["XXBTZUSD"]["c"][0]),
        "ETH": float(data["XETHZUSD"]["c"][0]),
        "SOL": float(data["SOLUSD"]["c"][0])
    }

def _poll_coingecko():
    cg = _fetch_json("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,solana&vs_currencies=usd", timeout=4)
    return "CoinGecko", {
        "BTC": float(cg["bitcoin"]["usd"]),
        "ETH": float(cg["ethereum"]["usd"]),
        "SOL": float(cg["solana"]["usd"])
    }

def get_consensus_prices(require_fresh: bool = False):
    now = time.time()
    if _PRICE_CACHE["data"] and (now - _PRICE_CACHE["ts"]) < 10:
        return _PRICE_CACHE["data"]

    pollers = [_poll_binance, _poll_bybit, _poll_kucoin, _poll_coinbase, _poll_derive, _poll_metamask, _poll_bitvalve, _poll_kraken, _poll_coingecko]
    active_sources = []
    quotes = {"BTC": [], "ETH": [], "SOL": []}
    btc_chg, eth_chg = 0.0, 0.0

    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = [ex.submit(fn) for fn in pollers]
        fx_future = ex.submit(_get_live_usd_kes)
        for fut in futures:
            try:
                name, vals = fut.result(timeout=5)
                active_sources.append(name)
                for sym in ("BTC", "ETH", "SOL"):
                    if sym in vals and vals[sym] > 0:
                        quotes[sym].append(vals[sym])
                if "btc_chg" in vals and btc_chg == 0.0:
                    btc_chg = vals["btc_chg"]
                if "eth_chg" in vals and eth_chg == 0.0:
                    eth_chg = vals["eth_chg"]
            except Exception:
                continue
        usd_kes = fx_future.result(timeout=5)

    if not (quotes["BTC"] and quotes["ETH"] and quotes["SOL"]):
        try:
            cg = _fetch_json(
                "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,solana,tether&vs_currencies=usd,kes",
                timeout=5
            )
            active_sources.append("CoinGecko-Backup")
            quotes["BTC"].append(float(cg["bitcoin"]["usd"]))
            quotes["ETH"].append(float(cg["ethereum"]["usd"]))
            quotes["SOL"].append(float(cg["solana"]["usd"]))
            usd_kes = round(float(cg["tether"]["kes"]), 2)
        except Exception:
            pass

    if quotes["BTC"] and quotes["ETH"] and quotes["SOL"]:
        btc_usd = round(statistics.median(quotes["BTC"]), 2)
        eth_usd = round(statistics.median(quotes["ETH"]), 2)
        sol_usd = round(statistics.median(quotes["SOL"]), 2)
        prices = {
            "source": f"Consensus ({len(active_sources)}/7: {', '.join(active_sources)})",
            "active_venues": active_sources,
            "updated_at": int(now),
            "stale": False,
            "USD_KES": usd_kes,
            "BTC": {"usd": btc_usd, "kes": round(btc_usd * usd_kes, 2), "change_24h": btc_chg},
            "ETH": {"usd": eth_usd, "kes": round(eth_usd * usd_kes, 2), "change_24h": eth_chg},
            "SOL": {"usd": sol_usd, "kes": round(sol_usd * usd_kes, 2), "change_24h": 0.0},
            "USDT": {"usd": 1.0, "kes": usd_kes, "change_24h": 0.0}
        }
        _PRICE_CACHE["ts"] = now
        _PRICE_CACHE["data"] = prices
        return prices

    if _PRICE_CACHE["data"] and (now - _PRICE_CACHE["ts"]) < 300:
        cached = dict(_PRICE_CACHE["data"])
        cached["stale"] = True
        return cached
    if require_fresh:
        raise HTTPException(status_code=503, detail="All 7 market feeds temporarily unreachable. Please retry shortly.")
    return {
        "source": "Offline", "active_venues": [], "updated_at": int(now), "stale": True,
        "USD_KES": usd_kes,
        "BTC": {"usd": 0.0, "kes": 0.0, "change_24h": 0.0},
        "ETH": {"usd": 0.0, "kes": 0.0, "change_24h": 0.0},
        "SOL": {"usd": 0.0, "kes": 0.0, "change_24h": 0.0},
        "USDT": {"usd": 1.0, "kes": usd_kes, "change_24h": 0.0}
    }
