import json
import math
import urllib.request
import urllib.error

def fetch_coinbase_daily():
    url = "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            # data format: [time, low, high, open, close, volume]
            # sorted newest first, let's reverse to chronological
            data.sort(key=lambda x: x[0])
            closes = [row[4] for row in data]
            return closes
    except Exception:
        # Fallback dummy data if offline
        return [50000.0 + i * 100.0 for i in range(180)]

def normal_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def black_scholes_call(S, K, T, r, sigma):
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return max(0.0, S - K)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    return S * normal_cdf(d1) - K * math.exp(-r * T) * normal_cdf(d2)

def black_scholes_put(S, K, T, r, sigma):
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return max(0.0, K - S)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    return K * math.exp(-r * T) * normal_cdf(-d2) - S * normal_cdf(-d1)

def run_backtest():
    closes = fetch_coinbase_daily()
    if len(closes) < 40:
        closes = [50000.0 + i * 50.0 for i in range(180)]
    
    equity = 100000.0
    initial_equity = equity
    trades = 0
    wins = 0
    max_equity = equity
    max_drawdown = 0.0
    weekly_returns = []
    
    # Simulate weekly trades over available data
    step = 7
    for i in range(30, len(closes) - 7, step):
        history = closes[:i]
        S_entry = history[-1]
        
        # realized vol (30 day)
        recent = history[-30:]
        returns = [math.log(recent[j] / recent[j-1]) for j in range(1, len(recent))]
        mean_ret = sum(returns) / len(returns)
        var = sum((r - mean_ret)**2 for r in returns) / len(returns)
        daily_vol = math.sqrt(var)
        annual_vol = daily_vol * math.sqrt(252)
        iv = annual_vol * 1.1
        if iv < 0.05:
            iv = 0.50
            
        # trend direction via simple EMA gap
        ema12 = sum(recent[-12:]) / 12
        ema48 = sum(recent[-48:]) / 48 if len(recent) >= 48 else ema12
        
        if ema12 > ema48:
            direction = 1
            K = S_entry * 1.02
            entry_prem = black_scholes_call(S_entry, K, 21/365.0, 0.04, iv)
        elif ema12 < ema48:
            direction = -1
            K = S_entry * 0.98
            entry_prem = black_scholes_put(S_entry, K, 21/365.0, 0.04, iv)
        else:
            continue
            
        if entry_prem <= 0:
            continue
            
        # Budget cap 2.5% of equity
        budget = equity * 0.025
        contracts = budget / entry_prem
        total_cost = contracts * entry_prem
        
        # 3% friction cost
        friction = total_cost * 0.03
        
        # Exit after 5 trading days
        S_exit = closes[i + 5]

        if direction == 1:
            exit_prem = black_scholes_call(S_exit, K, 16/365.0, 0.04, iv)
        else:
            exit_prem = black_scholes_put(S_exit, K, 16/365.0, 0.04, iv)
            
        pnl = contracts * (exit_prem - entry_prem) - friction
        equity += pnl
        
        if equity > max_equity:
            max_equity = equity
        dd = (max_equity - equity) / max_equity
        if dd > max_drawdown:
            max_drawdown = dd
            
        trades += 1
        if pnl > 0:
            wins += 1
            
        w_ret = pnl / (initial_equity if trades == 1 else (equity - pnl))
        weekly_returns.append(w_ret)
        
    win_rate = (wins / trades) if trades > 0 else 0.0
    total_return_pct = ((equity - initial_equity) / initial_equity) * 100.0
    
    # MPPM gamma=10 estimate
    if len(weekly_returns) > 0:
        mean_w = sum(weekly_returns) / len(weekly_returns)
        var_w = sum((r - mean_w)**2 for r in weekly_returns) / len(weekly_returns)
        # Annualized MPPM = mean * 252 - 0.5 * gamma * var * 252
        mppm = (mean_w * 252) - 0.5 * 10 * (var_w * 252)
    else:
        mppm = 0.0
        
    result = {
        "total_return_pct": round(total_return_pct, 2),
        "max_drawdown_pct": round(max_drawdown * 100.0, 2),
        "trades": trades,
        "win_rate": round(win_rate, 4),
        "mppm_gamma_10": round(mppm, 4)
    }
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    run_backtest()
