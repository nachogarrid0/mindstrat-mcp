# Chart Format (MSF 1.1)
> How a strategy draws its chart. `trading_strategy` returns a dict with a `"series"` list; the app draws it on the candles and in panes below them, the same way in the Code Creator, the strategy detail and the detail of a live strategy (which re-runs the code over the live period to draw it). The live engine itself ignores the return value: the chart never changes a decision.

```python
return {"series": [ {...}, {...} ]}     # or {} when there is nothing to draw
```

> **CRITICAL**: `trading_strategy` returns ONLY this dict — not a tuple. The engine records every operation itself (`engine.entries`); there is no `trades` list and no `state` dict to return.
> **CRITICAL**: every `data` array has **the length of the primary `data` DataFrame**. Auxiliary-derived series are projected onto the primary timeline first (§9).

---

## 1. The rule: the chart explains the decisions

Draw what the strategy decides with — the levels of its orders, its stop, the filter that lets it enter, the trend it reads — and nothing else. A reader looks at the chart and sees why each trade happened. Every intermediate calculation drawn is noise that hides that.

The chart is the first thing a user validates a strategy with, before any metric. It has to show exactly what the engine did: every entry comes after the candle that crossed its line, every cross of that line while flat is followed by an entry, and every exit of the book sits on its line, on the candle it happened in.

### Where each thing goes

Everything measured in price goes **on the candles** (`pane: 0`). What has no price equivalent goes in **its own pane** below, one pane per scale family.

| What the strategy uses | Draw it as | Pane |
|---|---|---|
| A price level: moving average, channel, band, breakout level, VWAP | the level itself | `0` |
| Volatility (ATR, standard deviation) | **converted to price**: the stop (`avg_cost - k·ATR`), the channel (`mid ± k·ATR`), the band. Never the raw ATR | `0` |
| An oscillator's threshold the strategy acts on (RSI 70 / 30) | **the price at which the oscillator reaches it** (§6.2): a candle that closes past the line is a candle whose close put the oscillator past the threshold | `0` |
| An order of the book: entry trigger, take-profit, stop, trailing | a line **only while the order is armed** (§2) | `0` |
| A value with no price equivalent: trend strength (ADX), momentum (MACD histogram), volume, funding, an oscillator's slope or divergence | the value itself | `1+` |

- A series whose `pane` is `0` shares the price axis: anything not measured in price there squashes the candles into a flat line.
- Series in one sub-pane share an axis: put together only what lives on the same scale (ADX with its +DI/-DI; MACD with its signal). ❌ RSI (0-100) and a MACD histogram in one pane.
- Pane numbers need not be contiguous; the chart orders them. The price pane gets 3× the height of each sub-pane.

### Each level on the candle it is compared with

A candle that crosses a line must be the candle that triggered the decision. A level computed from the bars **before** candle `k` — a channel's high, the RSI's 70 in price — is drawn at `k`. When the indicator at `k` already includes candle `k` (`ta.donchian`, a rolling max), shift it once: `np.r_[np.nan, upper[:-1]]`. The decision on the closed bar `[i-1]` then reads candle `i-1` against the very line drawn on it.

Draw the array the decision compares with, not a new shift of it: if the decision is `c[i-1] > upper_prev[i-1]`, the line is `upper_prev`. ❌ Shifting again to the bar where the order executes (`np.r_[np.nan, np.nan, upper[:-2]]`): the candle that broke out no longer crosses its line, and other candles cross it where nothing happened.

### How much

About six entries on the candles and one to three per sub-pane. If the strategy reads ten indicators, draw the ones a reader needs to see each decision.

---

## 2. Drawing only while it matters

A NaN inside a series **breaks the line** there. That is how a line appears only while it means something: the stop only while a position is open, the buy order only while it is armed, the breakout level only while the setup is on.

```python
stop_line = np.full(n, np.nan, dtype=np.float64)    # created before the loop, all NaN

for i in range(1, n):
    engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))
    if engine.is_long:
        stop = engine.avg_cost - stop_mult * atr[i - 1]
        engine.close(sl=stop, signal="SL_ATR")
        stop_line[i] = stop                         # the same value the order got, at [i]
```

