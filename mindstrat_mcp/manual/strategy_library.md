# MSF Strategy Library — Gold Standard Examples (MSF 1.1)

> Nine complete MSF 1.1 strategies, from the simplest shape to multi-leg, lot-based and auxiliary-driven trading. Use them as templates: adapt to the user's request, don't copy verbatim. Every example runs in live and gives the same record whether the strategy runs on every tick, three times per tick or only when something can change. Each one also runs in the app's backtest. The API is the reference in `mindstrat://msf/canon` §0; mechanics are explained in the rest of the canon.

## Index

1. **Example 1 — Scaled take-profits with a break-even**: EMA cross; half out at TP1, the rest at TP2, the stop moves to the entry when TP1 fills (`close(size_pct=…)`, `modify`).
2. **Example 2 — DCA with one take-profit per lot**: RSI dips buy lots; each lot exits at its own TP (`close(lot=…, tp_pct=…)`); a whole-position stop follows the average.
3. **Example 3 — Breakout triggers with a stop and a trailing**: Donchian breakout entries armed in the book on both sides (`buy`/`sell(when=…)`); the opposite trigger is cancelled on entry.
4. **Example 4 — A decision on a faster auxiliary's bar (`bar=`)**: trade ADA 1h when a BTC 15m bar closes with an impulse; one decision per BTC bar.
5. **Example 5 — Pyramid and partial in the book**: SuperTrend (talipp) entries; one pyramid leg on a trigger (`with_position=True`); a partial and a final take-profit that follow the average.
6. **Example 6 — DIY path-dependent indicator (Heikin-Ashi)**: a path-dependent indicator talipp lacks, built with `engine.persist` on closed bars only.
7. **Example 7 — DCA with periodic deposits**: fixed-amount buys on dips, a TP per lot, deposits on fixed days of the month (`engine.deposit`), and buys only while `engine.available` covers them.
8. **Example 8 — ATR trailing with a session window**: entries only inside a UTC session read from the bar's time (never the clock); an ATR-sized trailing in the book.
9. **Example 9 — A grid that re-arms itself**: entry triggers at fixed levels with `rearm=True`, a take-profit per lot and the daily order cap.

---

## Example 1 — Scaled take-profits with a break-even

MSF 1.1 · Library Example 1 — EMA cross entry at market; TP1/TP2/SL in the book; modify moves the stop to the entry when TP1 fills.

**Use case**: go long when the fast EMA crosses above the slow one. Half the position exits at TP1, the rest at TP2, and the stop moves to the entry price when TP1 fills.

```python msf-example:scaled_tp
import numpy as np
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "ema_fast": 12,
    "ema_slow": 34,
    "tp1_pct": 1.5,    # TP1: half of the position
    "tp2_pct": 3.5,    # TP2: the rest
    "sl_pct": 2.0,     # initial stop; moves to the entry when TP1 fills
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["ema_fast", "ema_slow"],   # two EMAs: fading memory, each length alone
    "epsilon": 1e-8,
    "auxiliary": {},
}


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    fast = ta.ema(data["close"], length=int(params["ema_fast"])).to_numpy()
    slow = ta.ema(data["close"], length=int(params["ema_slow"])).to_numpy()
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values

    for i in range(1, len(data)):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        if i < 2:
            continue
        # The decision, on the closed bars [i-1] and [i-2]: a market entry at the open of i.
        cross = fast[i - 1] > slow[i - 1] and fast[i - 2] <= slow[i - 2]
        if engine.is_flat and cross:
            engine.buy(signal="LONG")
        # The exits, in the book: they fire on the tick the price crosses their level.
        if not engine.is_flat:
            engine.close(size_pct=50, tp_pct=float(params["tp1_pct"]), signal="TP1")
            engine.close(tp_pct=float(params["tp2_pct"]), signal="TP2")
            engine.close(sl_pct=float(params["sl_pct"]), signal="SL")
            # The order first, then the modify: when TP1 fills, the SL moves to the entry.
            engine.modify("SL", when_filled="TP1", sl_at="entry")
    return {}
```

**What live does:**
1. **The entry.** The cross is seen on `[i-1]`, so the entry goes out on the first tick of bar `i`, at its price (or mid-bar, if a book exit leaves the position flat inside a bar where the cross still holds).
2. **The exits are armed in that same run.** `tp_pct` and `sl_pct` are computed from the `avg_cost` of that moment, which is already the entry's price. They stay fixed while the strategy requests the same thing: requesting them again on every run does not move them.
3. **TP1** sells 50% of what was open when it was armed, on the tick the price reaches its level, at that tick's price.
4. **The break-even.** TP1's fill applies the `modify`, and the SL moves to the entry price on that same tick. Here it cannot exit at once: TP1 fills above the entry.
5. **TP2 and SL** close what is left. When one exits, the other dies with the trade.

**In live's test harness:** 5 entries, 3 TP1, 2 TP2, 2 SL.

---

## Example 2 — DCA with one take-profit per lot

MSF 1.1 · Library Example 2 — RSI dips buy lots; close(lot=…, tp_pct=…) per lot; a whole-position stop from the average.

**Use case**: buy a lot every time the RSI crosses below a level, up to 4 lots. Each lot exits at its own TP, from its own price. A whole-position stop follows the average cost.

