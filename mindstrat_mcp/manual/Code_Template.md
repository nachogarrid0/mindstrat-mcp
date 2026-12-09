import pandas as pd
import numpy as np
import pandas_ta as ta
from typing import Dict, Any

# Talipp imports — ONLY when using path-dependent indicators (here: SuperTrend).
from talipp.indicators import SuperTrend
from talipp.indicators.SuperTrend import Trend
from talipp.ohlcv import OHLCV

msf_version = "1.1"

# ── 1. PARAMETERS (user-tunable) ──
strategy_parameters: Dict[str, Any] = {
    "rsi_length": 14, "rsi_overbought": 70.0, "rsi_oversold": 30.0,   # convergent (pandas-ta)
    "atr_period": 14, "atr_multiplier": 3.0,                          # path-dependent (talipp SuperTrend)
    "macro_ema_period": 50,                                           # auxiliary filter
    "tp_pct": 2.0, "sl_pct": 1.0,                                     # risk, in the order book
}

# ── 2. CATEGORICAL OPTIONS (dropdowns; keys MUST match strategy_parameters) ──
strategy_options: Dict[str, Any] = {}   # e.g. {"ma_source": ["open","high","low","close","hl2","hlc3","ohlc4"]}

# ── 3. AUXILIARY DATASETS (slot declarations; {} when single-dataset) ──
auxiliary_datasets: Dict[str, str] = {
    "dataset_2": "Higher-timeframe trend filter (e.g. 4H of the same asset)",
}

# ── 4. WARMUP SPEC (only these 4 top-level keys; each indicator's memory, mindstrat://msf/canon §1.6) ──
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],                            # finite memory: SMA, Bollinger, Donchian, c[i - lookback]
    "wilder_lengths": ["rsi_length",                 # RSI: Wilder smoother of per-bar gains and losses
                       ("atr_period", "atr_period")],  # SuperTrend: its ATR, repeated (its trend state resets on each flip)
    "epsilon": 1e-8,                                 # 1e-6 still flips RSI thresholds now and then
    "auxiliary": {
        "dataset_2": {"simple_windows": [], "wilder_lengths": ["macro_ema_period"], "epsilon": 1e-8},   # EMA: fading memory; own epsilon, not inherited
    },
}


def last_executed(engine):
    """Most recent executed operation in engine.entries, or None (trading facts come from the engine)."""
    for r in reversed(engine.entries):
        if r["status"] == "executed":
            return r
    return None


def rsi_price(close, avg_gain, avg_loss, length, level):
    """Price at which the next close puts a Wilder RSI exactly at `level` (for the chart, mindstrat://msf/visualization §6.2)."""
    x = level / (100.0 - level)
    v = (length - 1) * (avg_loss * x - avg_gain)
    return np.where(v >= 0, close + v, close + v / x)