- **Write `arr[i]` in the same branch that requests the order, with the same value.** The line is then exactly the order the engine held on that bar.
- **Never write NaN into it inside the loop, and never reset it.** The loop runs one bar more than once (at its start, when a book order fills, after every result): a later run of the same bar must not erase what an earlier run drew — on the bar of an entry, the buy order and the stop are both drawn.
- **Never read it for a decision.** It is a drawing; a decision reads the indicators and the engine.
- **A strategy that trades both sides draws one array per side** (`Stop long`, `Stop short`). When a position closes and the opposite one opens on the same bar or the next, one array has no NaN between them: the second overwrites the first on the shared bar, and the chart joins the two stops with a segment across the price.
- Leading and trailing NaN draw nothing. A NaN run in the middle draws a gap.

---

## 3. Series object

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | `str` | yes | Legend label. **Unique** in the strategy: a `fill` names its series by it. |
| `type` | `str` | — | `"line"` (default), `"histogram"`, `"area"` or `"fill"` (§4). Anything else is drawn as a line. |
| `pane` | `int` | yes | `0` = on the candles, `1+` = sub-panes (§1). |
| `color` | `str` | yes | `"#RRGGBB"` (§5). The user can recolor it in the Code Creator. |
| `data` | `np.ndarray` | yes, except `fill` | Floats, `len(data)` long. NaN = no point (§2). |
| `lineWidth` | `int` | no | Default `2`. |
| `lineStyle` | `str` | no | `"solid"` (default), `"dashed"` or `"dotted"`. Lines and areas. |
| `colorBelow` | `str` | no | The second color: histogram bars below 0, an area below its `base`, a fill where the first series is below the second. |
| `base` | `float` | no | Area only: fill toward this value instead of the bottom of the pane. |
| `between` | `[str, str]` | fill only | The names of the two series the fill shades between. |
| `opacity` | `float` | no | Strength of the fill, 0-1. Defaults: area `0.28`, fill `0.15`. |
| `levels` | `list[dict]` | no | Horizontal reference lines in the series' pane: `{"value": float, "color": str, "style": "solid" \| "dashed" \| "dotted", "label": str}` (`label` optional, shown on the axis). |

Each series gets a legend entry at the top right of its pane; a click hides or shows it.

---

## 4. Types

### `"line"`
The default. Prices, levels, stops, orders, and the values of a sub-pane.

### `"histogram"`
Bars from zero, for momentum (MACD histogram) and volume. With `colorBelow`, bars below 0 take that color:
```python
{"name": "MACD hist", "type": "histogram", "pane": 2, "color": "#22C55E", "colorBelow": "#EF4444", "data": macd_hist}
```

### `"area"`
A line with a fill that fades from its color to transparent. With `base`, it fills toward that value instead: `color` above it, `colorBelow` below, strongest far from the base. For a value read against a threshold — trend strength above its minimum:
```python
{"name": "ADX", "type": "area", "pane": 1, "base": 20, "color": "#3B82F6", "colorBelow": "#64748B",
 "lineWidth": 1, "opacity": 0.35, "data": adx,
 "levels": [{"value": 20, "color": "#64748B", "style": "dashed", "label": "20"}]}
```

### `"fill"`
Shades between two other series of the same pane, under the candles. It has **no `data`**: `between` names the two series. With `colorBelow`, the shade changes color where the first series crosses below the second — a trend cloud:
```python
{"name": "EMA 21", "type": "line", "pane": 0, "color": "#3B82F6", "lineWidth": 2, "data": ema_fast},
{"name": "EMA 55", "type": "line", "pane": 0, "color": "#A855F7", "lineWidth": 2, "data": ema_slow},
{"name": "EMA cloud", "type": "fill", "between": ["EMA 21", "EMA 55"],
 "color": "#22C55E", "colorBelow": "#EF4444", "opacity": 0.12},
```
- Both names must match series of **the same pane**; otherwise the fill is not drawn.
- It shades only where both series have a value: a gap in either breaks it.
- Hiding either series from the legend hides the fill too.

