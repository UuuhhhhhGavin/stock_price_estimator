import time
import requests
import yfinance as yf

TICKERS = ['AAPL', 'MSFT', 'NVDA', 'JPM', 'XOM', 'ADSK', 'ACN', 'APD', 'BSX', 'CVX']


def run(name, fn):
    t = time.time()
    try:
        print(f'[{name}] {fn()} ({time.time() - t:.1f}s)', flush=True)
    except Exception as e:
        print(f'[{name}] EXC {type(e).__name__}: {str(e)[:150]}', flush=True)


print('yfinance', yf.__version__)
run('ip', lambda: requests.get('https://api.ipify.org', timeout=10).text)
run('raw chart api', lambda: requests.get(
    'https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=5d&interval=1d',
    headers={'User-Agent': 'Mozilla/5.0'}, timeout=15).status_code)
run('raw chart api query2', lambda: requests.get(
    'https://query2.finance.yahoo.com/v8/finance/chart/AAPL?range=5d&interval=1d',
    headers={'User-Agent': 'Mozilla/5.0'}, timeout=15).status_code)
run('Ticker.history AAPL', lambda: len(yf.Ticker('AAPL').history(period='5d')))
run('download 10 tickers', lambda: yf.download(TICKERS, period='5d', progress=False, threads=False).shape)
run('download 10 tickers threaded', lambda: yf.download(TICKERS, period='5d', progress=False).shape)
run('options AAPL', lambda: yf.Ticker('AAPL').options[:2])
run('option_chain AAPL', lambda: len(yf.Ticker('AAPL').option_chain(yf.Ticker('AAPL').options[1]).calls))
run('Ticker.history x10 sequential', lambda: sum(len(yf.Ticker(t).history(period='5d')) for t in TICKERS))
run('download 50 chunk', lambda: yf.download(
    ['A', 'AAL', 'AAP', 'ABBV', 'ABNB', 'ABT', 'ACGL', 'ACN', 'ADBE', 'ADI', 'ADM', 'ADP', 'ADSK', 'AEE', 'AEP',
     'AES', 'AFL', 'AIG', 'AIZ', 'AJG', 'AKAM', 'ALB', 'ALGN', 'ALL', 'ALLE', 'AMAT', 'AMCR', 'AMD', 'AME',
     'AMGN', 'AMP', 'AMT', 'AMZN', 'ANET', 'AON', 'AOS', 'APA', 'APD', 'APH', 'APO', 'APTV', 'ARE', 'ARES',
     'ATO', 'AVB', 'AVGO', 'AVY', 'AWK', 'AXON', 'AXP'], period='5d', progress=False, threads=False).shape)
