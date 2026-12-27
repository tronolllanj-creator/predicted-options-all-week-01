# -*- coding: utf-8 -*-

import os
import sys
import json
import time
import logging
import urllib.request
import urllib.error
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN

from strategy import (
    ema,
    momentum,
    realized_vol,
    trend_direction,
    pick_contract,
    premium_budget,
    slice_qty,
    exit_decision,
    occ_symbol,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger('WillowThetaGuard')

BROWSER_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/120.0.0.0 Safari/537.36'
)


class BotConfig:
    def __init__(self):
        self.api_key = os.environ.get('CT_API_KEY', '')
        self.race_commit8 = os.environ.get('RACE_COMMIT8', '00000000')
        self.api_url = os.environ.get('PREDICTED_API_URL', 'https://api.predicted.gg').rstrip('/')
        self.state_file = os.environ.get('STATE_FILE', 'bot_state.json')
        self.deadline_str = os.environ.get('DEADLINE_UTC', '2027-01-04T21:30:00Z')
        try:
            if self.deadline_str.endswith('Z'):
                clean_ds = self.deadline_str[:-1] + '+00:00'
            else:
                clean_ds = self.deadline_str
            self.deadline_dt = datetime.fromisoformat(clean_ds)
            if self.deadline_dt.tzinfo is None:
                self.deadline_dt = self.deadline_dt.replace(tzinfo=timezone.utc)
        except Exception:
            self.deadline_dt = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)


class BotState:
    def __init__(self, filepath):
        self.filepath = filepath
        self.counter = 1
        self.peak_equity = 100000.0
        self.pause_until = 0.0
        self.fills_count = 0
        self.last_cycle_time = 0.0
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.counter = int(data.get('counter', 1))
                    self.peak_equity = float(data.get('peak_equity', 100000.0))
                    self.pause_until = float(data.get('pause_until', 0.0))
                    self.fills_count = int(data.get('fills_count', 0))
                    self.last_cycle_time = float(data.get('last_cycle_time', 0.0))
            except Exception as e:
                logger.warning(f'Failed to load state file: {e}')

    def save(self):
        try:
            data = {
                'counter': self.counter,
                'peak_equity': self.peak_equity,
                'pause_until': self.pause_until,
                'fills_count': self.fills_count,
                'last_cycle_time': self.last_cycle_time,
            }
            with open(self.filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f'Failed to save state file: {e}')


def http_get_json(url, headers=None, timeout=10):
    if headers is None:
        headers = {}
    if 'User-Agent' not in headers:
        headers['User-Agent'] = BROWSER_UA
    req = urllib.request.Request(url, headers=headers, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode('utf-8'))
    except Exception as e:
        logger.debug(f'GET {url} failed: {e}')
    return None


def http_post_json(url, payload, headers=None, timeout=10):
    if headers is None:
        headers = {}
    if 'User-Agent' not in headers:
        headers['User-Agent'] = BROWSER_UA
    if 'Content-Type' not in headers:
        headers['Content-Type'] = 'application/json'
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status in (200, 201, 202):
                return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as he:
        try:
            err_body = he.read().decode('utf-8')
            logger.error(f'POST {url} HTTPError {he.code}: {err_body}')
        except Exception:
            logger.error(f'POST {url} HTTPError {he.code}')
    except Exception as e:
        logger.error(f'POST {url} failed: {e}')
    return None


def fetch_coinbase_candles(product_id):
    url = f'https://api.exchange.coinbase.com/products/{product_id}/candles?granularity=3600'
    data = http_get_json(url)
    if isinstance(data, list):
        closes = []
        # Coinbase returns newest first: [time, low, high, open, close, volume]
        for row in reversed(data):
            if len(row) > 4:
                try:
                    closes.append(float(row[4]))
                except Exception:
                    pass
        return closes
    return []


