import math
from datetime import datetime, date
LOSS_SESSION_SHRINK_FACTOR = 0.85  # Shrink premium budget further after a losing session


def ema(values, period):
    if not values:
        return []
    if len(values) < period:
        return [sum(values) / len(values)] * len(values)
    multiplier = 2 / (period + 1)
    res = [sum(values[:period]) / period]
    for val in values[period:]:
        res.append((val - res[-1]) * multiplier + res[-1])
    # Pad the beginning so length matches values
    padding = [res[0]] * (period - 1)
    return padding + res


def momentum(closes, lookback):
    if not closes or len(closes) <= lookback:
        return 0.0
    return closes[-1] - closes[-1 - lookback]


def realized_vol(closes):
    if len(closes) < 2:
        return 0.0
    returns = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        curr = closes[i]
        if prev <= 0 or curr <= 0:
            returns.append(0.0)
        else:
            returns.append(math.log(curr / prev))
    if not returns:
        return 0.0
    mean_r = sum(returns) / len(returns)
    var = sum((r - mean_r) ** 2 for r in returns) / len(returns)
    return math.sqrt(var) * math.sqrt(252)


def trend_direction(closes):
    if not closes or len(closes) < 48:
        return {
            "direction": 0,
            "strength": 0.0,
            "fast_ema": 0.0,
            "slow_ema": 0.0,
            "momentum": 0.0,
            "volatility": 0.0,
        }

    fast_arr = ema(closes, 12)
    slow_arr = ema(closes, 48)
    fast = fast_arr[-1]
    slow = slow_arr[-1]
    mom = momentum(closes, 24)
    vol = realized_vol(closes)

    ema_gap = fast - slow
    gap_threshold = max(vol * slow * 0.005, 1e-8)

    direction = 0
    if abs(ema_gap) > gap_threshold:
        if ema_gap > 0 and mom > 0:
            direction = 1
        elif ema_gap < 0 and mom < 0:
            direction = -1

    strength = min(abs(ema_gap) / (gap_threshold * 5 + 1e-8), 1.0)

    return {
        "direction": direction,
        "strength": strength,
        "fast_ema": fast,
        "slow_ema": slow,
        "momentum": mom,
        "volatility": vol,
    }


def pick_contract(instruments, spot, direction, min_expiry_iso):
    if direction == 0:
        return None
    
    target_type = "call" if direction > 1 or direction == 1 else "put"
    
    try:
        min_exp_date = date.fromisoformat(min_expiry_iso)
    except ValueError:
        min_exp_date = None

    best_inst = None
    min_dist = float("inf")

    for inst in instruments:
        if not inst.get("tradable", True):
            continue
        if inst.get("option_type", "").lower() != target_type:
            continue

        exp_str = inst.get("expiration", "")
        try:
            exp_date = date.fromisoformat(exp_str[:10])
        except ValueError:
            continue

        if min_exp_date and exp_date < min_exp_date:
            continue

        strike = float(inst.get("strike", 0))
        if strike <= 0:
            continue

        moneyness = abs(strike - spot) / spot
        if moneyness > 0.06:
            continue

        if moneyness < min_dist:
            min_dist = moneyness
            best_inst = inst

    return best_inst


def premium_budget(equity, open_premium):
    total_cap = equity * 0.025
    remaining = total_cap - open_premium
    return max(0.0, remaining)


def slice_qty(total_qty, slices, step):
    if slices <= 0 or total_qty <= 0:
        return []
    
    raw_slice = total_qty / slices
    # Round down to step
    step_dec = str(step)
    if "." in step_dec:
        decimals = len(step_dec.split(".")[1])
    else:
        decimals = 0

    res = []
    allocated = 0.0
    for i in range(slices - 1):
        q = math.floor(raw_slice / step) * step
        # fix floating point issues
        q = round(q, decimals)
        if q > 0:
            res.append(q)
            allocated += q

    last_q = total_qty - allocated
    last_q = math.floor(last_q / step) * step
    last_q = round(last_q, decimals)
    if last_q > 0:
        res.append(last_q)

    return [r for r in res if r > 0]


def exit_decision(entry_premium, mark_premium):
    if entry_premium <= 0:
        return "hold"
    pnl_pct = (mark_premium - entry_premium) / entry_premium
    if pnl_pct >= 0.60:
        return "take"
    elif pnl_pct <= -0.45:
        return "stop"
    return "hold"


def occ_symbol(underlying, expiry_date, option_type, strike):
    # expiry_date format expected: YYYY-MM-DD or datetime
    if isinstance(expiry_date, str):
        dt = date.fromisoformat(expiry_date[:10])
    elif isinstance(expiry_date, datetime):
        dt = expiry_date.date()
    else:
        dt = expiry_date

    yy = dt.strftime("%y")
    mm = dt.strftime("%m")
    dd = dt.strftime("%d")
    
    opt_char = "C" if option_type.upper().startswith("C") else "P"
    
    # Strike is multiplied by 1000 and zero-padded to 8 digits
    strike_int = int(round(float(strike) * 1000))
    strike_str = f"{strike_int:08d}"
    
    under = underlying.upper().strip()
    return f"{under}{yy}{mm}{dd}{opt_char}{strike_str}"