```python msf-example:dca_lots
import numpy as np
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "rsi_length": 14,
    "rsi_buy": 35.0,       # buy a lot when the RSI crosses below this level
    "max_lots": 4,
    "lot_tp_pct": 2.0,     # each lot exits at its own TP, from its own price
    "stop_pct": 6.0,       # whole-position stop, from the average cost
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["rsi_length"],   # RSI: Wilder smoother of per-bar gains and losses, the one that sets epsilon
    "epsilon": 1e-8,
    "auxiliary": {},
}


def open_lots(engine):
    """Executed buys with something still open: each one is a lot."""
    return [r for r in engine.entries
            if r["type"] == "buy" and r["status"] == "executed" and r["remaining"]]


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    rsi = ta.rsi(data["close"], length=int(params["rsi_length"])).to_numpy()
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values
    level = float(params["rsi_buy"])

    for i in range(1, len(data)):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        if i < 2:
            continue
        crosses = rsi[i - 1] < level <= rsi[i - 2]
        if crosses and len(open_lots(engine)) < int(params["max_lots"]):
            engine.buy(signal="DCA")
        if not engine.is_flat:
            # One TP per lot: the lot's id comes from engine.entries, never from a local variable.
            for lot in open_lots(engine):
                engine.close(lot=lot["id"], tp_pct=float(params["lot_tp_pct"]), signal="TP")
            # The whole-position stop follows the average: the request changes with every buy.
            engine.close(sl=engine.avg_cost * (1 - float(params["stop_pct"]) / 100), signal="STOP")
    return {}
```

**What live does:**
1. **Every buy is a lot** (`remaining` > 0 in `engine.entries`). The strategy reads the open lots from the record on every run and never keeps them in variables.
2. **`close(lot=…, tp_pct=…)`** arms an exit of that lot, with the percent from the lot's price. It closes only that lot, and its record says which one in `lots`. They are all named `TP`: there is one per anchor.
3. **The stop follows the average.** `sl=engine.avg_cost * …` changes with every buy, so the request changes and the order is replaced. An `sl_pct` would not: it stays fixed while the request is the same.
4. **When the stop exits** it closes everything open, and the lots' TPs die with their lots.
5. **It can buy mid-bar.** `open_lots` counts what is open at the moment of the run. With 4 lots open, if a lot's TP or the stop exits mid-bar and the cross on `[i-1]` still holds, the run of that tick buys a new lot there, at that tick's price. To buy only at the open, count lots from records of earlier bars.

**In live's test harness:** 18 buys, 7 lot TPs, 3 stops.

---

## Example 3 — Breakout triggers with a stop and a trailing

MSF 1.1 · Library Example 3 — Donchian breakout entries armed in the book on both sides; cancel the opposite trigger on entry; SL + trailing.

**Use case**: while flat, arm a buy if the price breaks the Donchian channel's top and a sell if it breaks the bottom. On entry, cancel the other one and arm a stop and a trailing.

```python msf-example:breakout
import numpy as np
import pandas as pd
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "channel": 24,          # Donchian channel bars
    "sl_pct": 1.5,
    "trailing_pct": 2.0,
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": ["channel"],   # the high and low of the last `channel` bars: finite memory
    "wilder_lengths": [],
    "epsilon": 1e-8,
    "auxiliary": {},
}


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    channel = int(params["channel"])
    upper = data["high"].rolling(channel).max().to_numpy()
    lower = data["low"].rolling(channel).min().to_numpy()
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values

    for i in range(1, len(data)):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        if np.isnan(upper[i - 1]):
            continue
        if engine.is_flat:
            # Entry triggers from the closed bars' channel: they fire on the tick the price breaks.
            # When the channel changes, the order is replaced.
            engine.buy(when=engine.above(float(upper[i - 1])), signal="BREAKOUT_UP")
            engine.sell(when=engine.below(float(lower[i - 1])), signal="BREAKOUT_DOWN")
        else:
            # An entry trigger has no anchor: the other side is still armed. If it fired with the
            # position open it would be an entry against the position (safe mode).
            engine.cancel("BREAKOUT_DOWN" if engine.is_long else "BREAKOUT_UP")
            # This runs on the entry's tick: the SL and the trailing are armed there.
            engine.close(sl_pct=float(params["sl_pct"]), signal="SL")
            engine.close(trailing_pct=float(params["trailing_pct"]), signal="TRAILING")
    return {}
```

**What live does:**
1. **Both entries live in the book** while flat. The level comes from the closed bars: when the channel changes, the request changes and the order is replaced, keeping its place in the book.
2. **One fires on the tick the price crosses its level,** at market, at that tick's price.
3. **The strategy runs on that same tick:** it sees the position open, cancels the other entry and arms the SL and the trailing, which are evaluated against that same tick.
4. **The other entry must be cancelled.** If it fired, it would be an entry against the position: safe mode in live, `EngineError` in the backtest.
5. **The trailing** starts at the entry price. On every tick it is checked first and then its extreme moves.

**In live's test harness:** 34 long and 13 short entries; 30 trailing exits and 16 SL exits.

**After a stop, the breakout is taken again on a later bar.** Each trigger fires once per bar (no `rearm`): if the SL fires on the bar of the entry, the strategy, now flat, requests `BREAKOUT_UP` again, but it is not armed until the next bar. That keeps live and the backtest on the same trades.

---

## Example 4 — A decision on a faster auxiliary's bar (bar=)

MSF 1.1 · Library Example 4 — read data_aux's last row only on the forming row; bar=(key, open_time) for the auxiliary bar that just closed; guard the condition with the position.