---

## 5. Palette and weight

Color says the role, so the same role looks the same in every strategy:

| Role | Color |
|---|---|
| The main line (fast average, trend strength) | `#3B82F6` blue |
| The secondary line (slow average) | `#A855F7` purple |
| Buy orders, the oversold price | `#10B981` emerald |
| Take-profit levels, the overbought price | `#F43F5E` rose |
| Stops | `#F97316` orange |
| The bullish / bearish halves of a fill or histogram | `#22C55E` green / `#EF4444` red |
| Reference levels, the quiet half of an area | `#64748B` slate |
| Any other line: a channel and its band, a third average, a signal line, an indicator's own average | `#94A3B8` light slate |

No colors outside this table: a line whose role is not listed takes `#94A3B8`.

| What | Weight |
|---|---|
| What the strategy acts on: its orders, its stop, its main lines | `lineWidth: 2`, solid |
| Context the decision is read against: bands, thresholds in price | `lineWidth: 1`, `"dotted"` |
| `levels` | `"dashed"` |

Fills stay quiet: a cloud between two lines `0.10`-`0.15`, a channel's band `0.05`, an area `0.25`-`0.35`.

---

## 6. Patterns

### 6.1 A channel from volatility, with its band
```python
kc_up = kc_mid + kc_mult * atr
kc_dn = kc_mid - kc_mult * atr
# ...
{"name": "Keltner upper", "type": "line", "pane": 0, "color": "#94A3B8", "lineWidth": 1, "lineStyle": "dotted", "data": kc_up},
{"name": "Keltner lower", "type": "line", "pane": 0, "color": "#94A3B8", "lineWidth": 1, "lineStyle": "dotted", "data": kc_dn},
{"name": "Keltner band", "type": "fill", "between": ["Keltner upper", "Keltner lower"], "color": "#94A3B8", "opacity": 0.05},
```

### 6.2 The RSI on the candles
The price at which the next close puts a Wilder RSI at a level, from the averages of the closed bar. Bar `i`'s line comes from bar `i-1`, so a candle that closes above the 70 line is exactly a candle whose RSI closed above 70 (it matches `ta.rsi`):
```python
def rsi_price(close, avg_gain, avg_loss, length, level):
    """Price at which the next close puts a Wilder RSI exactly at `level`."""
    x = level / (100.0 - level)
    v = (length - 1) * (avg_loss * x - avg_gain)
    return np.where(v >= 0, close + v, close + v / x)

delta = data["close"].diff()
avg_gain = delta.clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
avg_loss = (-delta).clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
c = data["close"].to_numpy(dtype=np.float64)
overbought = np.r_[np.nan, rsi_price(c, avg_gain, avg_loss, rsi_len, 70.0)[:-1]]
oversold = np.r_[np.nan, rsi_price(c, avg_gain, avg_loss, rsi_len, 30.0)[:-1]]
# ...
{"name": "RSI 70", "type": "line", "pane": 0, "color": "#F43F5E", "lineWidth": 1, "lineStyle": "dotted", "data": overbought},
{"name": "RSI 30", "type": "line", "pane": 0, "color": "#10B981", "lineWidth": 1, "lineStyle": "dotted", "data": oversold},
```
Both lines come from closed bars, so the strategy can also use them as book levels: `engine.buy(when=engine.below(float(oversold[i])), …)` buys the dip to oversold on the tick it happens.

The same idea applies to any oscillator that can be solved for the price that puts it at a threshold. One that cannot, or a strategy that reads the oscillator's value itself (its slope, a divergence), keeps the oscillator in its own pane with `levels`.

### 6.3 An order only while it is armed
```python
buy_line = np.full(n, np.nan, dtype=np.float64)
# in the loop, flat and the setup on:
    engine.buy(when=engine.below(float(oversold[i])), signal="BUY_RSI_OVERSOLD")
    buy_line[i] = oversold[i]
# ...
{"name": "Buy order", "type": "line", "pane": 0, "color": "#10B981", "lineWidth": 2, "data": buy_line},
```
Drawn bold over the dotted context line it sits on: the dotted line is always there, the bold one only while the order waits in the book.