def fetch_stooq_closes(symbol):
    url = f'https://stooq.com/q/d/l/?s={symbol}&i=d'
    req = urllib.request.Request(url, headers={'User-Agent': BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            lines = resp.read().decode('utf-8').splitlines()
            closes = []
            for line in lines[1:]:
                parts = line.split(',')
                if len(parts) >= 5:
                    try:
                        closes.append(float(parts[4]))
                    except Exception:
                        pass
            return closes
    except Exception as e:
        logger.debug(f'Stooq fetch {symbol} failed: {e}')
    return []


def fetch_deribit_ticker(instrument_name):
    url = f'https://www.deribit.com/api/v2/public/ticker?instrument_name={instrument_name}'
    data = http_get_json(url)
    if isinstance(data, dict) and 'result' in data:
        return data['result']
    return None


def fetch_instruments(api_url, underlying):
    url = f'{api_url}/v1/instruments?asset_class=option&underlying={underlying}&limit=500'
    data = http_get_json(url)
    if isinstance(data, dict) and 'items' in data:
        return data['items']
    elif isinstance(data, list):
        return data
    return []


def fetch_account(api_url, api_key):
    headers = {}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    data = http_get_json(f'{api_url}/v1/account', headers=headers)
    if isinstance(data, dict):
        if 'equity' in data:
            try:
                return float(data['equity'])
            except Exception:
                pass
        if 'cash' in data:
            try:
                return float(data['cash'])
            except Exception:
                pass
    return 100000.0


def fetch_positions(api_url, api_key):
    headers = {}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    data = http_get_json(f'{api_url}/v1/positions', headers=headers)
    if isinstance(data, dict) and 'items' in data:
        return data['items']
    elif isinstance(data, list):
        return data
    return []


def place_order(api_url, api_key, commit8, state, symbol, side, qty, dry_run=False):
    client_order_id = f'mf1.{commit8}.{state.counter}'
    state.counter += 1
    qty_str = format(Decimal(str(qty)).quantize(Decimal('0.0001'), rounding=ROUND_DOWN)).rstrip('0').rstrip('.')
    
    payload = {
        'client_order_id': client_order_id,
        'symbol': symbol,
        'asset_class': 'option',
        'side': side,
        'qty': qty_str,
        'type': 'market',
        'time_in_force': 'day'
    }
    
    logger.info(f'ORDER [{side.upper()}] symbol={symbol} qty={qty_str} cid={client_order_id} dry_run={dry_run}')
    
    if dry_run:
        return {'status': 'dry_run', 'client_order_id': client_order_id}
        
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
        
    res = http_post_json(f'{api_url}/v1/orders', payload, headers=headers)
    if res:
        state.fills_count += 1
        return res
    return None


is_nyse_open_cached = None
def is_nyse_regular_session():
    now_ny = datetime.now(timezone.utc).astimezone(timezone(timedelta_hours=-5) if 'timedelta_hours' in globals() else timezone.utc)
    # Simple check for US Eastern time 9:30 - 16:00 Mon-Fri
    try:
        from zoneinfo import ZoneInfo
        ny_time = datetime.now(timezone.utc).astimezone(ZoneInfo('America/New_York'))
    except Exception:
        # Fallback approximation: UTC minus 5 hours
        utc_now = datetime.now(timezone.utc)
        ny_time = utc_now.replace(hour=(utc_now.hour - 5) % 24)
        
    if ny_time.weekday() >= 5:
        return False
    t = ny_time.time()
    from datetime import time as dtime
    return dtime(9, 30) <= t <= dtime(16, 0)


def run_cycle(config, state, dry_run=False):
    now = time.time()
    state.last_cycle_time = now
    
    # Check pause until
    if now < state.pause_until:
        logger.info(f'Bot paused due to peak equity guard until {state.pause_until}')
        return
        
    equity = fetch_account(config.api_url, config.api_key)
    if equity > state.peak_equity:
        state.peak_equity = equity
        
    # Peak equity guard: if equity falls more than 1.5% below peak
    if equity < state.peak_equity * 0.985:
        logger.warning(f'Peak equity guard triggered! Equity {equity} < peak {state.peak_equity} * 0.985')
        state.pause_until = now + 86400
        flatten_all(config, state, dry_run=dry_run)
        state.save()
        return
        
    # Check deadline proximity (60 minutes before)
    time_to_deadline = config.deadline_dt.timestamp() - now
    is_flatten_phase = time_to_deadline <= 3600
    
    positions = fetch_positions(config.api_url, config.api_key)
    
    if is_flatten_phase:
        logger.info('Within 60 minutes of deadline. Flattening all positions.')
        flatten_all(config, state, dry_run=dry_run)
        state.save()
        return
        
    # Fetch market data and compute trends
    btc_closes = fetch_coinbase_candles('BTC-USD')
    eth_closes = fetch_coinbase_candles('ETH-USD')
    spy_closes = fetch_stooq_closes('spy.us')
    qqq_closes = fetch_stooq_closes('qqq.us')
    
    trends = {
        'BTC-USD': trend_direction(btc_closes) if btc_closes else {'direction': 0},
        'ETH-USD': trend_direction(eth_closes) if eth_closes else {'direction': 0},
        'SPY': trend_direction(spy_closes) if spy_closes else {'direction': 0},
        'QQQ': trend_direction(qqq_closes) if qqq_closes else {'direction': 0},
    }
    
    # Estimate open premium per underlying from positions
    open_premium_map = {'BTC-USD': 0.0, 'ETH-USD': 0.0, 'SPY': 0.0, 'QQQ': 0.0}
    total_open_premium = 0.0
    
    for p in positions:
        sym = p.get('symbol', '')
        try:
            qty = float(p.get('qty', '0'))
        except Exception:
            qty = 0.0
        if qty == 0:
            continue
        avg_px = float(p.get('avg_entry_space', p.get('avg_entry_price', p.get('average_price', 0.0))))
        multiplier = 100.0 if ('SPY' in sym or 'QQQ' in sym or sym.startswith('SPY') or sym.startswith('QQQ')) else 1.0
        if 'BTC' in sym:
            multiplier = 1.0
        elif 'ETH' in sym:
            multiplier = 1.0
            
        prem = abs(qty) * avg_px * multiplier
        total_open_premium += prem
        
        for u in open_premium_map:
            if u in sym or (u == 'BTC-USD' and 'BTC' in sym) or (u == 'ETH-USD' and 'ETH' in sym):
                open_premium_map[u] += prem
                
    # Manage exits on existing positions (Take profit / Stop loss)
    for p in positions:
        sym = p.get('symbol', '')
        try:
            qty = float(p.get('qty', '0'))
        except Exception:
            qty = 0.0
        if qty <= 0:
            continue # only long options
            
        avg_px = float(p.get('avg_entry_space', p.get('avg_entry_price', p.get('average_price', 0.0))))
        if avg_px <= 0:
            continue
            
        # Get mark price if Deribit
        mark_px = avg_px
        if '_' in sym:  # Deribit option symbol like BTC_USDC-...
            ticker = fetch_deribit_ticker(sym)
            if ticker and 'mark_price' in ticker:
                try:
                    mark_px = float(ticker['mark_price'])
                except Exception:
                    pass
                    
        decision = exit_decision(avg_px, mark_px)
        if decision in ('take', 'stop'):
            logger.info(f'Exit decision {decision} for position {sym} (avg={avg_px}, mark={mark_px})')
            multiplier = 1.0
            step = 0.02 if 'BTC' in sym else (0.2 if 'ETH' in sym else 1.0)
            slices = slice_qty(qty, 2, step)
            for sq in slices:
                place_order(config.api_url, config.api_key, config.race_commit8, state, sym, 'sell', sq, dry_run=dry_run)
                
    # Check budget for new entries
    allowed_budget = premium_budget(equity, total_open_premium)
    if allowed_budget <= 0:
        logger.info('Premium budget fully utilized.')
        state.save()
        return
        
    orders_placed_this_cycle = 0
    max_orders_per_cycle = 6
    
    for underlying, trend in trends.items():
        direction = trend.get('direction', 0)
        if direction == 0:
            continue
            
        # Check per-underlying cap (1.2% of equity)
        underlying_cap = equity * 0.012
        if open_premium_map[underlying] >= underlying_cap:
            continue
            
        instruments = fetch_instruments(config.api_url, underlying)
        if not instruments:
            continue
            
        spot = 0.0
        if underlying == 'BTC-USD' and btc_closes:
            spot = btc_closes[0]
        elif underlying == 'ETH-USD' and eth_closes:
            spot = eth_closes[0]
        elif underlying == 'SPY' and spy_closes:
            spot = spy_closes[0]
        elif underlying == 'QQQ' and qqq_closes:
            spot = qqq_closes[0]
            
        if spot <= 0:
            continue
            
        min_expiry_iso = '2027-01-15' if underlying in ('SPY', 'QQQ') else '2027-01-25'
        contract = pick_contract(instruments, spot, direction, min_expiry_iso)
        if not contract:
            continue
            
        sym = contract.get('symbol', '')
        venue = contract.get('venue', 'deribit')
        
        # US listed options check: only during NYSE session
        if venue == 'us' and not is_nyse_regular_session():
            continue
            
        # Check quotes and spread for Deribit
        if venue != 'us':
            ticker = fetch_deribit_ticker(sym)
            if not ticker:
                continue
            best_bid = float(ticker.get('best_bid_price', 0))
            best_ask = float(ticker.get('best_ask_price', 0))
            mid = (best_bid + best_ask) / 2.0
            if mid <= 0 or best_ask <= 0 or best_bid <= 0:
                continue
            if (best_ask - best_bid) / mid > 0.05:
                continue  # Spread exceeds 5%
            entry_cost = best_ask
        else:
            # For US listed, use a placeholder or estimated mid
            entry_cost = 1.0
            
        # Allocate slice budget
        spend_target = min(allowed_budget * 0.5, underlying_cap - open_premium_map[underlying])
        if spend_target <= 0 or entry_cost <= 0:
            continue
            
        total_qty_to_buy = spend_target / entry_cost
        step = 0.02 if 'BTC' in sym else (0.2 if 'ETH' in sym else 1.0)
        if venue == 'us':
            step = 1.0
            
        slices = slice_qty(total_qty_to_buy, 4, step)
        for sq in slices:
            if orders_placed_this_cycle >= max_orders_per_cycle:
                break
            res = place_order(config.api_url, config.api_key, config.race_commit8, state, sym, 'buy', sq, dry_run=dry_run)
            if res:
                orders_placed_this_cycle += 1
                open_premium_map[underlying] += sq * entry_cost
                allowed_budget -= sq * entry_cost
                
    state.save()


def flatten_all(config, state, dry_run=False):
    positions = fetch_positions(config.api_url, config.api_key)
    for p in positions:
        sym = p.get('symbol', '')
        try:
            qty = float(p.get('qty', '0'))
        except Exception:
            qty = 0.0
        if qty > 0:
            step = 0.02 if 'BTC' in sym else (0.2 if 'ETH' in sym else 1.0)
            if 'SPY' in sym or 'QQQ' in sym or not '_' in sym:
                step = 1.0
            slices = slice_qty(qty, 4, step)
            for sq in slices:
                place_order(config.api_url, config.api_key, config.race_commit8, state, sym, 'sell', sq, dry_run=dry_run)


def main():
    config = BotConfig()
    state = BotState(config.state_file)
    
    dry_run = '--dry-run' in sys.argv
    once = '--once' in sys.argv
    
    logger.info(f'Starting Willow Theta Guard (dry_run={dry_run}, once={once})')
    
    if once:
        try:
            run_cycle(config, state, dry_run=dry_run)
        except Exception as e:
            logger.error(f'Error in single cycle: {e}')
        state.save()
        return
        
    while True:
        try:
            run_cycle(config, state, dry_run=dry_run)
        except Exception as e:
            logger.error(f'Error in main loop cycle: {e}')
        state.save()
        time.sleep(900)


if __name__ == '__main__':
    main()