**Use case**: trade an asset (for example ADA 1h) and watch BTC on a faster interval (for example 15m). With the trend in favor, buy when a BTC bar closes with a strong rise. Exit with a TP and a SL as one OCO.

```python msf-example:btc_impulse
import numpy as np
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "ema_trend": 50,
    "impulse_pct": 0.8,   # a BTC bar that rises this much or more
    "tp_pct": 2.0,
    "sl_pct": 1.0,
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {
    "btc": "BTCUSDT in the same market; faster than the strategy's interval (for example 15m)",
}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["ema_trend"],   # EMA: fading memory
    "epsilon": 1e-8,
    # BTC: only its last two closed bars, which the minimum window already gives; its own epsilon anyway.
    "auxiliary": {"btc": {"simple_windows": [], "wilder_lengths": [], "epsilon": 1e-8}},
}


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    ema = ta.ema(data["close"], length=int(params["ema_trend"])).to_numpy()
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values
    btc = data_aux.get("btc")
    n = len(data)

    for i in range(1, n):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        # Only on the forming row: the last row of data_aux["btc"] is the last BTC bar that closed.
        # In live the strategy runs when it closes, also in the middle of the primary bar.
        # A backtest has to cut data_aux at each run.
        if i == n - 1 and btc is not None and len(btc) >= 2 and engine.is_flat:
            bo = btc["open"].values
            bc = btc["close"].values
            bt = btc["open_time"].values
            # Only the BTC bar that closed within this primary bar (or right at its open): one the
            # strategy already saw on an earlier bar does not buy (aux_bar_past) and would only add
            # a not-executed record.
            btc_interval = int(bt[-1] - bt[-2])
            fresh = bt[-1] + btc_interval >= t[i]
            trend = c[i - 1] > ema[i - 1]
            if fresh and trend and bc[-1] >= bo[-1] * (1 + float(params["impulse_pct"]) / 100):
                # bar=: the key is that BTC bar. Requested again on another run, it does not repeat.
                engine.buy(signal="BTC_IMPULSE", bar=("btc", int(bt[-1])))
        if not engine.is_flat:
            engine.close(tp_pct=float(params["tp_pct"]), sl_pct=float(params["sl_pct"]), signal="EXIT")
    return {}
```

**What live does:**
1. **The strategy runs when each BTC bar closes,** also in the middle of the primary bar. `data_aux["btc"]` holds the bars closed by that moment, and the last one just closed.
2. **`bar=("btc", open_time)`:** the buy's key is that BTC bar. Two BTC impulse bars within the same primary bar are two requests; the same bar requested again does not repeat.
3. **It requests only the bar that just closed.** A bar the strategy already saw on an earlier primary bar does not buy (`aux_bar_past`), and requesting it only adds a not-executed record that stays in memory for the life of the strategy. The `fresh` condition prevents it.
   **A deferred buy:** an impulse bar that closes with the position open is not requested (`is_flat` is false). If the TP or the SL closes the position within the same primary bar, that tick's run still sees it as `fresh` and requests it: it is created, at the price after the exit.
4. **`engine.is_flat` guards the condition.** Without it, every impulse bar would add to the position.
5. **Warmup BTC bars and late ones do not buy** (`aux_bar_late`).
6. **`tp_pct` and `sl_pct` in the same request** form an OCO.

**Limits of the `fresh` condition:** it measures BTC's interval from the last two bars, so it does not work with monthly bars or with a gap in the auxiliary (use a parameter with the interval there). And on a primary bar with no trades, the BTC bar is seen only on the next one: there `fresh` is false and it skips a buy that would have been created. Hypothesis, not measured: it happens on illiquid markets.

**In live's test harness:** 34 entries, 16 TP, 17 SL. The harness gives BTC 4h bars (slower than the primary): it exercises `bar=` and the `fresh` condition, not the mid-bar run.

---

## Example 5 — Pyramid and partial in the book

MSF 1.1 · Library Example 5 — SuperTrend (talipp) entries; one pyramid leg on an entry trigger with with_position; TP1 partial and TP2 that follow the average; signal exit at market with the guard.

**Use case**: scale in and out of a trend trade.
- Entry at market on a SuperTrend flip in the direction of the slow EMA.
- One pyramid leg, as a trigger in the book, if the price moves `pyramid_pct` in favor of the first entry before any partial; once a partial exists, the trigger is cancelled. The pyramid is armed only when its level is below TP1 (`pyramid_pct < tp1_pct`): otherwise the price can only reach it after the partial.
- Half of the position at TP1 and the rest at TP2, both from the average cost, and a stop that follows the average.
- An exit at market on the opposite flip.