### 6.4 A trailing stop
The engine moves a trailing's extreme tick by tick and does not expose it. Draw it from the bars: the extreme of the entry price and of the highs (lows, for a short) from the entry's bar to the last closed one, minus the distance. That is the level at each bar's open.

On the candle where the trailing fired, the stop can have moved inside the candle — a new high, then the touch — so the level at the open is not where it executed. Draw that candle at the price it executed at, read from the record on the run after the exit: the line then ends on the execution marker. On a gap (`" (gap)"` in the signal) it executed at the open, past the line, and the candle shows it: leave the line at its level.
```python
trail_line = np.full(n, np.nan, dtype=np.float64)
# in the loop, long, after requesting the trailing:
    engine.close(trailing=distance, signal="TRAILING")
    entry_t = next((int(r["time"]) for r in reversed(engine.entries)
                    if r["type"] == "buy" and r["status"] == "executed"), None)   # None on the entry's own run
    entry_bar = i if entry_t is None else int(np.searchsorted(tms, entry_t, side="right")) - 1
    extreme = max(engine.avg_cost, float(h[entry_bar:i].max())) if i > entry_bar else engine.avg_cost
    trail_line[i] = extreme - distance        # a short: min(avg_cost, l[...].min()) + distance, in its own array (§2)
# in the loop, on every run, outside the position branch: the candle the trailing fired in
last = next((r for r in reversed(engine.entries) if r["status"] == "executed"), None)
if last is not None and last["type"] == "close" and int(last["time"]) == int(tms[i]):
    if last["signal"].split(" · ")[0] == "TRAILING LONG":     # "TRAILING SHORT" -> the short's array
        trail_line[i] = last["price"]
# ...
{"name": "Trailing", "type": "line", "pane": 0, "color": "#F97316", "lineWidth": 2, "data": trail_line},
```

---

## 7. Complete example

Long only: in an uptrend, buy the dip to the price where the RSI would turn oversold; take profit where it would turn overbought, stop at `k` ATR under the cost, and leave when the trend breaks. On the candles: the trend cloud, the RSI as prices, the buy order while armed and the stop while long. Below: the ADX, filled above its threshold.

