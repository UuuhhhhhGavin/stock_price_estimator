"""Probe Yahoo prices and options without publishing data or placing orders."""

import sys

import yfinance as yf


def main():
    tickers = ["AAPL", "MSFT", "NVDA", "JPM", "XOM"]
    print(f"yfinance {yf.__version__}", flush=True)
    prices = yf.download(tickers, period="6mo", progress=False, threads=False)
    available = []
    for ticker in tickers:
        try:
            close = prices["Close"][ticker].dropna()
            if not close.empty:
                available.append(ticker)
        except KeyError:
            pass
    print(f"Prices: {len(available)}/{len(tickers)} tickers ({', '.join(available)})", flush=True)
    try:
        stock = yf.Ticker("AAPL")
        expirations = stock.options
        if len(expirations) < 2:
            raise ValueError("fewer than two option expirations returned")
        chain = stock.option_chain(expirations[1])
        options_ok = not chain.calls.empty and not chain.puts.empty
        print(f"AAPL options: {len(chain.calls)} calls, {len(chain.puts)} puts", flush=True)
    except Exception as exc:
        print(f"AAPL options unavailable: {type(exc).__name__}: {exc}", flush=True)
        options_ok = False
    if len(available) != len(tickers) or not options_ok:
        print("Yahoo diagnostic failed; data collection is not fully available.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