```python msf-example:pyramid_partial
import numpy as np
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any

from talipp.indicators import SuperTrend
from talipp.indicators.SuperTrend import Trend
from talipp.ohlcv import OHLCV

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "ema_slow":       20,
    "atr_period":     5,
    "atr_multiplier": 1.5,
    "pyramid_pct":    0.4,     # the pyramid fires this far in favor of the first entry
    "pyramid_size":   50.0,    # percent of the first entry's size
    "tp1_pct":        0.8,
    "tp2_pct":        1.6,
    "sl_pct":         0.8,
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["ema_slow",                    # EMA: fading memory
                       ("atr_period", "atr_period")],  # SuperTrend: its ATR, repeated (its trend state resets on each flip)
    "epsilon": 1e-8,
    "auxiliary": {},
}


def last_executed(engine):
    """Most recent executed operation in engine.entries, or None."""
    for r in reversed(engine.entries):
        if r["status"] == "executed":
            return r
    return None


def trade_records(engine):
    """Every record of the open trade (entries, closes, not-executed requests), oldest first."""
    if engine.is_flat:
        return []
    out, held = [], engine.qty
    tol = 1e-9 * max(engine.qty, 1e-12)
    for r in reversed(engine.entries):
        out.append(r)
        if r["type"] == "close":
            held += sum(r["lots"].values()) if r["lots"] else 0.0
        elif r["status"] == "executed":
            held -= r["size"]
            if held <= tol:
                break
    return out[::-1]


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    atr_len = int(params["atr_period"])
    atr_mult = float(params["atr_multiplier"])
    pyr = float(params["pyramid_pct"]) / 100.0
    pyr_size = float(params["pyramid_size"]) / 100.0
    tp1 = float(params["tp1_pct"]) / 100.0
    tp2 = float(params["tp2_pct"]) / 100.0
    sl = float(params["sl_pct"]) / 100.0

    ema_s = ta.ema(data["close"], length=int(params["ema_slow"])).to_numpy()

    st = engine.persist("st_obj", factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
    st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})

    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    tms = data["open_time"].values
    n = len(data)

    # talipp: closed bars only, with the reset after a window slide.
    n_closed = n - 1
    last_t = st_state["last_t"]
    if last_t > 0 and int(np.searchsorted(tms[:n_closed], last_t, side="right")) == 0:
        engine.custom.pop("st_obj", None)
        engine.custom.pop("st_state", None)
        st = engine.persist("st_obj", factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
        st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
        last_t = -1
    start = 0 if last_t < 0 else int(np.searchsorted(tms[:n_closed], last_t, side="right"))
    for k in range(start, n_closed):
        st.add(OHLCV(open=float(o[k]), high=float(h[k]), low=float(l[k]), close=float(c[k])))
    if n_closed > 0:
        st_state["last_t"] = int(tms[n_closed - 1])

    raw = list(st.output_values)
    raw = [None] * (n_closed - len(raw)) + raw if len(raw) < n_closed else raw[-n_closed:]
    raw.append(None)
    trend = np.array([(1.0 if v.trend == Trend.UP else -1.0) if v is not None else np.nan
                      for v in raw], dtype=np.float64)
    st_value = np.array([v.value if v is not None else np.nan for v in raw], dtype=np.float64)

    flip_up = np.r_[False, (trend[1:] == 1.0) & (trend[:-1] == -1.0)]
    flip_down = np.r_[False, (trend[1:] == -1.0) & (trend[:-1] == 1.0)]

    for i in range(1, n):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))

        # The exit on the opposite flip, at market, decided on [i-1]: only if the last executed
        # operation is from an earlier bar (live runs this bar more than once).
        last = last_executed(engine)
        can_manage = last is not None and int(last["time"]) < int(tms[i])
        if can_manage and engine.is_long and flip_down[i - 1]:
            engine.close(signal="FLIP_EXIT")
        elif can_manage and engine.is_short and flip_up[i - 1]:
            engine.close(signal="FLIP_EXIT")

        # Entries at market, decided on [i-1].
        if engine.is_flat and flip_up[i - 1] and c[i - 1] > ema_s[i - 1]:
            engine.buy(signal="LONG")
        elif engine.is_flat and flip_down[i - 1] and c[i - 1] < ema_s[i - 1]:
            engine.sell(signal="SHORT")

        if engine.is_flat:
            continue
        # The stages of the trade come from the record, never from counters.
        recs = trade_records(engine)
        legs = [r for r in recs if r["type"] in ("buy", "sell") and r["status"] == "executed"]
        partial_done = any(r["type"] == "close" and r["status"] == "executed" for r in recs)
        side = 1.0 if engine.is_long else -1.0
        avg = engine.avg_cost
        # The pyramid: a trigger that only adds to this position, requested while the trade has one
        # leg and no partial. Its level comes from the first entry's price.
        if legs and len(legs) == 1 and not partial_done and pyr < tp1:
            level = legs[0]["price"] * (1 + side * pyr)
            when = engine.above(level) if engine.is_long else engine.below(level)
            size = legs[0]["size"] * pyr_size
            if engine.is_long:
                engine.buy(when=when, with_position=True, size=size, signal="PYRAMID")
            else:
                engine.sell(when=when, with_position=True, size=size, signal="PYRAMID")
        elif partial_done:
            # Not requesting it does not remove it: an armed trigger stays until it fires,
            # its trade closes or it is cancelled.
            engine.cancel("PYRAMID")
        # The exits, from the average as a price: after the pyramid the request changes and they move.
        engine.close(size_pct=50, tp=avg * (1 + side * tp1), signal="TP1")
        engine.close(tp=avg * (1 + side * tp2), signal="TP2")
        engine.close(sl=avg * (1 - side * sl), signal="SL")

    return {
        "series": [
            {"name": "EMA slow", "type": "line", "pane": 0, "color": "#2962FF", "lineWidth": 1, "data": ema_s},
            {"name": "SuperTrend", "type": "line", "pane": 0, "color": "#26A69A", "lineWidth": 1, "data": st_value},
        ]
    }
```