```python msf-chart-example:rsi_dip
import pandas as pd
import numpy as np
import pandas_ta as ta
from typing import Dict, Any

msf_version = "1.1"

strategy_parameters: Dict[str, Any] = {
    "fast_ema": 21, "slow_ema": 55,
    "rsi_length": 14, "rsi_oversold": 30.0, "rsi_overbought": 70.0,
    "atr_length": 14, "stop_atr_mult": 2.5,
    "adx_length": 14, "adx_min": 20.0,
}
strategy_options: Dict[str, Any] = {}
auxiliary_datasets: Dict[str, str] = {}
warmup_spec: Dict[str, Any] = {
    "simple_windows": [],
    "wilder_lengths": ["fast_ema", "slow_ema", "rsi_length", "atr_length", ("adx_length", "adx_length")],
    "epsilon": 1e-8,
    "auxiliary": {},
}


def rsi_price(close, avg_gain, avg_loss, length, level):
    """Price at which the next close puts a Wilder RSI exactly at `level`."""
    x = level / (100.0 - level)
    v = (length - 1) * (avg_loss * x - avg_gain)
    return np.where(v >= 0, close + v, close + v / x)


def trading_strategy(data: pd.DataFrame, data_aux: Dict[str, pd.DataFrame], params: Dict[str, Any],
                     capital_cfg: Dict[str, Any], engine) -> Dict[str, Any]:
    fast_len = int(params["fast_ema"]); slow_len = int(params["slow_ema"])
    rsi_len = int(params["rsi_length"])
    rsi_os = float(params["rsi_oversold"]); rsi_ob = float(params["rsi_overbought"])
    atr_len = int(params["atr_length"]); stop_mult = float(params["stop_atr_mult"])
    adx_len = int(params["adx_length"]); adx_min = float(params["adx_min"])

    close_s, high_s, low_s = data["close"], data["high"], data["low"]
    ema_fast = ta.ema(close_s, length=fast_len).to_numpy(dtype=np.float64)
    ema_slow = ta.ema(close_s, length=slow_len).to_numpy(dtype=np.float64)
    atr = ta.atr(high_s, low_s, close_s, length=atr_len).to_numpy(dtype=np.float64)
    adx_df = ta.adx(high_s, low_s, close_s, length=adx_len)
    adx = adx_df[[col for col in adx_df.columns if col.startswith("ADX_")][0]].to_numpy(dtype=np.float64)

    # The RSI's 70 and 30 as prices; bar i's levels come from the closed bar i-1.
    delta = close_s.diff()
    avg_gain = delta.clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
    avg_loss = (-delta).clip(lower=0).ewm(alpha=1 / rsi_len, adjust=False, min_periods=rsi_len).mean().to_numpy()
    c = close_s.to_numpy(dtype=np.float64)
    overbought = np.r_[np.nan, rsi_price(c, avg_gain, avg_loss, rsi_len, rsi_ob)[:-1]]
    oversold = np.r_[np.nan, rsi_price(c, avg_gain, avg_loss, rsi_len, rsi_os)[:-1]]

    uptrend = (ema_fast > ema_slow) & (adx > adx_min)
    cross_down = np.r_[False, (ema_fast[1:] < ema_slow[1:]) & (ema_fast[:-1] >= ema_slow[:-1])]

    o = data["open"].to_numpy(dtype=np.float64)
    h = high_s.to_numpy(dtype=np.float64)
    l = low_s.to_numpy(dtype=np.float64)
    tms = data["open_time"].to_numpy()
    n = len(data)

    # Drawn only while they matter; never read for a decision.
    buy_line = np.full(n, np.nan, dtype=np.float64)
    stop_line = np.full(n, np.nan, dtype=np.float64)

    for i in range(1, n):
        engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))

        if engine.is_long:
            if cross_down[i - 1]:
                engine.close(signal="EXIT_TREND_BROKEN")
            elif np.isfinite(atr[i - 1]) and np.isfinite(overbought[i]):
                stop = engine.avg_cost - stop_mult * atr[i - 1]
                engine.close(tp=float(overbought[i]), signal="TP_RSI_OVERBOUGHT")
                engine.close(sl=stop, signal="SL_ATR")
                stop_line[i] = stop
        elif uptrend[i - 1] and np.isfinite(oversold[i]) and oversold[i] > 0:
            engine.buy(when=engine.below(float(oversold[i])), signal="BUY_RSI_OVERSOLD")
            buy_line[i] = oversold[i]
        else:
            engine.cancel("BUY_RSI_OVERSOLD")      # the setup is off: the order leaves the book

    return {
        "series": [
            {"name": f"EMA {fast_len}", "type": "line", "pane": 0, "color": "#3B82F6", "lineWidth": 2, "data": ema_fast},
            {"name": f"EMA {slow_len}", "type": "line", "pane": 0, "color": "#A855F7", "lineWidth": 2, "data": ema_slow},
            {"name": "EMA cloud", "type": "fill", "between": [f"EMA {fast_len}", f"EMA {slow_len}"],
             "color": "#22C55E", "colorBelow": "#EF4444", "opacity": 0.12},
            {"name": f"RSI {rsi_ob:g}", "type": "line", "pane": 0, "color": "#F43F5E", "lineWidth": 1,
             "lineStyle": "dotted", "data": overbought},
            {"name": f"RSI {rsi_os:g}", "type": "line", "pane": 0, "color": "#10B981", "lineWidth": 1,
             "lineStyle": "dotted", "data": oversold},
            {"name": "Buy order", "type": "line", "pane": 0, "color": "#10B981", "lineWidth": 2, "data": buy_line},
            {"name": "ATR stop", "type": "line", "pane": 0, "color": "#F97316", "lineWidth": 2, "data": stop_line},
            {"name": "ADX", "type": "area", "pane": 1, "base": adx_min, "color": "#3B82F6", "colorBelow": "#64748B",
             "lineWidth": 1, "opacity": 0.35, "data": adx,
             "levels": [{"value": adx_min, "color": "#64748B", "style": "dashed", "label": f"{adx_min:g}"}]},
        ],
    }
```