# ── 5. MAIN FUNCTION (5 params; engine MUST be 5th) ──
def trading_strategy(
    data: pd.DataFrame,
    data_aux: Dict[str, pd.DataFrame],
    params: Dict[str, Any],
    capital_cfg: Dict[str, Any],
    engine,
) -> Dict[str, Any]:

    # STEP 0: unpack
    rsi_len   = int(params["rsi_length"])
    rsi_ob    = float(params["rsi_overbought"])
    rsi_os    = float(params["rsi_oversold"])
    atr_len   = int(params["atr_period"])
    atr_mult  = float(params["atr_multiplier"])
    macro_len = int(params["macro_ema_period"])
    tp_pct    = float(params["tp_pct"])
    sl_pct    = float(params["sl_pct"])

    # STEP 0.1: validate essential auxiliaries (fail-explicit — never silently swap logic)
    if "dataset_2" not in data_aux or data_aux["dataset_2"].empty:
        raise ValueError("This strategy requires dataset_2 (higher-timeframe trend filter). "
                         "Select an auxiliary dataset in the UI.")

    # STEP 1: convergent indicators → LOCAL numpy arrays (NEVER data["col"]=... — breaks the optimizer)
    rsi_arr = ta.rsi(data["close"], length=rsi_len).to_numpy()
    # The RSI's thresholds as prices, for the chart: bar i's line comes from the closed bar i-1, so a
    # candle that closes above the overbought line is a candle whose RSI closed above rsi_ob.
    delta    = data["close"].diff()
    avg_gain = delta.clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
    avg_loss = (-delta).clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
    close_np = data["close"].to_numpy(dtype=np.float64)
    rsi_ob_price = np.r_[np.nan, rsi_price(close_np, avg_gain, avg_loss, rsi_len, rsi_ob)[:-1]]
    rsi_os_price = np.r_[np.nan, rsi_price(close_np, avg_gain, avg_loss, rsi_len, rsi_os)[:-1]]

    # STEP 2: auxiliary indicators (on the aux frame; aligned by CLOSE time in the loop — never merged)
    aux2         = data_aux["dataset_2"]
    aux2_t       = aux2["open_time"].to_numpy()
    aux2_step    = int(np.median(np.diff(aux2_t))) if len(aux2_t) > 1 else 0
    aux2_close_t = aux2_t + aux2_step      # when each aux bar CLOSES (an open aux bar's close is the future)
    aux2_close   = aux2["close"].to_numpy()
    aux2_ema     = ta.ema(aux2["close"], length=macro_len).to_numpy()

    # STEP 3: path-dependent indicator via engine.persist (SAME instance across live runs)
    st       = engine.persist("st_obj",   factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
    st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})

    # STEP 4: numpy extraction (OHLCV read-only views are free)
    o = data["open"].values;  h = data["high"].values
    l = data["low"].values;   c = data["close"].values
    tms = data["open_time"].values         # s in backtest, ms in live: never hardcode units
    n = len(data)

    # STEP 4.5: feed talipp — CLOSED BARS ONLY (forming-bar quarantine)
    n_closed = n - 1                       # exclude the forming bar (last row of data)
    last_t = st_state["last_t"]
    # MANDATORY — do NOT omit this block. Without it a live window-slide leaves the
    # talipp object with stale state → BT↔live divergence. Live-Readiness Audit dim 5 = ❌ if missing.
    if last_t > 0:                         # window-slid guard (live anomaly): reset if last_t fell out
        if int(np.searchsorted(tms[:n_closed], last_t, side="right")) == 0:
            engine.custom.pop("st_obj", None); engine.custom.pop("st_state", None)
            st       = engine.persist("st_obj",   factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
            st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
            last_t = -1
    if last_t < 0:                         # first run / post-reset: full warmup, closed bars only
        for i in range(n_closed):
            st.add(OHLCV(open=float(o[i]), high=float(h[i]), low=float(l[i]), close=float(c[i])))
        if n_closed > 0:
            st_state["last_t"] = int(tms[n_closed - 1])
    else:
        new_idx = int(np.searchsorted(tms[:n_closed], last_t, side="right"))
        if new_idx < n_closed:             # add only bars CLOSED since the last run
            for i in range(new_idx, n_closed):
                st.add(OHLCV(open=float(o[i]), high=float(h[i]), low=float(l[i]), close=float(c[i])))
            st_state["last_t"] = int(tms[n_closed - 1])
        # else: no new closed bars — no-op. NEVER st.update(forming bar).

    # STEP 4.6: build talipp arrays aligned to data (length n; forming slot = None → NaN)
    raw = list(st.output_values)           # length = n_closed
    raw = ([None] * (n_closed - len(raw)) + raw) if len(raw) < n_closed else raw[-n_closed:]
    raw.append(None)                       # forming-bar slot — indicator undefined, signal stays False
    trend    = np.array([(1.0 if v.trend == Trend.UP else -1.0) if v is not None else np.nan for v in raw], dtype=np.float64)
    st_value = np.array([v.value if v is not None else np.nan for v in raw], dtype=np.float64)
    st_up    = np.where(trend == 1.0, st_value, np.nan)    # chart: each side drawn only while it holds
    st_down  = np.where(trend == -1.0, st_value, np.nan)

    # STEP 5: vectorized signals (length n; trend[n-1] is NaN so flip_*[n-1] is False)
    flip_up   = np.r_[False, (trend[1:] ==  1.0) & (trend[:-1] == -1.0)]
    flip_down = np.r_[False, (trend[1:] == -1.0) & (trend[:-1] ==  1.0)]
    exit_long_signal  = rsi_arr > rsi_ob
    exit_short_signal = rsi_arr < rsi_os

    # STEP 6: bar loop (the engine API is the MSF API REFERENCE — nothing else exists)
    # Chart lines drawn only while a position is open: all NaN here, written at [i] only, never read.
    # One pair per side: a reversal on one bar would otherwise join the two positions' levels.
    tp_long  = np.full(n, np.nan, dtype=np.float64); sl_long  = np.full(n, np.nan, dtype=np.float64)
    tp_short = np.full(n, np.nan, dtype=np.float64); sl_short = np.full(n, np.nan, dtype=np.float64)
    for i in range(1, n):
        # on the forming bar, on_bar applies every book order the price crossed
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))

        # signal exits at market, decided on the closed bar [i-1]. Manage the position only if its last
        # executed operation is from an EARLIER bar: live runs this bar more than once.
        last = last_executed(engine)
        can_manage = last is not None and int(last["time"]) < int(tms[i])
        if can_manage and engine.is_long and exit_long_signal[i-1]:
            engine.close(signal="EXIT_LONG_RSI")
        elif can_manage and engine.is_short and exit_short_signal[i-1]:
            engine.close(signal="EXIT_SHORT_RSI")

        # auxiliary alignment: last aux bar CLOSED by the open of this bar (no look-ahead)
        j = int(np.searchsorted(aux2_close_t, tms[i], side="right")) - 1
        macro_bullish = (j >= 0) and (aux2_close[j] > aux2_ema[j])

        # entries at market, decided on [i-1]: out on this bar's first tick, or mid-bar after a book exit
        if flip_up[i-1] and engine.is_flat and macro_bullish:
            engine.buy(signal="BUY_FLIP_UP")
        elif flip_down[i-1] and engine.is_flat and (not macro_bullish):
            engine.sell(signal="SELL_FLIP_DOWN")

        # TP and SL in the order book, as one OCO, from the entry price (tp_pct/sl_pct follow the side).
        # Requested on every run while in a position: the same request changes nothing.
        if not engine.is_flat:
            engine.close(tp_pct=tp_pct, sl_pct=sl_pct, signal="TP_SL")
            if engine.is_long:                           # the levels the order holds, from the entry price
                tp_long[i]  = engine.avg_cost * (1 + tp_pct / 100)
                sl_long[i]  = engine.avg_cost * (1 - sl_pct / 100)
            else:
                tp_short[i] = engine.avg_cost * (1 - tp_pct / 100)
                sl_short[i] = engine.avg_cost * (1 + sl_pct / 100)

    # STEP 7: chart (mindstrat://msf/visualization) — draw what the decisions read: everything in price on
    #         the candles (pane 0), the RSI as the prices of its thresholds, orders only while they exist.
    #         NaN is a gap (never fillna(0)); a value with no price equivalent goes in its own pane.
    return {
        "series": [
            {"name": "SuperTrend up",   "type": "line", "pane": 0, "color": "#22C55E", "lineWidth": 2, "data": st_up},
            {"name": "SuperTrend down", "type": "line", "pane": 0, "color": "#EF4444", "lineWidth": 2, "data": st_down},
            {"name": f"RSI {rsi_ob:g}", "type": "line", "pane": 0, "color": "#F43F5E", "lineWidth": 1,
             "lineStyle": "dotted", "data": rsi_ob_price},
            {"name": f"RSI {rsi_os:g}", "type": "line", "pane": 0, "color": "#10B981", "lineWidth": 1,
             "lineStyle": "dotted", "data": rsi_os_price},
            {"name": "TP long",    "type": "line", "pane": 0, "color": "#F43F5E", "lineWidth": 2, "data": tp_long},
            {"name": "Stop long",  "type": "line", "pane": 0, "color": "#F97316", "lineWidth": 2, "data": sl_long},
            {"name": "TP short",   "type": "line", "pane": 0, "color": "#F43F5E", "lineWidth": 2, "data": tp_short},
            {"name": "Stop short", "type": "line", "pane": 0, "color": "#F97316", "lineWidth": 2, "data": sl_short},
        ],
    }