**Notes for the agent:**
- **The stages come from the record.** `trade_records(engine)` returns every record of the open trade; `legs` are its executed entries, `partial_done` is true once the trade has an executed close. A rejected pyramid or a skipped entry can never desynchronize them.
- **The pyramid is a trigger, not a decision on `c[i-1]`.** It fires on the tick the price reaches `pyramid_pct` from the first entry. `with_position=True` makes it add only to this trade; it dies with the trade. Once executed, the trade has two legs and it is no longer requested.
- **Not requesting an order does not remove it.** Once the partial is in the record, the strategy cancels the pyramid: if it only stopped requesting it, the armed trigger could still fire after the partial.
- **The exits follow the average because they are prices.** `tp=avg * …` changes after the pyramid, so the requests change and the orders are replaced; `size_pct=50` is then recomputed on what is open. A `tp_pct` would stay fixed at the first entry's average.
- **On a tick that crosses both** TP1 and the pyramid level (a gap, or a coarse tick), the exit fires first and the pyramid enters after it, on the same tick and at the same price (exits before entry triggers); the cancel can only act from the next run. With fine ticks the price usually reaches the pyramid level first.
- **The flip exit is at market,** guarded by the earlier-bar check: it is a decision on the closed bar.

---

## Example 6 — DIY path-dependent indicator (Heikin-Ashi)

MSF 1.1 · Library Example 6 — a path-dependent indicator talipp lacks, computed on closed bars and cached by open_time; exits in the book.

**Use case**: the user asks for a path-dependent indicator that is neither safe in pandas-ta nor available in talipp — Heikin-Ashi, Renko, hysteresis stops, cumulative regime detectors.

**Why not `ta.ha()`**: pandas-ta computes Heikin-Ashi from the first row of the input. In live the input is a sliding window, so the first row moves and the values drift between runs. The recipe below computes each closed bar once from the previous one and caches it by `open_time`, so values are stable across runs; the forming bar has no value (NaN), like any path-dependent indicator.

```python msf-example:heikin_ashi
import pandas as pd
import numpy as np
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "tp_pct": 1.5,
    "sl_pct": 0.8,
    "ha_warmup_bars": 27,      # only sizes the live window: the seed of HA_open fades by half on each bar (0.5^27 < 1e-8)
}

strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}

warmup_spec: Dict[str, Any] = {
    "simple_windows": ["ha_warmup_bars"],   # a fading memory with a fixed factor (1/2): a parameter with its bars
    "wilder_lengths": [],
    "epsilon": 1e-8,
}


def trading_strategy(
    data: pd.DataFrame,
    data_aux: Dict[str, pd.DataFrame],
    params: Dict[str, Any],
    capital_cfg: Dict[str, Any],
    engine,
) -> Dict[str, Any]:

    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    tms = data["open_time"].values
    n = len(data)
    n_closed = n - 1                         # the forming bar is never part of the indicator

    # Cache keyed by open_time: computed once per closed bar, the same across live runs.
    ha_cache: Dict[int, tuple] = engine.persist("ha_cache", factory=dict)
    for k in range(n_closed):
        t_k = int(tms[k])
        if t_k in ha_cache:
            continue
        prev = ha_cache.get(int(tms[k - 1])) if k > 0 else None
        ha_open = (prev[0] + prev[3]) / 2.0 if prev is not None else (o[k] + c[k]) / 2.0
        ha_close = (o[k] + h[k] + l[k] + c[k]) / 4.0
        ha_cache[t_k] = (ha_open, max(h[k], ha_open, ha_close), min(l[k], ha_open, ha_close), ha_close)

    # Keep only the bars of the current window (bounded memory in live).
    window = set(int(t) for t in tms[:n_closed])
    for key in [key for key in ha_cache if key not in window]:
        del ha_cache[key]

    ha_open = np.array([ha_cache[int(t)][0] for t in tms[:n_closed]] + [np.nan], dtype=np.float64)
    ha_close = np.array([ha_cache[int(t)][3] for t in tms[:n_closed]] + [np.nan], dtype=np.float64)

    is_green = ha_close > ha_open
    is_red = ha_close < ha_open
    flip_to_green = np.r_[False, is_green[1:] & is_red[:-1]]
    flip_to_red = np.r_[False, is_red[1:] & is_green[:-1]]

    for i in range(1, n):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))
        if flip_to_green[i - 1] and engine.is_flat:
            engine.buy(signal="HA_FLIP_GREEN")
        elif flip_to_red[i - 1] and engine.is_flat:
            engine.sell(signal="HA_FLIP_RED")
        # TP and SL as one OCO in the book, from the entry price; the side sets their direction.
        if not engine.is_flat:
            engine.close(tp_pct=float(params["tp_pct"]), sl_pct=float(params["sl_pct"]), signal="TP_SL")

    return {
        "series": [
            {"name": "HA Open", "type": "line", "pane": 0, "color": "#999999", "lineWidth": 1, "data": ha_open},
            {"name": "HA Close", "type": "line", "pane": 0, "color": "#26A69A", "lineWidth": 2, "data": ha_close},
        ]
    }
```

### Adapting the recipe

1. **Cache in `persist`**, keyed by `open_time` (or a sequence number, or a state dict — whatever the indicator needs).
2. **Seed** the first bar without a cached predecessor with the indicator's start rule (Heikin-Ashi: `HA_open = (open + close) / 2`).
3. **Size the warmup** so the seed has faded by the first live bar: the live window starts at the first bar of the window, not at the start of the history. Heikin-Ashi halves the seed's weight on each bar, so 27 bars bring it under 1e-8; declare them with a parameter in `simple_windows`. Without a `warmup_spec` the live window is 2 bars, and the live colors differ from the backtest on the first bars.
4. **Recurse** over closed bars only: each new closed bar from the previous cached value.
5. **Leave the forming bar undefined** (NaN): never compute it from its partial values.
6. **Trim** the cache to the window, or it grows for the life of the strategy.