---

## 8. Anti-patterns

| ❌ | ✅ |
|---|---|
| `"data": atr` in its own pane | the ATR in price: the stop, the channel (§6.1) |
| The RSI in pane 1 when the strategy acts on its 70 / 30 | the overbought and oversold prices on the candles (§6.2) |
| The stop drawn on every bar, flat or not | NaN outside the position (§2) |
| A level drawn on the bar where the order executes (`np.r_[np.nan, np.nan, upper[:-2]]`) | on the candle whose close it is compared with (§1) |
| A trailing drawn only at each bar's open | plus the exit candle at the executed price (§6.4) |
| `stop_line[i] = np.nan` in the loop's other branch | create the array all NaN before the loop; only write values |
| `if stop_line[i - 1] > ...` | decide on the indicators and the engine; the drawing is never read |
| `rsi.fillna(0).values` | `rsi.values`: NaN is a gap, `0.0` is a flat line at zero |
| `rsi.dropna().values` | the full-length array: a shorter one misaligns every point |
| `{"RSI": rsi, "MA": ma}` | `{"series": [{"name": "RSI", ...}]}` |
| Two series with the same `name` | unique names: a fill and the legend find series by name |
| A fill naming a series of another pane, or with `data` | `between` two series of one pane, no `data` |
| A moving average in pane 1 | `pane: 0`: it is a price |
| Two histograms for the positive and negative bars | one histogram with `colorBelow` |
| A boolean array (`buy_signal`) as `data` | floats; draw the level the signal acts on |

---

## 9. Auxiliary series on the primary chart

Values computed from `data_aux[...]` are projected onto the primary timeline before being returned, with the same index the strategy decides with: the last auxiliary bar **closed** by `tms[i]` (`mindstrat://msf/canon` §8.2).

```python
aux = data_aux["dataset_2"]
aux_t = aux["open_time"].to_numpy()
aux_step = int(np.median(np.diff(aux_t))) if len(aux_t) > 1 else 0
aux_close_t = aux_t + aux_step                       # when each auxiliary bar closes
aux_ema = ta.ema(aux["close"], length=macro_len).to_numpy()
tms = data["open_time"].to_numpy()
n = len(data)

projected = np.full(n, np.nan, dtype=np.float64)
for i in range(n):
    j = int(np.searchsorted(aux_close_t, tms[i], side="right")) - 1
    if j >= 0:
        projected[i] = aux_ema[j]

# ...
{"name": "Macro EMA", "type": "line", "pane": 0, "color": "#A855F7", "lineWidth": 2, "data": projected}
```

- **REQUIRED**: `len(projected) == len(data)`. Never return a raw auxiliary array.
- Aligning by the auxiliary bar's open time draws a higher-timeframe bar that has not closed — its future close.
- Leading NaN where no auxiliary bar had closed yet is fine.

---

## 10. Quick reference

```
{"series": [
    {
        "name":       str,          # REQUIRED — unique
        "type":       str,          # "line" (default) | "histogram" | "area" | "fill"
        "pane":       int,          # REQUIRED — 0 = on the candles (anything in price), 1+ = sub-pane
        "color":      str,          # REQUIRED — "#RRGGBB", by role (§5)
        "data":       np.ndarray,   # REQUIRED except fill — len(data) floats, NaN = no point / gap
        "lineWidth":  int,          # default 2 — 2 what it acts on, 1 context
        "lineStyle":  str,          # "solid" | "dashed" | "dotted"
        "colorBelow": str,          # histogram < 0 · area below base · fill where first < second
        "base":       float,        # area: fill toward this value
        "between":    [str, str],   # fill: the names of two series of the same pane
        "opacity":    float,        # 0-1 — area 0.28, fill 0.15 by default
        "levels":     [{"value": float, "color": str, "style": str, "label": str}],
    },
]}
```