For Renko, the cached value per bar is the brick state (price, direction). For a hysteresis stop, it is (stop level, consecutive favorable bars).

**Cumulative indicators** (NVI, PVI, PVT): the cache is the running sum. A cumulative sum (NVI, PVI, PVT, OBV, AccuDist) never forgets where it started: live starts it at the window, the backtest at the history. Use it only relative to itself (vs its own moving average, or its change over N bars), never against a fixed level.

### Anti-patterns

- ❌ `ta.ha()` from pandas-ta: recomputed from the first row of a sliding window, so it drifts in live.
- ❌ Computing or caching the forming bar: its values change from one run to the next.
- ❌ Keeping only the last value when the signals are vectorized over the window.
- ❌ No cache trim: memory grows for as long as the strategy runs.

---

## Example 7 — DCA with periodic deposits

MSF 1.1 · Library Example 7 — fixed-amount buys on dips, a TP per lot in the book, deposits on fixed days of the month (`engine.deposit`), buys only while `engine.available` covers them.

**Use case**: dollar-cost averaging on a spot account that receives new money twice a month.
- Deposit `injection_usd` into the strategy's capital on days `injection_day_1` and `injection_day_2` of every month (UTC), once per date.
- Buy `buy_usd` when the close is `dip_pct` below its EMA, at most once every `min_bars_between` bars, only while the available capital covers it.
- Sell each lot at its own take-profit (`lot_tp_pct` above that lot's price), in the book.

The strategy's capital is its budget: the initial capital set in the app plus every deposit, plus or minus what its trades made. Nothing is kept in `persist`.

**Where each fact comes from**:
- **The engine's record:** the deposits already made (`engine.capital_moves`), the open lots and the last buy (`engine.entries`), and what can still be spent (`engine.available`).
- **The calendar reads the bar's time** (`open_time`), never the machine's clock.

```python msf-example:dca_budget
import pandas as pd
import numpy as np
import pandas_ta as ta
from datetime import datetime, timezone
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "ema_length":       50,
    "dip_pct":          1.0,
    "buy_usd":          25.0,
    "lot_tp_pct":       1.5,
    "min_bars_between": 12,
    "injection_usd":    50.0,
    "injection_day_1":  7,
    "injection_day_2":  22,
}

strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}

warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["ema_length"],                  # EMA: fading memory
    "epsilon": 1e-8,
}


def to_datetime(t: int, unit: str) -> datetime:
    """A bar's open_time as a UTC date: data of the bar, not the clock."""
    return datetime.fromtimestamp(t / (1000.0 if unit == "ms" else 1.0), tz=timezone.utc)


def injected_on(engine, day, unit: str) -> bool:
    """Whether the strategy already made its deposit on this UTC date. Read from the record,
    walking back from the newest move until an earlier date."""
    for m in reversed(engine.capital_moves):
        if to_datetime(int(m["time"]), unit).date() < day:
            return False
        if m["origin"] == "strategy" and m["signal"] == "INJECTION" and m["status"] == "executed":
            return True
    return False


def last_buy_time(engine):
    """The bar time of the last executed buy, or None."""
    for r in reversed(engine.entries):
        if r["type"] == "buy" and r["status"] == "executed":
            return int(r["time"])
    return None


def trading_strategy(
    data: pd.DataFrame,
    data_aux: Dict[str, pd.DataFrame],
    params: Dict[str, Any],
    capital_cfg: Dict[str, Any],
    engine,
) -> Dict[str, Any]:

    dip      = float(params["dip_pct"]) / 100.0
    buy_usd  = float(params["buy_usd"])
    min_gap  = int(params["min_bars_between"])
    days     = (int(params["injection_day_1"]), int(params["injection_day_2"]))

    ema = ta.ema(data["close"], length=int(params["ema_length"])).to_numpy()

    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    tms = data["open_time"].values
    n = len(data)
    unit = "ms" if int(tms[-1]) > 10**12 else "s"          # backtest: seconds; live: milliseconds
    bar_interval = int(tms[1] - tms[0]) if n > 1 else 0

    for i in range(1, n):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))
        t = int(tms[i])

        # The deposit: on its days of the month, once per date (the record says if it was made).
        day = to_datetime(t, unit).date()
        if day.day in days and not injected_on(engine, day, unit):
            engine.deposit(float(params["injection_usd"]), signal="INJECTION")

        # Each lot leaves at its own take-profit, in the book (one order per lot, all named LOT_TP).
        if not engine.is_flat:
            for r in engine.entries:
                if r["type"] == "buy" and r["status"] == "executed" and r["remaining"] > 0:
                    engine.close(lot=r["id"], tp_pct=float(params["lot_tp_pct"]), signal="LOT_TP")

        # Buy on a dip, spaced in time, while the available capital covers it.
        if np.isnan(ema[i - 1]):
            continue
        last_buy_t = last_buy_time(engine)
        spaced = last_buy_t is None or (t - last_buy_t) >= min_gap * bar_interval
        if spaced and max(0.0, engine.available) >= buy_usd and c[i - 1] <= ema[i - 1] * (1 - dip):
            engine.buy(size=buy_usd / float(o[i]), signal="DCA_BUY")

    return {
        "series": [
            {"name": "EMA", "type": "line", "pane": 0, "color": "#FF6D00", "lineWidth": 2, "data": ema},
        ]
    }
```

**Notes for the AI:**
- **The capital is the budget.** `engine.available` is the capital (the initial one, every deposit, what the trades made) minus what is invested at cost in the open lots. The engine computes it from its record; never keep a spent/received ledger.
- **A deposit is guarded against the record, once per date.** `engine.deposit` applies at once (a buy later in the same run already sees it), and the record keeps it in `engine.capital_moves`. Without the check, every bar of an injection day would deposit again.
- **Deposits on warmup bars do nothing** in live, like orders: the first deposit is on the first injection day after the strategy starts. The backtest has no warmup.
- **A lot sold earlier on this bar frees its cost at once,** so a buy can go out at that tick, mid-bar. That is valid in MSF 1.1: the backtest runs the strategy on that tick too.
- **The TP per lot is in the book:** it fires on the tick the price reaches it, with the percent from each lot's own price. A buy that was not executed (insufficient balance, exchange minimum) is not a lot and never gets a TP.
- **The capital is virtual:** a deposit moves no money on the exchange.
- **Units.** The time unit is detected from the data, so the calendar works in backtest (seconds) and in live (milliseconds).
- **Sizing.** `size = buy_usd / o[i]` sizes by amount at the bar's open, which is the price of the bar's first tick, where the buy goes out.
- **Spot.** Only `buy` and `close`.

---

## Example 8 — ATR trailing with a session window

MSF 1.1 · Library Example 8 — entries only inside a UTC session read from the bar's open_time (never the clock); an ATR-sized trailing and a stop in the book.

**Use case**: trade an EMA 9/21 cross only between 08:00 and 16:00 UTC, with a trailing stop of `atr_mult` ATRs and an initial stop.

```python msf-example:session_trailing
import numpy as np
import pandas as pd
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "ema_fast": 9,
    "ema_slow": 21,
    "atr_length": 14,
    "atr_mult": 2.0,          # trailing distance in ATRs
    "sl_pct": 1.5,            # initial stop
    "session_start": 8,       # UTC hour, inclusive
    "session_end": 16,        # UTC hour, exclusive
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["ema_fast", "ema_slow", "atr_length"],   # two EMAs, and the ATR (Wilder) of the stop
    "epsilon": 1e-8,
    "auxiliary": {},
}


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    fast = ta.ema(data["close"], length=int(params["ema_fast"])).to_numpy()
    slow = ta.ema(data["close"], length=int(params["ema_slow"])).to_numpy()
    atr = ta.atr(data["high"], data["low"], data["close"], length=int(params["atr_length"])).to_numpy()
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values
    unit = "ms" if int(t[-1]) > 10**12 else "s"
    # The hour of each bar, from its open_time: data of the bar, never the machine's clock.
    hours = pd.to_datetime(t, unit=unit, utc=True).hour.to_numpy()
    start, end = int(params["session_start"]), int(params["session_end"])

    for i in range(1, len(data)):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        if i < 2 or np.isnan(atr[i - 1]):
            continue
        in_session = start <= hours[i] < end            # the hour of the bar where the entry would go out
        cross_up = fast[i - 1] > slow[i - 1] and fast[i - 2] <= slow[i - 2]
        if engine.is_flat and in_session and cross_up:
            engine.buy(signal="SESSION_LONG")
        if engine.is_long:
            # The trailing distance is fixed at the entry: the ATR of the closed bar before the entry.
            entry_t = next((int(r["time"]) for r in reversed(engine.entries)
                            if r["type"] == "buy" and r["status"] == "executed"), None)
            k = int(np.searchsorted(t, entry_t)) if entry_t is not None else 0
            distance = float(atr[k - 1] if k >= 1 else atr[i - 1]) * float(params["atr_mult"])
            engine.close(trailing=distance, signal="TRAILING")
            engine.close(sl_pct=float(params["sl_pct"]), signal="SL")
    return {}
```

**What live does:**
1. **The session comes from the bar's time.** `hours[i]` is the hour of the bar where a market entry goes out (its first tick). The clock and `datetime.now()` are forbidden: they depend on when the strategy runs.
2. **The trailing distance is fixed per trade.** It is read from the ATR of the closed bar before the entry, found by the entry's time in `engine.entries` (searched in the window, which while in a position starts where it was at entry). A distance recomputed on every bar would change the request and replace the order on every bar — legal, but then it is no longer "2 ATR at entry".
3. **The trailing** starts at the entry price; on every tick it is checked, then its extreme moves.
4. **The SL and the trailing** are separate orders: whichever crosses first closes the whole position, and the other dies with the trade.

---

## Example 9 — A grid that re-arms itself

MSF 1.1 · Library Example 9 — entry triggers at fixed levels below an anchor, with rearm=True; a take-profit per lot; the daily order cap.

**Use case**: below an anchor price, place buy levels every `step_pct`. Each filled level sells at its own `lot_tp_pct`, and the level re-arms by itself when its own lot closes — without waiting for the other lots, also inside the same bar. That is the typical case where `rearm=True` is the right tool, and it comes with `engine.max_intraday_filled_orders`.

```python msf-example:grid
import numpy as np
import pandas as pd
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "step_pct": 1.0,          # distance between levels
    "lot_tp_pct": 1.5,        # each lot's take-profit, from its own price
    "max_daily_orders": 40,   # the safety brake: executed orders per UTC day
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": [],
    "epsilon": 1e-8,
    "auxiliary": {},
}

# One constant name per level: each level is its own decision.
LEVELS = ("G1", "G2", "G3", "G4", "G5")


def trading_strategy(data, data_aux, params, capital_cfg, engine):
    o = data["open"].values
    h = data["high"].values
    l = data["low"].values
    c = data["close"].values
    t = data["open_time"].values
    step = float(params["step_pct"]) / 100.0
    # rearm can re-enter on every whipsaw inside a bar: cap the day's executed orders.
    engine.max_intraday_filled_orders(int(params["max_daily_orders"]))

    # The anchor is the strategy's own decision: the close of the last bar it saw flat.
    grid = engine.persist("grid", factory=lambda: {"anchor": None, "last_t": -1})

    for i in range(1, len(data)):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(t[i]))
        bar_t = int(t[i - 1])
        if bar_t > grid["last_t"]:                    # once per closed bar
            if engine.is_flat:
                grid["anchor"] = float(c[i - 1])
            grid["last_t"] = bar_t
        if grid["anchor"] is None:
            continue
        anchor = grid["anchor"]
        # The levels: entry triggers that open or add, re-armed when their lot closes.
        for k, name in enumerate(LEVELS, start=1):
            engine.buy(when=engine.below(anchor * (1 - k * step)), rearm=True, signal=name)
        if not engine.is_flat:
            # A take-profit per lot, from the lot's own price.
            for r in engine.entries:
                if r["type"] == "buy" and r["status"] == "executed" and r["remaining"] > 0:
                    engine.close(lot=r["id"], tp_pct=float(params["lot_tp_pct"]), signal="GRID_TP")
    return {}
```

**What live does:**
1. **The anchor moves only while flat.** It is guarded by the last closed bar's time (`last_t`), so every run of the same bar sees the same anchor. With a position open it stays fixed, and so do the levels.
2. **Each level is an entry trigger** with its own constant name. Without `with_position` it opens a position or adds to it.
3. **`rearm=True`:** once a level executes, it re-arms by itself when its lot closes, without the strategy requesting it again. It re-arms at the end of the tick where the lot closes and can fire from the next tick, at the level it was requested with: that is why the anchor, and so the levels, stay fixed while in a position (point 1). Without `rearm`, a level would not re-buy until the whole grid closed.
4. **Each lot** exits at its own TP.
5. **The daily cap** (`engine.max_intraday_filled_orders`, `mindstrat://msf/canon` §6.12). Live sees every tick: in a market that whipsaws around a level inside one bar, a re-arming level can buy and sell many times, far more than a backtest that sees a few prices per bar. The cap stops a runaway: on reaching it, the book is cancelled, the grid is closed at market and nothing enters until the next UTC day; the strategy has nothing to handle, and it requests its levels again on the next day's runs. **Size it from the backtest:** count the executed orders of the busiest UTC day and set the cap well above it. The 40 here fits these 5 levels at 1 % / 1.5 %; do not copy it. It is cutting normal trading if it applied on any backtest day: a `MAX ORDERS` close, or an entry `not_executed` with reason `max_intraday_filled_orders` (`get_backtest_orders` shows both). Then raise it. In the Optimizer, keep `max_daily_orders` fixed: it is a brake, not an edge parameter.

**No stop, on purpose.** A stop in the book that closes the whole grid closes every lot, so every level re-arms at the end of that tick — with the price already below all of them. On the next tick they would all buy again, and the stop would fire again. To add a stop: decide it at market on the closed bar, `cancel` every level in the same run (a re-arming entry that is cancelled stops re-arming), close, and request the levels again only after the anchor has moved (read the stop's time from its record in `engine.entries`: it is a trading fact).

---

## Quick decision guide for the agent

| User request mentions… | Template |
|---|---|
| Several take-profits, a partial, a break-even, moving the stop | Example 1 |
| DCA, averaging down, a take-profit per entry | Example 2 |
| Breakout, "buy if it breaks", "sell if it loses", trailing | Example 3 |
| Stop and reverse | the recipe in `mindstrat://msf/canon` §6.11 |
| Another asset or a faster timeframe that triggers the entry (BTC → alts) | Example 4 |
| Pyramid, scale in, scale out | Example 5 |
| Heikin-Ashi, Renko, custom hysteresis stops, cumulative state not in talipp | Example 6 |
| Periodic deposits or withdrawals, buying within the available capital | Example 7 |
| Trading hours, sessions, an ATR trailing | Example 8 |
| Grid, ladder of limit-like buys (re-buys a level inside the bar) | Example 9: `rearm=True` with the daily cap |
| Re-enter after a stop, "take the breakout again" | `mindstrat://msf/canon` §6.11, "Re-entering after a stop": by default on the next bar, without `rearm` |
| "At most N trades per day" | count the day's entries in `engine.entries` (`mindstrat://msf/canon` §6.12) |
| "At most N orders per day", like TradingView's `strategy.risk.max_intraday_filled_orders` | `engine.max_intraday_filled_orders(N)`: a safety brake that cancels the book and closes at market (`mindstrat://msf/canon` §6.12) |
| A talipp path-dependent indicator (SuperTrend, ParabolicSAR, OBV, VWAP…) or a higher-timeframe filter | `mindstrat://msf/template`, and Example 5 |

For an indicator not in the catalog: a convergent one goes through pandas-ta; a path-dependent one not in talipp goes through the DIY recipe (Example 6).
