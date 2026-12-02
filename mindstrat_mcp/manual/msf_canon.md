# MSF Strategy Canon — MSF 1.1

MSF (MindStrat Strategy Format) is the format of every MindStrat strategy: one Python module whose `trading_strategy()` runs unchanged in the backtest and in live trading. This document is the binding definition: the API (§0), how each part works, and the rules that keep backtest and live in agreement.

**Precedence.** §0 is the contract: it lists every symbol a strategy may use, with its exact signature. The rest of this document explains it; when the two disagree, §0 wins. The strategy library (`mindstrat://msf/examples`) comes third.

**Live is the reference.** With a strategy that follows these rules, the backtest has to give the same record as live: the same operations, at the same moment and at the same price. Every rule below exists so that the result does not depend on how many times, or at which ticks, the function runs. **The one mechanic where live can do more than the backtest is `rearm=True`** (§6.3): use it only when a level must re-buy as soon as its own lot closes (a grid). What the app's backtest does to reproduce live, and what it still cannot, is in §2.9, §2.10 and §10.9.

**Versioning.** Every strategy declares `msf_version = "1.1"`. Code written for an earlier format is rewritten to 1.1 before anything else (§11).

---

## 0. The MSF API reference (the contract — what is not here does not exist)

Every strategy is written for MSF 1.1. This list wins over any other document. What is not here does not exist. Names that start with `_` are internal and never used.

Module level (top of the file, outside any function):
- `msf_version = "1.1"` — the MSF version the strategy is written for. Required.
- `strategy_parameters = {...}` — user-tunable scalars only (int, float, bool, str). `params` receives these keys.
- `strategy_options = {...}` — dropdown choices; every key must exist in strategy_parameters.
- `auxiliary_datasets = {...}` — slot → purpose; `{}` when none; at most 3. Same market as the strategy; the user picks each dataset in the UI.
- `warmup_spec = {...}` — live window size; it must cover the whole memory of every indicator and look-back. Reason from how each value is computed, not from its name, so it works for your own indicators too (§1.6): finite memory (the last N bars) → "simple_windows"; fading memory → "wilder_lengths" (an EMA's length alone, even in a chain like MACD; Wilder/RMA smoothers — RSI, ATR, ADX — are the ones that set epsilon; any other factor `a` → L = 1/a); an internal constant → make it a parameter and list it; stages that feed each other → a tuple of the chain's lengths, which it sums (Stoch `(k, d, smooth_k)`, ADX `(length, lensig)`; a state that resets on each flip, like SuperTrend, → its feed's length repeated in a tuple); endless memory (running totals, ratchets, data-speed smoothers) → talipp or persist, never the window; future bars (`shift(-k)`, negative offsets, `centered=True`) → never. When in doubt, wilder_lengths and a tuple. It lists parameter NAMES (a literal number in wilder_lengths stops the strategy at start); plus "epsilon" and "auxiliary". Without it the live window is only 2 closed bars. `"epsilon": 1e-8`, also in each auxiliary entry (not inherited); a look-back written as a number (`c[i-3]`) needs its own parameter in simple_windows; warmup_bars at most 1,489 (futures) / 989 (spot): when it does not fit, 1e-6, then 0.001 only as §1.6 allows.
- `trading_strategy(data, data_aux, params, capital_cfg, engine)` — runs the bar loop over every row; returns the visualization dict (ignored in live).

Actions (call engine.on_bar first on every row; decide on the closed bar [i-1]; a level touched inside a bar is a book order, never h[i]/l[i]/c[i]):
- `engine.on_bar(bar, time)` — bar=(o, h, l, c) floats; time = the row's open_time as-is (seconds in backtest, milliseconds in live). On the forming bar it applies every book order the price crossed.
- `engine.buy(price=None, size=None, signal="BUY", *, when=None, with_position=False, rearm=False, bar=None)` — market: open or add long now; returns the entry id (None on history rows). Never pass price. size None = capital_cfg sizing. With when=: an entry trigger in the book.
- `engine.sell(price=None, size=None, signal="SELL", *, when=None, with_position=False, rearm=False, bar=None)` — the same for short. Futures only: on spot a sell while flat is not executed. buy while short / sell while long is an entry against the position: EngineError in backtest, safe mode in live — close first.
- `engine.close(price=None, size=None, signal="CLOSE", lot=None, *, tp=None, sl=None, trailing=None, tp_pct=None, sl_pct=None, trailing_pct=None, size_pct=None, after=<unset>, bar=None)` — market: close now; size= closes part (oldest entries first), size_pct= a percent of what is open, lot=<entry id> that entry. With tp/sl/trailing or their _pct: an exit order in the book.
- `engine.set_exit(tp=None, sl=None, trailing=None)` — shortcut: TP/SL (prices) and trailing (distance) of the whole position, as one OCO in the book. None keeps a level, 0 (or negative, NaN) clears it. Ignored while flat: request it with the position open.
- `engine.modify(signal, when_filled, tp=None, sl=None, sl_at=None)` — when the book exit `when_filled` fills, move the TP or SL of the book exit `signal` (exactly one of tp, sl, sl_at="entry"|"avg"). Call it after requesting both orders. Not for set_exit levels.
- `engine.cancel(signal, lot=None)` — remove a book order by its name (with lot=, that lot's order). Not for set_exit levels.
- `engine.max_intraday_filled_orders(count)` — optional safety brake: the maximum of executed orders per UTC day (§6.12). Call it once, before the bar loop, with a constant positive integer (`int(params["max_daily_orders"])`). On reaching it the book is cancelled, the position closes at market (`MAX ORDERS LONG` / `MAX ORDERS SHORT`) and every entry is not executed (`max_intraday_filled_orders`) until the next UTC day. Always declare it with rearm=True. Keep its parameter fixed in the Optimizer.
- `engine.deposit(amount, signal="DEPOSIT")` — add capital (quote currency) to the strategy: it always executes and rules at once (equity and available see it in the rest of the run). Virtual: no exchange transfer, no order. amount a finite number > 0 (not a bool) and signal a non-empty string, else EngineError on any row (warmup and history too). Ignored on warmup/history rows (None); the same bar and signal again is the first request. Returns its id in capital_moves.
- `engine.withdraw(amount, signal="WITHDRAW")` — take capital out: it executes if amount <= max(0, engine.available); otherwise not executed with `insufficient_available` and the strategy goes on. Same rules as deposit.
- `engine.above(level)` — trigger condition for when=: price >= level.
- `engine.below(level)` — trigger condition for when=: price <= level.
- `engine.persist(key, factory=None)` — state the strategy computes itself (talipp objects, schedules); the same object across live runs.
- `engine.get_trades()` — completed trades. Backtest only: in live it holds only the current run.

Book orders (the engine evaluates them on every live tick, whether or not the strategy runs; a crossed order is sent at market at that tick's price):
- An order is its name (signal) + its anchor: a second call with the same name and anchor replaces the first (a TP and a SL in separate calls need different names, or go in one call as an OCO).
- An exit: close(...) with a condition. Anchor: the whole position; lot=<entry id> that lot; after=<entry id> that lot, waiting for its real fill (pass the id buy() returned in the same run; after=None — what buy() returns on a history row — ignores the request). The _pct levels are from the anchor's price when armed and stay fixed while the request is the same; to follow a pyramid, pass a price (tp=engine.avg_cost * 1.04). Quantity: what is open of the anchor, or size / size_pct. signal is its name: required, not "CLOSE". Ignored while flat.
- An entry trigger: buy/sell(when=engine.above(x) | engine.below(x)); it returns None until it fires, then its entry id. Without with_position it has no anchor: unfired, it stays armed, also with a position open and after a trade closes — cancel the opposite trigger when a position opens. Without rearm it fires once per bar per signal, executed or not: requested again on that bar it is not armed, even if its trade already closed (a second entry on the same bar takes another signal); executed, it also stays consumed while its trade lives. rearm=True re-arms it when its own lot closes, also within the bar, at its last level — not recommended unless the logic needs it (a grid), and always with engine.max_intraday_filled_orders. with_position=True only adds to a position. signal is its name: required, not "BUY"/"SELL".
- Requesting the same order again changes nothing; requesting something different replaces it. Every order dies with its anchor.
- Order on a tick: exits first (on a bar's first tick, everything already crossed is a gap: takes, then stops; on later ticks stops first), then entry triggers. Trailing: checked, then its extreme moves.

When the strategy runs in live: on a bar's first tick, on the tick a book order fires, on the tick after any result (a fill, a not-executed request, a deposit or a withdrawal), and when its data changes (an auxiliary bar closes, even mid-bar). It must give the same record however many times it runs.

`bar=(aux_key, aux_open_time)` on a market buy/sell/close: one decision per auxiliary bar. Use it only on the forming row (i == n - 1), only for the auxiliary bar that just closed, and with a level condition check the position (engine.is_flat). A decision on the closed primary bar [i-1] goes without bar=. An entry that is not created (aux_bar_past, aux_bar_late) returns the id of its not-executed record.

Reads (never assign them):
- `engine.entries` — every operation since the start (live: since deploy), executed or not. The record of what happened.
- `engine.orders` — the book orders the strategy can see, as dicts (fields, statuses and types in the lists below). "ejecutada" = filled; anchor: ("trade", id), ("lote", id) or None.
- `engine.is_flat`
- `engine.is_long`
- `engine.is_short`
- `engine.side` — "long", "short" or None.
- `engine.qty` — open quantity (live: what the exchange executed; spot: net of fees).
- `engine.avg_cost` — weighted average entry price; right after an entry, that entry's price.
- `engine.last_fill_price`
- `engine.bars_in_trade` — 0 on the entry bar.
- `engine.equity` — the run's capital, from the record: initial capital + what every operation of earlier runs added (an entry its −fee, a close its PnL − fee, a deposit or withdrawal its amount). Fixed for the run; a deposit or withdrawal of the strategy changes it at once.
- `engine.available` — equity minus what the open position has invested at cost (|qty| × avg_cost), without the unrealized PnL. It can be negative: use max(0, engine.available). The engine never blocks a buy for it.
- `engine.capital_moves` — deposits and withdrawals (the strategy's, and in live the user's), oldest first, same id sequence as entries. Read only.
- `engine.is_warming_up` — True on bars that only warm up indicators; nothing trades there.
- `engine.custom` — the dict behind persist. Reserved, read-only keys: custom["consecutive_wins"], custom["consecutive_losses"]; read them with .get(key, 0).

Lists:
- entries record fields: `id`, `time`, `type`, `signal`, `price`, `size`, `fee`, `slippage`, `status`, `reason`, `remaining`, `lots`, `orden`, `orden_tipo`, `gap`
  type is "buy", "sell" or "close"; status "executed" or "not_executed" (with a reason); remaining = what is still open of an entry (None on closes); lots = {entry id: qty} that a close took (None on entries); orden, orden_tipo ("TP", "SL", "TRAILING", "TRIGGER") and gap exist only on book-order records — read them with r.get("orden").
- not-executed reasons: `no_position`, `lot_not_open`, `qty_below_min`, `insufficient_balance`, `below_exchange_minimum`, `close_failed`, `feed_disconnected`, `safe_mode`, `opposite_position`, `order_rejected`, `order_unknown`, `spot_no_short`, `no_position_to_add`, `order_anchor_closed`, `order_complete`, `aux_bar_past`, `aux_bar_late`, `max_intraday_filled_orders`, `insufficient_available` (a withdrawal, in capital_moves)
- capital_moves fields: `id`, `time`, `type` ("deposit" / "withdraw"), `amount`, `origin` ("strategy" / "user"), `signal` (None on a user's), `status`, `reason`
- auto-exit signals: `TP LONG`, `SL LONG`, `TRAILING LONG`, `TP SHORT`, `SL SHORT`, `TRAILING SHORT`, `TP LONG (gap)`, `SL LONG (gap)`, `TRAILING LONG (gap)`, `TP SHORT (gap)`, `SL SHORT (gap)`, `TRAILING SHORT (gap)`
  a book exit adds " · <name>" (e.g. "TP LONG · TP1"); a trigger entry's signal is its name; a dust write-off is "DUST"; the daily cap's forced close is "MAX ORDERS LONG" / "MAX ORDERS SHORT".
- orders fields: `name`, `type`, `price`, `distance`, `size`, `executed`, `anchor`, `status`, `set_exit`, `side`, `when`
- orders statuses: `viva`, `esperando`, `disparada`, `suspendida`, `ejecutada`, `terminada`
- orders types: `TP`, `SL`, `TRAILING`, `TRIGGER`
- framework internals (do not use): `engine.consecutive_wins`, `engine.consecutive_losses`

---

## 1. The strategy module

MSF 1.1 · Module structure — what a strategy file contains and in what order.

### 1.1 Structure and imports

A strategy is one file with these module-level parts, in this order: imports; `msf_version`; `strategy_parameters`; `strategy_options`; `auxiliary_datasets`; `warmup_spec`; helper functions if any; then `def trading_strategy(...)`. Configuration dicts live at module level, never inside a function.

```python
import pandas as pd
import numpy as np
import pandas_ta as ta
from typing import Dict, Any

# Only when the strategy uses talipp (path-dependent indicators, §7.2):
from talipp.indicators import SuperTrend
from talipp.indicators.SuperTrend import Trend
from talipp.ohlcv import OHLCV
```

- **Allowed imports:** `pandas`, `numpy`, `pandas_ta`, `talipp` (`talipp.indicators`, `talipp.indicators.<Name>`, `talipp.ohlcv`), `math`, `datetime`, `typing`.
- **Forbidden anywhere:** `input()`, `print()`, `plt.show()`, `sklearn`, `tensorflow`, `torch`, `ccxt`, `requests`, `if __name__`, `while True`. The strategy uses no console, no network and no ML stack.
- **Forbidden: the clock and randomness.** They depend on when and how many times the strategy runs, not on the data, and the backtest cannot reproduce them. Never write them.
  - The clock is reading the machine's time: `time.time`, `time.monotonic`, `time.perf_counter`, `time.process_time` (and their `_ns` versions); `time.localtime()`, `time.gmtime()`, `time.ctime()` without an argument; `now`, `utcnow` or `today` of any class (`datetime.now()`, `date.today()`, `pd.Timestamp.now()`); `pd.Timestamp("now")`, `np.datetime64("now")`.
  - Randomness: the `random` and `secrets` modules and `numpy.random`, seeded or not.
  - Converting a bar's `open_time` to a UTC date is allowed: it is data of the bar. Time-based logic counts bars (`engine.bars_in_trade`) or reads the closed bar's time (§3.4).
- **No mutable module globals.** In live the module lives across runs, and a global the strategy modifies gives a result that depends on how many times it ran. State across runs goes in `engine.persist` (§4).
- **No placeholders:** complete executable code only — no `...`, no `pass` bodies, no "imports here". `strategy_parameters` is never empty.
- **No compatibility shims:** never write `getattr(engine, "entries", None)` or `hasattr(engine, ...)`. Use the API exactly as §0 lists it; a shim hides a mistake instead of failing.

### 1.2 msf_version

```python
msf_version = "1.1"
```

A module-level string literal, written once, right after the imports.

### 1.3 strategy_parameters

```python
strategy_parameters: Dict[str, Any] = {
    "rsi_length": 14,
    "rsi_oversold": 30.0,
    "tp_pct": 2.0,
    "sl_pct": 1.0,
}
```

- Values are scalars only: `int`, `float`, `bool`, `str`. In live every value is cast to the type of its default; anything else (a list, a dict) becomes a string.
- `params` (the 3rd argument of `trading_strategy`) receives these keys. The Optimizer sweeps them, so a number the strategy uses as a tunable belongs here.
- When several indicators take a price source, name each source key after its indicator (`"rsi_source"`, `"ma_source"`), never a generic `"source"`.

### 1.4 strategy_options

```python
strategy_options: Dict[str, Any] = {
    "ma_source": ["open", "high", "low", "close", "hl2", "hlc3", "ohlc4"],
}
```

Dropdown choices for the UI. Every key must also exist in `strategy_parameters` (whose value is the default choice). Use `{}` when there are none.

### 1.5 auxiliary_datasets

```python
auxiliary_datasets: Dict[str, str] = {
    "dataset_2": "Higher-timeframe trend filter (e.g. 4H of the same asset)",
}
```

One key per extra dataset the strategy needs, with a one-line purpose; `{}` when none; at most 3. The user picks each dataset in the UI: the strategy never hardcodes a symbol or a timeframe. An auxiliary is always from the strategy's own market (a futures strategy reads futures bars). See §8.

### 1.6 warmup_spec

MSF 1.1 · warmup_spec — live-only metadata that sizes the live window.

```python
warmup_spec: Dict[str, Any] = {
    "simple_windows": ["ma_period", "lookback"],           # finite memory: the last N bars (SMA, rolling max/min, c[i - lookback])
    "wilder_lengths": ["rsi_length", "atr_period",         # fading memory, Wilder (a = 1/L): RSI, ATR — they set epsilon
                       "ema_period",                       # fading memory, EMA (a = 2/(L+1)): its length alone, even in a chain
                       ("adx_len", "adx_smooth"),          # a chain (one stage feeds the next) → a tuple, which sums
                       ("stoch_k", "stoch_d", "stoch_smooth_k")],
    "epsilon": 1e-8,                                       # 1e-6 still flips RSI thresholds now and then; 0.001 leaves it up to 3 points off
    "auxiliary": {
        "dataset_2": {"simple_windows": [], "wilder_lengths": ["macro_ema_period"], "epsilon": 1e-8},   # its own: not inherited
    },
}
```

- **Only live reads it.** The backtest passes the whole dataset and ignores `warmup_spec`, so a wrong spec is invisible in backtest and shows up after deploy: indicators that are NaN, or — worse — indicators with different values, because a window that is too short does not let them converge.
- **The question, for every indicator and every look-back in the code: how long does this computation remember old bars?** The live window must cover that whole memory. Answer it from how the value is computed, not from its name, so it works the same for an indicator you write yourself. There are five answers:
  1. **Finite memory:** the value depends only on the last `N` bars (a simple average, a max or min, a standard deviation, `c[i-3]`, a loop over the last 5 bars). It goes in `simple_windows`, through the parameter of `N`. The test: change the bar `N + 1` back, and the value does not change.
  2. **Fading memory:** each value uses the previous one, `x = a·new + (1 − a)·x_prev`. It remembers the whole history, less and less. It goes in `wilder_lengths`, with the length `L` that comes from the factor `a`:
     - `a = 2 / (L + 1)` (EMA, `ewm(span=L)`): it forgets twice as fast as the engine's formula assumes;
     - `a = 1 / L` (Wilder or RMA: RSI, ATR, ADX, `rma`, `ewm(alpha=1/L)`): it forgets exactly at the formula's pace. Over a per-bar quantity (gains and losses, range, volume), these are the ones that set `epsilon`;
     - any other `a` (your own indicator): `L = 1 / a`, rounded up.
  3. **Memory that no parameter controls:** a recursion with an internal constant (a fixed `alpha=0.04` is an `L` of 25). Make the constant a parameter, use it in the code and list it in `wilder_lengths`.
  4. **Endless memory:** a running total from the start (OBV, AccuDist), a state that lasts until an event (a trailing stop, a trend flag, a counter with no cap), or a smoother whose speed depends on the data and can reach zero (VIDYA, KAMA). No window reproduces the backtest: use talipp or `engine.persist`, fed with closed bars (§7.3), and use a running total only relative to itself. When the state resets on every change (SuperTrend, a trailing stop), live and the backtest agree from the first change both see: the window is the memory of what feeds it, repeated in a tuple (`("atr_period", "atr_period")`).
  5. **It reads future bars:** `shift(-k)`, a negative `offset` or `signal_offset`, `centered=True`. In the backtest that is the future, and in live it does not exist: never use it, with any window.
- **Chains:** when one stage feeds another, the memories add up, and a tuple goes in `wilder_lengths` with the lengths of the whole chain (the tuple sums them before the formula). That is the Stochastic averaging its %K (`("k", "d", "smooth_k")`), the ADX smoothing a DX built from other smoothers (`("length", "lensig")`), the StochRSI running a Stochastic on the RSI. A parameter may repeat inside a tuple; `simple_windows` ignores a tuple without warning.
  - **The exception:** when every stage is an EMA (MACD and its signal, DEMA, TEMA, TRIX), each length goes alone. An EMA forgets so fast that its own length already covers the chain: measured, a MACD with `slow` alone differs from the backtest by less than 1e-8 of its value with `epsilon` 1e-6. The tuple is also correct, but it lengthens the window: a TRIX(30) as a tuple asks for 1,817 bars at 1e-8, and alone, 546.
- **When in doubt, `wilder_lengths` and a tuple.** Erring that way only lengthens the window; the other way, live differs from the backtest.
- What a short window does, measured: an EMA in `simple_windows` (`L + 2` bars) differs from the backtest by more than 1% of the price; an ADX listed with one length differs by up to ~6% of its value; a Stochastic with only `k` in `simple_windows` makes pandas-ta return None, and the strategy fails in live; an HMA stays NaN and never trades.
- **It lists parameter NAMES.** A key that is not in `strategy_parameters` is ignored without warning, and so is a literal number in `simple_windows`; a literal number directly in `wilder_lengths` raises at start and the strategy never runs. A Wilder length of 1 is accepted and counts one bar.
- **Every look-back written as a number needs its own parameter in `simple_windows`.** `c[i-3]`, a loop over the last 5 bars, `rolling(20)`: put the number in a parameter (`"lookback": 3`), use the parameter in the code and list it. The `+ 2` of the window already covers `[i-1]` and `[i-2]` (a crossover). A literal number in the spec is ignored, and if nothing else lengthens the window it stays at 2 closed bars. Measured: a strategy that read `c[i-3]` with an empty spec never ran its `range(3, n)` loop in live (0 trades) while the backtest made 141. A computation that reads the previous bar (true range, a one-bar change) needs 3 bars for a crossover at `[i-2]`: if nothing else lengthens the window, a parameter of 1 in `simple_windows`.
- **Live window: `warmup_bars` = the largest effective length + 2 closed bars.** It is a `max()` over the entries, not a sum: only a tuple sums. `simple_windows` counts the parameter's value; a Wilder length `L` (a tuple: the sum) counts `ceil(ln(epsilon) / ln(1 - 1/L))`. With 1e-8: `L` 7 → 122 bars, 14 → 251, 21 → 380, 28 → 509, 50 → 914, 100 → 1,835.
- **`epsilon` is 1e-8.** It bounds how much the history left out of the window weighs, not how far the indicator ends up from the backtest. A Wilder smoother of a per-bar quantity (RSI, ATR, ADX, an ATR stop) starts at one bar's value; after a violent bar that value is 20-50× the average and takes long to fade. Measured on 9 real datasets (~530,000 bars per indicator, on the second-to-last closed bar, the worse of the two a crossover reads): with 0.001 an RSI(14) ends up to 3.3 points from the backtest (an RSI(7), 8.6) and lands on the other side of a 30/50/70 threshold about 1,400 times, an ATR(14) up to 4.8% off; with 1e-6, 0.009 points and 6 flips; with 1e-8, 0.00006 points and none. An EMA forgets faster (case 2) and is already exact with 1e-6; an EMA of the price, with 0.001.
- **Each auxiliary takes its own `epsilon`.** Without one it uses 0.001, not the primary's: write `"epsilon": 1e-8` in every entry of `"auxiliary"`.
- **It has to fit what live loads.** Live loads the window in one request of `warmup_bars + 11` bars, and Binance returns at most 1,500 in futures and 1,000 in spot: `warmup_bars` is at most **1,489 in futures and 989 in spot**, for the primary and for each auxiliary. Above that the strategy does not start.
  - With 1e-8, a Wilder length (or a tuple's sum) fits up to 81 in futures and 54 in spot.
  - When it does not fit, use 1e-6 (up to 108 in futures and 71 in spot).
  - When that does not fit either, 0.001 is allowed only if the window it gives still has at least `14 × L + 2` bars for every Wilder smoother of a per-bar quantity of length `L`: the case when the longest entry is an EMA of the price or a chain of finite windows (an EMA(200) with an RSI(14): 1,381 bars, futures only).
  - Otherwise the strategy does not fit live: shorten the lengths.
- **Never decide on the value of `i` or `len(data)`.** In live they count from the start of the window, which moves; in backtest, from the start of the history. Every k-th bar (`i % k`), bars since the start or the parity of the index differ between the two. To act every k bars, use the bar's time (`tms[i]`).
- **Without `warmup_spec`, or with nothing that matches, the live window is 2 closed bars.**
- `"auxiliary"` sizes each auxiliary dataset the same way; an auxiliary without its own entry gets the primary window size. Omit `"auxiliary"` (or set `{}`) when there are no auxiliaries.

### 1.7 trading_strategy

```python
def trading_strategy(
    data: pd.DataFrame,
    data_aux: Dict[str, pd.DataFrame],
    params: Dict[str, Any],
    capital_cfg: Dict[str, Any],
    engine,
) -> Dict[str, Any]:
    """Runs the bar loop over data and returns the visualization dict."""
```

- Exactly these five parameters, in this order; the 5th is named `engine`.
- **`data`** — the primary dataset, ascending by time. Guaranteed columns: `open_time`, `open`, `high`, `low`, `close`, `volume` (volume may be NaN on some sources). Other columns exist only on some sources: do not use them. The last row is the current bar (§2.2).
- **Time units differ.** `open_time` is in seconds in the backtest and in milliseconds in live. Pass it to `engine.on_bar(..., time=...)` exactly as it comes, and never compute with fixed units (`86400`, `3600 * 1000`): derive the bar interval from the data (`tms[1] - tms[0]`), and convert to dates with the unit detected from the value (§3.4).
- **Live timeframes:** the exchange intervals from 1m to 1M (1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 6h, 8h, 12h, 1d, 3d, 1w, 1M), for the primary and the auxiliaries. 3d, 1w and 1M bars follow the exchange calendar (1w opens on Monday 00:00 UTC; 1M on the 1st of the month).
- **`data_aux`** — dict of auxiliary DataFrames, keyed as declared. Same columns as `data`. Read-only. It holds only the auxiliary bars **closed by the moment of the run**, never a forming one (§8).
- **`params`** — the `strategy_parameters` values.
- **`capital_cfg`** — injected by the runtime: `initial_capital`, `order_size_mode` (`"fixed_value"` | `"fixed_qty"` | `"percent_of_equity"`), `order_size`, `commission`, - **`capital_cfg`** — injected by the runtime: `initial_capital`, `order_size_mode` (`"fixed_value"` | `"fixed_qty"` | `"percent_of_equity"`), `order_size`, `commission`, `commission_type` (`"percent"` | `"fixed"`), `slippage_bps`. Read it; never define it. `initial_capital` is always the initial capital: it never changes. Deposits and withdrawals are in the record, in `engine.capital_moves` (§9).
- **Return value** — a visualization dict (see `mindstrat://msf/visualization`). Not a tuple, not a trade list. The engine records every operation itself (§3). Every series has exactly `len(data)` values. In live the return value is ignored.

---

## 2. How a strategy runs

MSF 1.1 · Execution model — the backtest walks the history; live re-runs the strategy when something can change and evaluates the order book on every tick.

### 2.1 Backtest and live

- **Backtest** walks the history bar by bar and executes orders with the simulator's price, slippage and commission. To give the same record as live, it has to run the strategy at the moments of §2.3 and evaluate the order book inside the bar (§6.9).
- **Live** runs the strategy many times. Each run walks the whole window of bars again, and the engine discards what already happened (the replay, §2.4). Between runs only what the engine keeps survives: the record (`engine.entries`), the position, the order book and `engine.persist` / `engine.custom`. Local variables start fresh on every run.

**Consequence: the result cannot depend on how many times the function runs.** Mental test: imagine the function killed and restarted fifty times inside one bar. Everything that must hold across those restarts is read from the engine or kept in `engine.persist`.

### 2.2 The tick, the forming bar and the window

- **The tick.** Every trade the exchange publishes (an aggregated trade) is a tick. With each tick the engine updates the **forming bar**: its `open` is the first tick's price, `high`/`low` the extremes so far, `close` the latest tick.
- **The first tick of a bar** is the first trade the engine receives with that bar's `open_time`. A late trade from an earlier bar is never the first of anything. The first tick after deploy is the first of its bar.
- **What the strategy receives:** `data` holds the closed bars of the window plus, as its last row, the forming bar with its OHLC up to the tick of that run.
- **The window:** while flat, the last closed bars `warmup_spec` asks for. With a position open, its start stays where it was at entry and the window grows until the position closes. No decision may depend on the window's length: the backtest receives the whole history.
- **When a bar closes,** the engine closes it with the trades it saw, on the first tick of the next bar, and later confirms it with the exchange's official kline (§10.6).

### 2.3 When the strategy runs

MSF 1.1 · When the strategy runs — on a new bar, when a book order fires, after a result and when its data changes; the book is evaluated on every tick.

In live the strategy runs **at most once per tick**, on a tick where:
1. **a bar starts** (its first tick);
2. **a book order fires** (an exit or an entry trigger): the strategy runs on that same tick and sees the order already applied;
3. **it follows a result:** every operation that entered the record (a fill, a not-executed request, a deposit or a withdrawal) makes it run on the next tick, with the real result;
4. **its data changed:** a kline or a backfill arrived, **an auxiliary bar closed** (also in the middle of the primary bar, §8.3), the `order_size` changed, safe mode changed, or the feed had an outage;
5. **the equity or the streaks changed through something other than an order of this tick**: on live real trading, the fee or the price the exchange confirms after an order (written into its record, §3.1); on live real and on demo, a deposit or withdrawal by the user, which the engine applies between runs (§10.8).

On other ticks the strategy does not run, but **the order book is evaluated against every tick** (§6.9).

The strategy also runs in the middle of a bar, and what it requests there (the stop of an entry trigger that just fired, the take-profit of a new lot, a re-entry) applies from that tick. A strategy that follows the rules gives the same record whether it runs on every tick or only on these; what it cannot assume is that it runs **once per bar**.

### 2.4 The replay and the request key

MSF 1.1 · Replay and request key — which rows can act, and why signals must be constant.

On every run the loop calls `engine.on_bar` on every row, as in the backtest, and the engine discards what already happened:
- **Rows before the last processed bar are history.** On them no request does anything (book orders and `set_exit` included), and `buy()` / `sell()` return None.
- **The last processed bar is evaluated again:** the bar that was forming on the previous run is processed again, now closed. That is why a decision on `[i-1]` is requested on the first run of bar `i` and goes out at that tick — the open of `i`, the same moment the backtest decides on `[i-1]` and fills at `o[i]`.
- **The forming bar** runs on every run.
- **Warmup bars** never trade (§2.7).

**The key of a market request** is (bar, type, signal, lot, how many times that same request was made in the run). A request already in the record with the same key does nothing. Five rules follow:
- **`signal` must be a constant string for a given decision.** A signal built from a changing value (the price, a counter the strategy keeps, `c[i]`, a formatted indicator) is a new key whenever the value changes, and every new key is another order.
- **The number and order of identical calls on a bar must not change between runs.**
- **`size` and `price` are not part of the key:** the first request of the bar wins.
- **The key does not include the trade.** On a run in the middle of a bar, a second `buy()`, `sell()` or `close()` with the same `signal` on the same bar does nothing, even for another trade: a re-entry with the previous entry's signal does not enter, and a second close leaves the position open. To close a re-entry on the same bar, use the order book, whose orders belong to their trade (§6).
- **An entry trigger without `rearm` follows the same rule:** it fires once per bar per `signal`, executed or not (§6.3).

```python
engine.buy(signal="BUY_RSI_OVERSOLD")                    # constant: one order per decision
```

```python wrong
engine.buy(signal=f"BUY rsi={rsi_arr[i-1]:.1f}")        # a new key whenever the value moves: extra orders
```

**Book orders** do not use this key: they are identified by their name and anchor, and requesting the same order again does nothing (§6.8). **`bar=`** replaces the bar of the key with an auxiliary bar (§8.4).

### 2.5 What happens on a tick where the strategy runs

1. **`on_bar` on the forming bar** evaluates the book against the tick's price: whatever crossed fires, and the position already reflects it.
2. **The rest of the code** runs with that applied. If an exit left the position flat, the strategy sees it flat and may enter again on that same tick.
3. **What the strategy requested or changed** is evaluated against the same tick: an order requested already crossed fires here.
4. **Orders go to the exchange** in the order they were requested, each against the real position after the previous ones.
5. **The consequences of each fill** (the other leg of an OCO dies, a `modify` applies, an `after=` order activates) are evaluated again against the same tick, without running the strategy, up to 10 rounds; whatever remains, on the next tick.
6. **At the end of the tick** the book catches up with the position: orders of a trade or lot that closed leave the book, and an entry with `rearm` whose lot closed is re-armed, which applies from the next tick. An entry trigger without `rearm` that already fired on this bar is not armed again on it.

### 2.6 There is no "pending" state: the price of a market order

MSF 1.1 · Market order price — the tick's price; avg_cost and everything computed from the entry come from it in the same run.

A market `buy()`, `sell()` or `close()` updates the position immediately, and the rest of the code sees it (`is_long`, `qty`, `avg_cost`). After the run the order goes to the exchange, and its real result — executed with price, quantity and fee, or not executed with a reason — is in `engine.entries` from the next run on. A strategy never waits and never tracks orders: it reads what happened.

**The price it is recorded at** is the price of the tick where the order goes out: the forming bar's close at that moment. In demo, plus the slippage (§9): that is its fill. Everything computed from the entry **in that same run** uses that price:
- `engine.avg_cost`;
- the quantity with `fixed_value` or `percent_of_equity` (with the price before slippage);
- a level the strategy computes from `avg_cost`;
- what the engine computes when it arms a book order: a `tp_pct`, `sl_pct` or `trailing_pct`, the base of a `size_pct` and a trailing's initial extreme.

In live real trading the exchange sets the fill, which can differ from the market price by its slippage: what was armed in the entry's run keeps the market price, and from the next run `avg_cost` is the fill.

**A book exit is recorded at the price of the tick that fired it, not at its level** (a TP at 101 fired by a tick at 101.2 exits at 101.2). Also on a gap, and also a short's stop.

### 2.7 Warmup

- In live, the bars loaded at start only warm up indicators: on them `engine.is_warming_up` is True and no request does anything.
- The strategy starts flat, with no record, with an empty book, and `engine.custom` holds only the reserved streak keys (both 0).
- In backtest `is_warming_up` is always False.
- **A live strategy is never restarted:** its record lives in memory. Stopping it and deploying again is a new strategy, flat.

### 2.8 Errors

- **Backtest:** an exception from the strategy or an `EngineError` fails the run and shows the error.
- **Live:** it goes to safe mode (§10.1): everything requested in that run is discarded, armed exits keep working and entries are blocked.
- **Invalid arguments** to the API (§6) raise `EngineError` on any row, warmup and history included, so the error shows in the backtest before live. The exception is `bar=`: whether its auxiliary bar exists is checked only on the rows that can trade (§8.4).

### 2.9 How the app's backtest reproduces this

- **The row loop is re-run, not the function.** The backtest prepares the loop whose body calls `engine.on_bar(...)` — a `for` over the rows, with `on_bar(bar=..., time=...)` as its own statement, not inside an `if` — and repeats that **body** at each moment of §2.3 that exists in history (a bar's start, a book order firing, the tick after a result, an auxiliary bar closing), with the engine's state at that moment. Same arrays, same `persist`, same indicators. Without such a loop the strategy runs as a plain single pass; with `msf_version = "1.1"` declared and no such loop, the backtest refuses it.
- **The ticks are sub-bars.** History has no trades, so each bar is replayed as sub-bars: with intrabar simulation on, the bars of a finer timeframe (§2.10); with it off, the bar itself as its only sub-bar. Each sub-bar is walked open → low → high → close or open → high → low → close — with intrabar on, following each sub-bar's colour; with it off, the side adverse to the position first (flat: the candle's colour). The open of each sub-bar is a jump; inside a continuous stretch **every level crossed is a virtual tick at that price**, where the whole procedure of §2.5 runs. So a level crossed continuously fills at its level (plus slippage), a jump fills at the jump's price with `(gap)`, and the strategy runs at the virtual tick where its order fired.
- **The forming row is the row being run.** Inside the loop, `i == len(data) - 1` (also `i == n - 1` with `n = len(data)`, and `>=`, `!=`, `<`) is rewritten to mean "this row is the bar in formation", which every run of a row is and the re-evaluation of the previous row is not. Write the comparison literally like that.
- **`data_aux` is cut at each run.** Inside the loop, reads of `data_aux` and of names bound to it before the loop (`btc = data_aux.get("btc")`) see only the auxiliary bars closed by the run's moment. Code before the loop sees the full frames — which is why the alignment by close time of §8.2 is the safe pattern for vectorized auxiliary work.
- **An auxiliary-close run happens at the end of the sub-bar that contains the close.** Without intrabar that sub-bar is the whole primary bar, so a market order asked there fills at the primary bar's close — later than live. A strategy that acts on a faster auxiliary's close (§8.3, §8.4) needs intrabar with a timeframe that divides the auxiliary's interval (1m always does).
- **A market order's result is in `engine.entries` in the same run** (live: from the next run, §2.6). In the run that asks, use the id `buy()` returned and `engine.avg_cost`, never a re-read of `entries`.
- **Rejections, feed outages, dust, kline corrections and safe mode** do not exist in history (§10).

### 2.10 Intrabar simulation: when one bar touches both the TP and the SL

The book gives the same LEVEL in backtest and live. Which level the price reached first inside one bar depends on how finely the backtest resolves the bar — the one place where a correct strategy can still produce two different numbers.

**Intrabar simulation is off by default**, in every entry point. With it off, a bar whose range spans both levels is booked as the **stop**, never the take-profit — conservative on the tie, but an assumption about sequencing, not a measurement. Turning intrabar on can therefore make a result look *better*, not worse. Entry triggers, partials and mid-bar runs are resolved by the same sub-bars.

**With intrabar on**, the bar is replayed at a finer timeframe. It is **mapped, not 1-minute**:

| Chart | Replay | Chart | Replay | Chart | Replay |
|---|---|---|---|---|---|
| 1m | 1m | 1h | 15m | 8h | 2h |
| 3m | 1m | 2h | 30m | 12h | 4h |
| 5m | 1m | 4h | 1h | 1d | 4h |
| 15m | 5m | 6h | 1h | 1w | 1d |
| 30m | 5m | | | 1M | 1w |

The finer dataset has to be downloaded and cover the window (in the Creator a missing one is an error; in the Optimizer it silently degrades — see `mindstrat://settings`).

- For anything that exits or enters through the book, a run **without** intrabar is a draft, not a result. Enable it on any run whose numbers you intend to compare, save, or act on.
- Size the take-profit and the stop so that a single bar rarely spans both: that removes the ambiguity instead of measuring it more finely, and it also holds in live.
- Two runs of the same code on the same data, one with intrabar and one without, are both legitimate and will disagree. Nothing in the app records which one produced a saved number, so say which you used when you report one.

---

## 3. engine.entries — the record of what happened

MSF 1.1 · engine.entries — every operation, executed or not; the single source of truth for trading facts.

### 3.1 What a record says

`engine.entries` is a read-only sequence with one record per operation, oldest first: every entry and every close, from the start of the run (live: since deploy), executed or not. The engine writes it — in live, from the exchange's confirmations; in backtest, from the simulation. The strategy only reads it. Deposits and withdrawals are another view of the same record, `engine.capital_moves` (§9), with the same id sequence: `entries` holds only orders.

Field meanings (the field list itself is in §0):
- `id` — unique, increasing; a close references entries by this id. A `lot` is always the id of an entry (`buy`/`sell`), never of a close.
- `time` — the `time` passed to `on_bar` on the row that made the request. A request made while the last bar is evaluated again carries that bar, even if it goes out on the first tick of the next one. A book exit carries the bar of the tick where it fired.
- `type` — `"buy"`, `"sell"` (entries) or `"close"`.
- `signal` — §3.2.
- `price`, `size` — executed: what was executed (live: the exchange's average price and quantity; on spot the quantity is net of a fee charged in the base asset). Not executed: the market price at that moment and the requested quantity.
- `fee` — the commission in quote currency. Live futures: 0 (the real commission arrives later and only updates the trade's final PnL); live spot with a fee in BNB: not converted.
- `slippage` — the slippage applied, in money: in demo and backtest, the simulator's; in live real trading 0 (the exchange's price already includes it). Not-executed records have 0.
- `status` — `"executed"` or `"not_executed"`; `reason` says why it was not executed (§3.3).
- `remaining` — entries only: how much of that entry is still open. Closes reduce it.
- `lots` — closes only: `{entry id: quantity}` the close took from each entry.
- `orden`, `orden_tipo`, `gap` — only on operations of a book order (`close(...)` with a condition, `buy`/`sell(when=)`): its name; `"TP"`, `"SL"`, `"TRAILING"` or `"TRIGGER"`; and whether it fired on the bar's first tick. **They do not exist on other records:** `r["orden"]` raises `KeyError` there (and an exception in live is safe mode) — read them with `r.get("orden")`. `set_exit` exits do not have them: their gap is in the signal. **The app's backtest currently writes these three keys on every record (as None)**, so `r["orden"]` does not fail there — it fails in live. Always use `r.get(...)`.

Records are live views: an entry's `remaining` drops when a later close takes from it. Never mutate a record or keep your own copy of these facts.

### 3.2 Signals

| Operation | `signal` |
|---|---|
| Market `buy()` / `sell()` / `close()` | the request's |
| A `set_exit` exit | `TP LONG`, `SL LONG`, `TRAILING LONG` (or `SHORT`), plus `" (gap)"` if it fired on the bar's first tick |
| A book exit (`close(...)` with a condition) | the `set_exit` text plus `" · name"`: `TP LONG · TP1`, `SL SHORT (gap) · SL` |
| An entry trigger | its name, as is |
| The daily cap's forced close (§6.12) | `MAX ORDERS LONG` / `MAX ORDERS SHORT` |
| A remainder written off as dust | `DUST` |

### 3.3 Operations that were not executed

In backtest, except where marked, every request executes or raises `EngineError`.

| `reason` | Applies to | When | Where |
|---|---|---|---|
| `no_position` | close | requested when the position was already flat | live |
| `lot_not_open` | close with `lot=` | that entry is not open (never executed, or already closed) | live |
| `qty_below_min` | entry or close | the quantity rounds below the symbol's minimum; not sent, the user is alerted (§5.6) | live (the app's backtest: only when the step rounds it to 0) |
| `insufficient_balance` | entry | the exchange rejected it for balance or margin; the strategy continues | live real |
| `below_exchange_minimum` | `DUST` close | what stayed open is below the minimum and is written off (§10.4) | live |
| `close_failed` | close | the close could not be completed; the strategy stops (§10.3) | live real |
| `feed_disconnected` | entry | requested on a bar that closed during a feed outage, with a position open when it started (§10.5) | live |
| `safe_mode` | entry | safe mode is active (§10.1) | live |
| `opposite_position` | entry | against the open position: goes to safe mode | live |
| `order_rejected` | entry | the exchange rejected it for something other than balance (§10.2) | live real |
| `order_unknown` | entry | it is not known whether it executed: goes to safe mode (§10.2) | live real |
| `spot_no_short` | entry | a sell without a position on spot (§5.5) | live and backtest |
| `no_position_to_add` | entry with `with_position` | it reached the exchange with no real position to add to | live |
| `order_anchor_closed`, `order_complete` | book close | the order's trade or lot is no longer open, or the order has nothing left to close | live |
| `aux_bar_past`, `aux_bar_late` | entry with `bar=` | that auxiliary bar cannot decide that entry (§8.4) | live and backtest |
| `max_intraday_filled_orders` | entry | the day's cap of `engine.max_intraday_filled_orders` was reached (§6.12) | live and backtest |
| `insufficient_available` | withdrawal (`withdraw`, in `capital_moves`) | the amount exceeds the available capital (§9) | live and backtest |

### 3.4 Reading patterns

MSF 1.1 · Reading engine.entries — helper functions for the last operation, the open trade and the open lots.

Read facts from `entries` when a decision needs them, and derive them fresh on every run. **These helpers are not part of the engine.** A strategy that uses one copies it into its module as a module-level function (after `warmup_spec`, §1.1). `engine.last_executed()` and `engine.trade_records()` do not exist.

```python
def last_executed(engine):
    """The most recent executed operation, or None."""
    for r in reversed(engine.entries):
        if r["status"] == "executed":
            return r
    return None


def trade_records(engine):
    """Every record of the open trade (entries, closes, not-executed requests), oldest first.
    Walks back from the newest record until the executed entries account for engine.qty."""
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


def open_entries(engine):
    """Executed entries of the open position that still have quantity, oldest first: the open lots."""
    out, left = [], engine.qty
    for r in reversed(engine.entries):
        if left <= 1e-9 * max(engine.qty, 1e-12):
            break
        if r["type"] in ("buy", "sell") and r["status"] == "executed" and r["remaining"] > 0:
            out.append(r)
            left -= r["remaining"]
    return out[::-1]
```

Typical facts:
- **Stages of the open trade** (a pyramid, a partial) — from `trade_records`: the entries of the trade are its executed entries, and a partial was taken if it has an executed close.
- **Open lots** (DCA, grids, `close(lot=)`): `open_entries(engine)`. It lists only entries with `remaining > 0`, so it cannot count stages: a partial or a `close(lot=)` can leave an entry at 0.
- **An entry's id, to use it on a later bar,** comes from `entries`, never from a local variable: on a history row `buy()` returns None.
- **Bars since the last entry:** compare times, not indices — `(tms[i] - last_entry_time) // bar_interval` with `bar_interval = tms[1] - tms[0]`.
- **The capital:** never summed by hand. `engine.equity` and `engine.available` come from the record (§9), deposits and withdrawals included.
- **Did my last request execute?** On the next run, find the record by its signal and bar time and read `status` and `reason`.
- **Whether a book order already filled:** `engine.orders` (`status == "ejecutada"`, §6.6).

Converting `time` to a date (for calendars and sessions) — detect the unit from the value:

```python
unit = "ms" if int(tms[-1]) > 10**12 else "s"
day_of_month = pd.to_datetime(int(tms[i]), unit=unit, utc=True).day
hour = pd.to_datetime(int(tms[i - 1]), unit=unit, utc=True).hour     # the closed bar's hour
```

**What happened on the current bar makes a decision change mid-bar.** In live the strategy runs again inside the bar after every result (§2.3), and what happened on bar `t` is already in the record. A decision that counts it can change on that run and go out mid-bar, at that tick's price — for example, a lot sold earlier on this bar frees its cost in `engine.available` and allows a buy at that tick. That is valid when it is what the strategy wants. **When the decision is about the closed bar, take facts only from records of earlier bars** (`int(r["time"]) < int(tms[i])`).

For strategies with many open lots (DCA, grids), build the facts incrementally inside the loop: keep a local cursor over `engine.entries` and advance it only over records of earlier bars, so each record is read once (`mindstrat://msf/examples` Example 7). That cache is local and rebuilt on every run — never stored in `persist` (§4).

```python
seen, spent, received = 0, 0.0, 0.0                         # local, rebuilt on every run
for i in range(1, n):
    engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))
    recs = engine.entries
    while seen < len(recs) and int(recs[seen]["time"]) < int(tms[i]):   # only bars before this one
        r = recs[seen]
        seen += 1
        if r["status"] == "executed" and r["type"] == "buy":
            spent += r["price"] * r["size"] + r["fee"]
        elif r["status"] == "executed" and r["type"] == "close":
            received += r["price"] * r["size"] - r["fee"]
```

### 3.5 Facts about live

- `entries` covers everything since deploy, including operations older than the current window.
- Prices and quantities are the exchange's, so the position can differ slightly from what the strategy requested (fills, fees, rounding to the symbol's step).
- It grows for the life of the strategy (about 1 KB per operation).

---

## 4. State: what goes in persist

MSF 1.1 · engine.persist — only what the strategy computes or decides; trading facts come from the engine.

### 4.1 The rule

| | Trading facts | Strategy state |
|---|---|---|
| Where | `engine.entries`, `qty`, `avg_cost`, `equity`, `engine.orders` | `engine.persist` / `engine.custom` |
| Who writes | Only the engine | Only the strategy |
| Examples | open lots, number of entries, the capital (`equity`, `available`) and the deposits made (`capital_moves`), time of the last entry or close, whether a TP1 already filled, whether the last trades lost (the streak keys, §9) | talipp indicator objects, "highest high of the month", a cooldown the strategy decided |

**If it happened in the trading, read it from the engine; if the strategy computes it, keep it in `persist`. Never keep in `persist` something the engine already knows.** A copy drifts from the truth whenever an order is not executed (rejection, warmup, outage, minimum size), and the strategy then acts on positions that do not exist.

Prefer deriving from the window over accumulating: a value that can be computed from the bars in `data` (declare a `warmup_spec` long enough) survives any replay with no extra code.

### 4.2 persist semantics

```python
obj = engine.persist(key, factory=None)
```

- Returns `engine.custom[key]` if it exists (the same object, not a copy); otherwise calls `factory()`, stores and returns it; with no factory, returns None.
- **Backtest:** `custom` starts empty on each run (and on each Optimizer trial).
- **Live:** `custom` is kept between runs; `persist` returns the same object every run, which is how talipp indicators keep their history.
- **Reserved keys:** `custom["consecutive_wins"]` and `custom["consecutive_losses"]` are maintained by the framework (live: real exchange results since deploy). Read them for risk gates; never write them, and never reuse those names. In backtest they do not exist until the first closed trade (live has them from the first tick), so always read them with `.get(key, 0)`.

### 4.3 Accumulating per bar without double counting

When a value must be accumulated bar by bar in `persist`, guard it with the timestamp of the last bar processed — every run walks the same closed bars again:

```python
state = engine.persist("swing_state", factory=lambda: {"last_t": -1, "highest": None})
for i in range(1, n):
    engine.on_bar(bar=(float(o[i]), float(h[i]), float(l[i]), float(c[i])), time=int(tms[i]))
    bar_t = int(tms[i - 1])                      # the closed bar this iteration evaluates
    if bar_t > state["last_t"]:
        if state["highest"] is None or h[i - 1] > state["highest"]:
            state["highest"] = float(h[i - 1])
        state["last_t"] = bar_t
```

- Use timestamps, never indices: indices shift as the live window slides.
- **Update before you read.** A strategy that reads its `persist` before updating it with the closed bar decides one run late; in live that run can be one in the middle of the bar (after a result or a fired order), and then it no longer matches the backtest.
- **Never write it on every call** without the bar guard: the result would depend on how many times the strategy runs.

---

## 5. Market orders and the position

MSF 1.1 · Market orders — net position like an exchange; entries, closes, lots, sizing and the symbol's limits.

A market order (`buy()`, `sell()`, `close()` without a condition) goes out on the tick where the strategy runs and requests it: for a decision on `[i-1]`, the bar's first tick — or mid-bar, if that decision also depends on the position or the record (a book exit just left the position flat). What must happen when the price touches a level does not go here: it goes in the order book (§6).

### 5.1 One net position

- One net position per strategy, like an exchange account: long, short or flat.
- `buy` while long adds to the position (pyramid) and `avg_cost` becomes the quantity-weighted average. `sell` while short does the same for shorts.
- **`buy` while short is an entry against the position:** in backtest `EngineError`; in live it is not executed (`opposite_position`) and goes to safe mode. To reverse, close first and then open, or use a stop and reverse with the book (§6.11):

```python
if engine.is_short and buy_signal[i - 1]:
    engine.close(signal="CLOSE_SHORT_FLIP")
if engine.is_flat and buy_signal[i - 1]:
    engine.buy(signal="BUY_FLIP")
```

### 5.2 buy and sell

- **They return the entry's id.** On a replay of the forming bar and of the last processed bar they return the same id; on a history row, None. The id lets the same run arm an order for that lot (`close(after=id, …)`, §6.2).
- **Never pass `price`.** In backtest an explicit price fills at that price; in live it is ignored (the order is recorded and sized at the market price). The two would give different prices.
- **`size`** in units of the base asset. Without `size`, the quantity comes from `capital_cfg` (§5.4).
- **With `bar=(aux_key, open_time)`** the entry was decided by that auxiliary bar (§8.4).

### 5.3 close at market

- `close()` closes the whole position.
- `close(size=x)` closes part of it, taken from the oldest open entries first (FIFO).
- `close(lot=entry_id)` closes what remains of that entry; with `size`, part of it.
- `close(size_pct=p)` closes `p` percent of what is open — of the position, or of the lot with `lot=` — as the run sees it.
- **With `bar=(aux_key, open_time)`** the close was decided by that auxiliary bar: one close per auxiliary bar on each primary bar (§8.4).

The PnL is always computed against `avg_cost`, which does not change on a partial. Closing the last open entry closes the position.

| Impossible request | Backtest | Live |
|---|---|---|
| close while flat | `EngineError` | `not_executed` / `no_position`, no order |
| `lot=` of an entry that is not open | `EngineError` | `not_executed` / `lot_not_open`, no order |
| size larger than the position or the lot | `EngineError` | reduced to what is open |

Guard every close with `engine.is_long` / `engine.is_short`, and size closes from what `entries` says is open — never from a total kept by the strategy.

### 5.4 Sizing

Without `size`, from `capital_cfg`:
- `fixed_value` → `order_size / price`, with the price of the tick where the order goes out, before slippage (§2.6);
- `fixed_qty` → `order_size` units;
- `percent_of_equity` → `order_size` percent of `engine.equity`, divided by the same price. The equity is the run's, with the run's own deposits and withdrawals (§9).

The user can change `order_size` from the app while the strategy runs: it applies from the next entry, a pyramid of the open trade included (§10.8).

### 5.5 Spot

**Spot accounts have no shorts.** `sell` opens a short only on futures. On spot a sell without a position is not executed (`spot_no_short`) and the user is alerted. A strategy meant for spot only uses `buy` and `close`. On spot, a buy's quantity is net of the fee when it is charged in the asset.

### 5.6 The symbol's limits

- **The step.** Every quantity sent is rounded **down** to the symbol's step (23.5 with a step of 1 executes as 23).
- **The minimum quantity.** An order that rounds below the minimum is not sent: it is recorded `not_executed` (`qty_below_min`) with the requested quantity and the market price, and the user is alerted. The strategy continues. The exception is a close when the whole position is below the minimum: that is dust (§10.4). **The app's backtest does not apply the exchange minimum** (nor dust): it rounds every quantity down to the step, and only a quantity the step rounds to 0 is recorded `qty_below_min`. Keep `order_size` comfortably above the exchange minimum so the two never differ.
- **The minimum notional.** An entry the exchange rejects for its minimum notional goes to safe mode (§10.2); a close it rejects follows the failed-close path (§10.3). Demo does not check it. Keep `order_size` above the exchange minimum.
- **A remainder that cannot be requested.** If an order executes for less than requested and what is left does not reach the step or the minimum, it is not requested: the order is complete.
- **Dust:** what stays open below the minimum, which no order can close, is written off (§10.4).

### 5.7 Managing an open position with market orders

MSF 1.1 · Management guard — act on the open position at market only if its last executed operation is from an earlier bar.

A signal exit, a partial or a pyramid **at market**, decided on the closed bar, is guarded: **manage only if the last executed operation is from an earlier bar** (`last_executed(engine)["time"] < tms[i]`).

```python
last = last_executed(engine)
can_manage = last is not None and int(last["time"]) < int(tms[i])

if engine.is_long and can_manage and exit_long_signal[i - 1]:
    engine.close(signal="EXIT_LONG")
```

- At most one management action per bar, and none on the bar of the entry, however many times the strategy runs. The guard applies in backtest too.
- **Book orders do not need it:** requesting them again does nothing (§6.8). What depends on a price level (a partial at a take-profit, a pyramid on a breakout) goes in the book.
- A flip on one signal (`if engine.is_short: close(...)` then `if engine.is_flat: buy(...)`, with buy and sell signals that are never true on the same closed bar) does not need it.
- A DCA that adds lots mid-bar on purpose (`mindstrat://msf/examples` Example 2) does not need it either: its key already allows one buy per bar.

---

## 6. The order book

MSF 1.1 · Order book — exits and entries that wait for a price condition and fire on the tick where the price reaches it.

### 6.1 What it is and when to use it

The book holds the orders that wait for a price condition:
- **exits with a condition:** `close(tp=…, sl=…, trailing=…, …)` (§6.2);
- **entry triggers:** `buy` / `sell(when=…)` (§6.3);
- **`set_exit`** exits, a shortcut (§6.7).

**A book order is not an exchange order.** The engine evaluates it on every tick, whether or not the strategy runs, and when its condition is met it sends a market order. So an exit or an entry at a price executes on the tick the price gets there, not on the next bar.

| I want | Use |
|---|---|
| Exit the whole position at a TP, a SL or a trailing | `close(tp=…, sl=…, signal=…)` or `set_exit(...)` |
| Sell part at a level | `close(size_pct=50, tp=…, signal="TP1")` |
| TP and SL as a percent of the entry price | `close(tp_pct=…, sl_pct=…, signal=…)` |
| One TP per lot (DCA, grid) | `close(lot=id, tp=…, signal="TP")` |
| A TP / SL from the real fill price | `close(after=id, tp_pct=…, signal=…)` |
| Move the SL to the entry when TP1 fills | `modify("SL", when_filled="TP1", sl_at="entry")` |
| Enter if the price breaks a level | `buy(when=engine.above(level), signal=…)` |
| Enter if the price drops to a level | `buy(when=engine.below(level), signal=…)` |
| Add to the position at a level | `buy(when=…, with_position=True, signal=…)` |
| A grid that re-arms itself (re-buys each level as soon as its lot closes: not recommended unless needed) | `buy(when=engine.below(level), rearm=True, signal=…)` + `engine.max_intraday_filled_orders(n)` |
| Cap the executed orders per day (a safety brake) | `engine.max_intraday_filled_orders(n)` (§6.12) |
| Remove an order | `cancel(name)` |
| Exit on an indicator signal | `close()` at market, decided on `[i-1]` (§5) |
| Exit after N bars | `close()` at market with `engine.bars_in_trade` |

**The name.** Every book order is requested with `signal`, which is its name: it identifies the order within its anchor and appears in the signal of its operations (§3.2). Requesting with the same name and the same anchor is requesting **the same order**.

**The anchor** is what the order closes or belongs to: the whole position, a lot, or nothing (an entry trigger without `with_position`). **Every order dies with its anchor** (§6.10).

### 6.2 Exits with a condition: close(...)

A `close` with `tp`, `sl`, `trailing` or their `_pct` does not close now: it arms an exit in the book.

**The condition:**
- `tp` and `sl` are prices; `trailing` is a price distance.
- `tp_pct`, `sl_pct` and `trailing_pct` are percents of a reference price `ref`, with `p` = percent / 100:

  | | Long | Short |
  |---|---|---|
  | `tp_pct` | `ref × (1 + p)` | `ref × (1 − p)` |
  | `sl_pct` | `ref × (1 − p)` | `ref × (1 + p)` |
  | `trailing_pct` (the distance) | `ref × p` | `ref × p` |

- **Several conditions in the same request form an OCO:** when one leg exits, the other dies.
- Every value must be positive and finite.

**The anchor and the reference of the percents:**
- **no `lot`, no `after`:** the whole position; the reference is the average cost when armed;
- **`lot=id`:** that entry's lot; the reference is the lot's price;
- **`after=id`:** that entry's lot, and the order **waits for its fill**: the percents use the real fill price and `size_pct` the net executed quantity. Request it in the same run as the entry, with the id `buy()` returned. Without a quantity it closes only what is left of that lot, not a later pyramid.

The percents use the reference at the moment the order is armed and **stay fixed while the strategy requests the same thing**: they do not follow a pyramid. For a level that follows the average, request it with a price: `sl=engine.avg_cost * 0.98` changes with each pyramid, so the request changes and the order is replaced.

**The quantity:**
- without `size` or `size_pct`: whatever is open of the anchor when it fires;
- `size`: in units;
- `size_pct` (above 0, up to 100): a percent of what is open of the anchor when armed. A later pyramid does not change it while the request is the same; a request that changes recomputes it with what is open at that moment. It is always of what is really open: if earlier on the same tick an entry or a close executed for a different quantity than requested, the base is corrected with what executed.

Each exit closes what it still has to close, capped at what is open of its anchor.

**`signal` is required:** a non-empty string other than `"CLOSE"`.

**Errors (`EngineError`):** with `price`; `size` and `size_pct` together; a price and its percent together (`tp` and `tp_pct`, `sl` and `sl_pct`, `trailing` and `trailing_pct`); `lot` and `after` together; a non-positive, NaN or infinite value, or `size_pct` outside (0, 100]; a `lot` or `after` that is not an integer (a `bool` neither); `after=` without a condition; with `bar=`.

**Ignored without error:** requested while flat; with a `lot` that is not open; with `after=None`, or with an `after` of an entry that did not execute, that belongs to another trade or whose lot already closed.

**Returns:** nothing.

```python
# TP1 for half, TP2 for the rest and a SL, all from the average cost.
if engine.is_long:
    engine.close(size_pct=50, tp_pct=1.5, signal="TP1")
    engine.close(tp_pct=3.5, signal="TP2")
    engine.close(sl_pct=2.0, signal="SL")
```

### 6.3 Entry triggers: buy / sell(when=...)

- **The condition:** `engine.above(level)` fires with price ≥ level; `engine.below(level)` with price ≤ level. Both work with `buy` and `sell`: a breakout buy is `buy(when=engine.above(…))`, a dip buy is `buy(when=engine.below(…))`. The level must be positive and finite.
- **The quantity:** `size` in units, or the `order_size` in force when it fires, computed with that tick's price (§5.4).
- **Without `with_position`:** it opens, or adds to a position on the same side. **It has no anchor:** it stays armed until it fires or is cancelled, also with a position open and after the trade closes. If it fires on the side opposite to an open position it is an entry against the position: in live, safe mode. **When a position opens, cancel the opposite trigger** (`mindstrat://msf/examples` Example 3).
- **With `with_position=True`:** it only adds to the position (a pyramid). Requested while flat it is ignored, and it dies with its trade.
- **Without `rearm`, it fires once per bar per `signal`**, like a market entry (§2.4): executed or not, it is consumed until the end of the bar where it fired, and requested again on that bar it is not armed, even if its trade already closed. This holds with `with_position` too. Once executed it also stays consumed while the trade of its entry lives — the whole position: a grid level without `rearm` does not re-buy while other lots are open. If that trade closes on a later bar, it can be requested again from the next run.
- **With `rearm=True`:** once executed, it re-arms by itself when **its own** lot closes, without the strategy requesting it again and without waiting for the rest of the position, also within the same bar: it is re-armed at the end of the tick where the lot closes and can fire from the next tick. It re-arms with the level and size of its last accepted request: while its lot is open, a request with another level does not change it, so on re-arming it can fire at the old level before the strategy runs again — use it with levels that stay fixed while in a position. To turn it off, `cancel(name)`. **It is not recommended unless the logic needs it** (a grid that recycles each level while other lots are open): live sees every tick and, in a market that whipsaws inside the bar, it can re-enter many more times than the backtest, which sees only a few prices per bar or sub-bar. With `rearm`, always declare `engine.max_intraday_filled_orders` (§6.12).
- **Not executed** (balance, minimum, safe mode): consumed for that bar only; on the next bar, if the strategy requests it again, it applies again.
- **Returns** None while it has not fired, and its entry's id once it fired. The run of the tick where it fires can arm `close(after=id, …)`.
- **`signal` is required:** a non-empty string other than `"BUY"` and `"SELL"`.
- **Errors (`EngineError`):** with `price`; a `when` that does not come from `above` / `below`; a non-positive `size`; `with_position` or `rearm` without `when`; `when` together with `bar=`.

```python
# A breakout of the highest high of the last 20 closed bars.
if engine.is_flat:
    engine.buy(when=engine.above(float(upper[i - 1])), signal="BREAKOUT")
```

### 6.4 modify: move a level when another order fills

When the order `when_filled` fills, `modify` moves the TP or SL of the order `signal`. It is how a break-even is built.

- **Exactly one** of `tp`, `sl` or `sl_at`: `sl_at="entry"` is the price of the trade's first entry, or the lot's price if the order belongs to a lot; `sl_at="avg"` is the average cost when it applies.
- **It acts only on orders of `close(...)` with a condition.** On `set_exit` levels it does nothing and raises no error: build a break-even with `close(...)`.
- **`when_filled` must be an order of `close(...)` with a condition.** The fill of an entry (a pyramid included) or of a `set_exit` exit does not apply a `modify`.
- **It applies to every order named `signal` in the trade** (the whole-position one and each lot's), when an order `when_filled` of the same anchor fills, or when one of the two is of the whole position: one lot's TP1 does not move another lot's SL.
- **Request the order first, then the `modify`.** The `modify` hooks onto the orders named `signal` that exist when it is called. If it is called before the order it moves in the same run, that run does not hook it. A `modify` requested after `when_filled` already filled does not apply: the strategy can see that in `engine.orders` and request the level directly.
- **It applies once.** Requesting exactly the same `modify` again does nothing. With another value it is another `modify`: the fill applies every pending one, in order, and the last one wins.
- **Also on a partial execution:** if `when_filled` executed part and its remainder did not execute, the `modify` still applies.
- **A break-even applied on the entry's tick exits at once:** the consequences of a fill are evaluated against the same tick, and a SL at the entry price is already crossed (in demo always, since the fill is the tick's price or worse). To leave room, use a level with an offset: `modify(…, sl=…)`.
- **The level it set is kept** when the strategy requests the order again unchanged, or changing something other than the level (for example the quantity). If the strategy requests another level, its own wins: that is how it keeps moving its stop.

```python
# TP1 of 50% at 101, SL at 98; when TP1 fills, the SL moves to the entry.
if engine.is_long:
    engine.close(size_pct=50, tp=101.0, signal="TP1")
    engine.close(tp=103.0, signal="TP2")
    engine.close(sl=98.0, signal="SL")
    engine.modify("SL", when_filled="TP1", sl_at="entry")
```

### 6.5 cancel

`engine.cancel(name, lot=None)` removes the order `name` from the book: the whole-position one, a lot's (`lot=id`), or an entry trigger.
- It does not cancel an order already sent to the exchange, nor a consumed one.
- It does not act on `set_exit` exits (for that, `set_exit` with 0 in the level).
- An entry with `rearm` already executed stops re-arming; its lot stays.

### 6.6 engine.orders

The book orders the strategy can see: those of the current position (including `set_exit` ones and the consumed ones of an anchor still alive) and the entry triggers without an anchor, also while flat. Each is a dict:

| Field | Meaning |
|---|---|
| `name` | its name (`signal`) |
| `type` | `"TP"`, `"SL"`, `"TRAILING"` or `"TRIGGER"` |
| `price` | the level (None for a trailing, and for an `after=` order while it waits) |
| `distance` | a trailing's distance (None for the others) |
| `size` | the quantity. None is all that is open of the anchor for an exit, and the `order_size` when it fires for an entry; also None for an `after=` order while it waits |
| `executed` | what its group already executed |
| `anchor` | `("trade", id of its first entry)`, `("lote", id)` or None (an entry without `with_position`, and `set_exit` exits) |
| `status` | `"viva"`, `"esperando"` (`after=`), `"disparada"` (sent), `"suspendida"` (another leg of its group was sent), `"ejecutada"` or `"terminada"` |
| `set_exit` | whether it belongs to `set_exit` |
| `side`, `when` | on an entry: `"buy"` / `"sell"` and `"above"` / `"below"`; on an exit, None |

It does not include a trailing's extreme. Use it to know whether an order already filled, not to keep state.

### 6.7 set_exit, the shortcut

`engine.set_exit(tp=None, sl=None, trailing=None)` arms the TP, the SL and the trailing of the whole position in the book, as one OCO, with the auto-exit signals (`TP LONG`, `SL SHORT (gap)`).
- `tp` and `sl` are absolute prices; `trailing` is a distance. None keeps a level; 0, a negative number or NaN clears it.
- **Ignored while flat:** arm the levels after the entry.
- The levels survive pyramids and die when the position goes flat.
- `modify` and `cancel` do not act on `set_exit`. For a partial, a break-even or per-lot levels, use `close(...)`.
- Request it on every run with the position open (§6.8), anchored to `engine.avg_cost` — which right after an entry is already that entry's price (§2.6). With an entry trigger, the first run with the position is the run of the tick where it fired.

```python
if engine.is_flat and entry_signal[i - 1]:
    engine.buy(signal="BUY")
if engine.is_long:                            # tp_pct / sl_pct as fractions here (2% = 0.02)
    engine.set_exit(tp=engine.avg_cost * (1 + tp_pct), sl=engine.avg_cost * (1 - sl_pct))
```

```python wrong
engine.set_exit(tp=float(o[i]) * 1.02, sl=float(o[i]) * 0.99)   # while flat: ignored
engine.buy(signal="BUY")
```

### 6.8 Requesting again

Because the strategy runs many times, it requests its orders on every run. For every book order:
- **requesting exactly the same as last time does nothing**, and does not undo an applied `modify`;
- **requesting something different replaces the order.** The trailing's extreme, what was executed and the `modify`s are kept (applied ones are not applied again);
- **if what changes is not the level**, the level an applied `modify` set is kept while it is the one in force;
- **if the order, or a leg of its group, was already sent to the exchange,** a different request applies from the next run;
- **an executed order stays consumed** while its anchor lives: requesting it again does not re-arm it. An entry trigger without `rearm` that fired, executed or not, is consumed until the end of that bar (§6.3).

**Not supported:** cancelling and requesting the same order again on every run, or clearing and re-seeding a trailing on every run (`set_exit(trailing=0)` then `set_exit(trailing=d)`). The result depends on how many times the strategy runs.

### 6.9 How the book is evaluated on every tick

MSF 1.1 · Book evaluation — when an order crosses, in what order orders fire on a tick, gaps, trailing and the fill price.

**When an exit crosses** (with the tick's price, inclusive):

| Exit | Long | Short |
|---|---|---|
| Take (TP) | price ≥ level | price ≤ level |
| Stop (SL) | price ≤ level | price ≥ level |
| Trailing | price ≤ extreme − distance | price ≥ extreme + distance |

**On every tick, in this order:**
1. **Exits.** Every exit that crossed fires:
   - **on the first tick of a bar**, everything already crossed is a **gap**: it exits at the tick's price with the `(gap)` label. Takes first, from the lowest level to the highest on a long (the reverse on a short), then stops, the tightest first;
   - **on later ticks**, stops first (the tightest first; at the same level, a SL before a trailing), then takes, from the lowest level to the highest on a long (the reverse on a short);
   - at the same level, by creation order;
   - one leg per OCO group: when one exits, the other dies.
2. **The trailing's extreme** moves with the tick's price, after the check. It starts, when the order is armed, at its reference price: the average cost, the lot's price, or the fill with `after=`. A trailing armed late does not look at the path before it.
3. **Entry triggers,** after the exits, in book order — not by level. The order is that of each trigger's first request: a request that replaces it keeps its place, and one created again after leaving the book goes last.

An exit and an entry on the same tick: the exit first, then the entry. A stop and reverse completes on one tick.

**The entry bar.** Ticks count from the entry's tick, inclusive. A high or low the bar made before the entry does not fire anything.

**An order requested already crossed** fires on the tick it is requested; on a bar's first tick, as a gap.

**The fill price.** Every order that fires goes out at market: it is recorded at the tick's price (§2.6), not at its level. In demo, that price plus slippage against the order; in live real trading, the exchange's.

### 6.10 The life of an order

- **Every order dies with its anchor:** the whole-position ones when the trade closes; a lot's when that lot closes. They leave the book at the end of the tick where they close.
- **An entry trigger without `with_position` has no anchor:** it stays armed until it fires or is cancelled.
- **An executed order stays consumed** while its anchor lives (§6.8). An executed entry leaves the book at the end of the tick where its trade closes. Without `rearm`, it can be requested again from the bar after the one where it fired, or from the next run if its trade closed on a later bar.
- **A partial execution** keeps the order alive for what is left, and the other leg of its OCO too.

### 6.11 Recipes

**A pyramid on a breakout, with a stop of the whole position:**

```python
if engine.is_long:
    engine.buy(when=engine.above(add_level), with_position=True, signal="ADD")
    engine.close(sl=engine.avg_cost * 0.98, signal="SL")
```

**A grid that re-arms, with one TP per lot** (rearm re-enters inside a bar: declare the daily cap, §6.12):

```python
engine.max_intraday_filled_orders(int(params["max_daily_orders"]))   # once, before the bar loop
# ... inside the loop:
engine.buy(when=engine.below(99.0), rearm=True, signal="G1")
for r in open_entries(engine):
    engine.close(lot=r["id"], tp=r["price"] + 1.0, signal="TPG")
```

**A TP and a SL from the entry's real fill:**

```python
if engine.is_flat and entry_signal[i - 1]:
    entry_id = engine.buy(signal="E")
    engine.close(after=entry_id, tp_pct=1.0, sl_pct=1.0, signal="X")
```

**Stop and reverse:** the long's stop and a sell trigger at the same level. On the tick that crosses, the stop exits first and then the sell enters. The trigger has no anchor: if the long exits any other way (a TP, a signal), cancel it, or it opens a short later.

```python
if engine.is_long:
    engine.set_exit(sl=99.0)
    engine.sell(when=engine.below(99.0), signal="REV")
elif engine.is_flat:
    engine.cancel("REV")
```

**An exit after N bars:** at market, on the open of the second bar after the entry's.

```python
if not engine.is_flat and engine.bars_in_trade >= 2:
    engine.close(signal="TIME_EXIT")
```

**A re-entry on the same bar, closed by its own book order:** a second entry on the same bar needs its own signal (the key does not include the trade, §2.4), and its exit goes in the book, whose orders belong to their trade. A second market `close()` with the same signal on that bar would do nothing.

```python
n_buys = sum(1 for r in engine.entries if r["type"] == "buy" and r["status"] == "executed")
if engine.is_flat and engine.entries and n_buys < 3:
    engine.buy(signal="E" + str(n_buys + 1))                 # E2, E3: one constant name per entry
elif not engine.is_flat:
    engine.close(tp=engine.avg_cost * 1.001, signal="X")     # the book order of the current trade
```

`n_buys` counts the strategy's whole life (at most 3 entries ever). For a cap per bar, count only the entries whose `time` is this bar's.

**Re-entering after a stop.** Three ways, from the simplest to the one where live and the backtest differ most:
- **on the next bar** (the default): request the entry trigger on every run; without `rearm`, once it fired it is not armed again on that bar, and it applies again on the next one;
- **one more bounded entry on the same bar:** another `signal` (`"E2"`), requested once `E` already fired on this bar and the position is flat again (read it from `engine.entries`), with its exit in the book (the recipe above). Requested together, both fire on the same tick and `E2` adds to `E`. Each name fires once per bar;
- **as many times as needed:** `rearm=True` with `engine.max_intraday_filled_orders` (§6.12). Only if the logic needs it, with levels that stay fixed while in a position (§6.3).

### 6.12 The daily order cap: max_intraday_filled_orders

MSF 1.1 · The daily cap — a safety brake on executed orders per UTC day, like TradingView's strategy.risk.max_intraday_filled_orders.

```text
engine.max_intraday_filled_orders(count)
```

The maximum number of executed orders per UTC day. Optional: without the call there is no cap.
- **What counts:** the executed operations of the record, entries and closes, each partial one, by the UTC day of their bar. With bars longer than one day, per bar. A trade is at least two orders.
- **On reaching `count`, on that same tick:** the book is cancelled, the position is closed at market (`MAX ORDERS LONG` / `MAX ORDERS SHORT`) and nothing enters until the next UTC day (with bars longer than one day, the next bar). Reached with an exit, there is nothing to close: only the next entries are blocked. What the strategy requests meanwhile is recorded `not_executed` with reason `max_intraday_filled_orders`. After the forced close the strategy has nothing to handle.
- **The next day** the strategy keeps running and trades again with what it requests: the cancelled orders, `rearm` ones included, come back only when requested again (§6.8).
- **Call it once, before the bar loop,** with a constant positive integer: a literal or a parameter (`int(params["max_daily_orders"])`). Another value in the same strategy raises `EngineError`.
- **It is a safety brake, not a trade count:** on reaching it, it closes at market. For "at most 3 entries per day", count the day's executed entries in `engine.entries` (by the UTC date of `time`), stop requesting, and cancel any entry trigger still armed.
- **Size it from the backtest:** count the executed orders (entries + exits + partials) of its busiest UTC day and set the cap well above it — live sees more ticks than the backtest. Then it only stops a runaway: a whipsaw re-entering with `rearm`, or a bug. Never copy an example's number. The cap is cutting normal trading if it applied on any backtest day: a `MAX ORDERS` close, or an entry `not_executed` with reason `max_intraday_filled_orders` (reached with an exit, there is no forced close). Then raise it. With this MCP, `get_backtest_orders` shows both: filter `signal_contains="MAX ORDERS"`, and read `not_executed_by_reason`.
- **In the Optimizer, keep `max_daily_orders` fixed:** it is a brake, not an edge parameter; optimized, it would cut the in-sample losing days. Leave it out of `parameter_ranges` (the app's Optimizer form already starts it inactive).
- **Live:** when it applies, the event `STRATEGY_ORDER_LIMIT_REACHED` is sent with an email. **Backtest:** the same rule.

```python
strategy_parameters = {"max_daily_orders": 40}

def trading_strategy(data, data_aux, params, capital_cfg, engine):
    engine.max_intraday_filled_orders(int(params["max_daily_orders"]))
    # ... the bar loop
    return {}
```

---

## 7. Indicators: two engines

MSF 1.1 · Indicators — pandas-ta for convergent indicators, talipp + persist for path-dependent ones.

### 7.1 pandas-ta (convergent)

For indicators whose value at bar `t` depends only on a fixed window of past bars (RSI, ATR, ADX, MACD, Bollinger, moving averages, Stoch, ROC, CCI, MFI…). Compute them before the loop into **local numpy arrays**:

```python
rsi_arr = ta.rsi(data["close"], length=int(params["rsi_length"])).to_numpy()
adx_df = ta.adx(data["high"], data["low"], data["close"], length=adx_len)
adx_arr = adx_df[next(c for c in adx_df.columns if c.startswith("ADX_"))].to_numpy()
```

- **Never write into `data`** (`data["RSI"] = ...`). The Optimizer shares one memory-backed DataFrame across trials; writing reallocates it and exhausts memory. Reading with `.values` / `.to_numpy()` is fine.
- Select multi-column outputs by prefix or position, never by the full column name (it contains the parameters).
- Indicators start with NaN: decisions must handle it.

### 7.2 talipp + persist (path-dependent)

For indicators whose value depends on the whole history since the series began (SuperTrend, ParabolicSAR, OBV, AccuDist, session VWAP, ZigZag, KAMA, McGinley…). Computed with pandas-ta they pass the backtest (one pass over the full history) and break in live, where the window slides. Create them through `persist`, never at module level (the Optimizer reuses the module across trials):

```python
st = engine.persist("st_obj", factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
```

The binding indicator → library catalog is in `mindstrat://msf/parity`; `lookup_indicator(name)` returns each one's library and documented signature.

### 7.3 Feed path-dependent indicators with closed bars only

MSF 1.1 · Feeding talipp — closed bars only, once each, with a reset after a long pause.

**Path-dependent indicators never receive the forming bar.** Feed up to `n_closed = n - 1`, never `n`. The forming bar changes from one run to the next; feeding its partial values drifts the indicator's internal state, and flips land on different bars than in the backtest.

```python
n_closed = n - 1
last_t = st_state["last_t"]
if last_t > 0 and int(np.searchsorted(tms[:n_closed], last_t, side="right")) == 0:
    # the live window slid past the last bar fed (a long pause): start over
    engine.custom.pop("st_obj", None)
    engine.custom.pop("st_state", None)
    st = engine.persist("st_obj", factory=lambda: SuperTrend(atr_period=atr_len, mult=atr_mult))
    st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
    last_t = -1
if last_t < 0:
    for k in range(n_closed):
        st.add(OHLCV(open=float(o[k]), high=float(h[k]), low=float(l[k]), close=float(c[k])))
else:
    for k in range(int(np.searchsorted(tms[:n_closed], last_t, side="right")), n_closed):
        st.add(OHLCV(open=float(o[k]), high=float(h[k]), low=float(l[k]), close=float(c[k])))
if n_closed > 0:
    st_state["last_t"] = int(tms[n_closed - 1])
```

- `add()` once per closed bar; never `update()` with the forming bar, never `add()` twice for the same bar.
- The reset block is mandatory: without it, after a pause the indicator continues from stale state.
- Volume-based talipp indicators need `volume=` in `OHLCV(...)`.

### 7.4 Align the output with data

`output_values` has one entry per closed bar fed, and in live it keeps growing across runs. Align it to `n` rows: pad or slice to `n_closed`, then append `None` for the forming bar.

```python
raw = list(st.output_values)
raw = [None] * (n_closed - len(raw)) + raw if len(raw) < n_closed else raw[-n_closed:]
raw.append(None)                                  # forming bar: undefined
trend = np.array([(1.0 if v.trend == Trend.UP else -1.0) if v is not None else np.nan
                  for v in raw], dtype=np.float64)
```

Signals are then read at `[i-1]` like any other indicator.

### 7.5 Path-dependent indicators that talipp does not have

Heikin-Ashi, Renko, custom hysteresis stops, NVI, PVI, PVT: implement them with `persist`, computed bar by bar over **closed bars only** and keyed by `open_time`, with the forming bar as an undefined slot (NaN). Trim the cache to the bars in the window so it does not grow without end. `mindstrat://msf/examples` Example 6 is the recipe.

A cumulative sum (NVI, PVI, PVT, OBV, AccuDist) never forgets where it started: live starts it at the window, the backtest at the history. Use it only relative to itself (vs its own moving average, or its change over N bars), never against a fixed level.

### 7.6 The hard rule

**Never read the current bar's `h[i]`, `l[i]` or `c[i]` for a decision, a level or an exit.** In backtest `[i]` is the finished bar — the future; in live it changes on every tick, and the decision would depend on which tick the strategy ran on. They are legal only as arguments of `engine.on_bar(...)` and `OHLCV(...)`. What must happen when the price touches a level inside the bar goes in the order book (§6).

```python wrong
if c[i] > upper[i - 1]:                                 # the forming close: look-ahead in backtest
    engine.buy(signal="BREAKOUT")
```

```python
if engine.is_flat:
    engine.buy(when=engine.above(float(upper[i - 1])), signal="BREAKOUT")   # fires on the tick that breaks
```

A hand-rolled trailing stop that ratchets a peak on `h[i]` and exits on `c[i]` depends on the ticks it saw. Use the engine's trailing (`close(trailing=…)` or `set_exit(trailing=…)`).

---

## 8. Auxiliary datasets

MSF 1.1 · Auxiliary datasets — closed bars only, on time and also mid-bar; aligned by close time; bar= for one decision per auxiliary bar.

### 8.1 What the strategy sees and validation

- **`data_aux[key]` holds the auxiliary bars closed by the moment of the run**, never a forming one. On the forming primary bar, its last row is the last auxiliary bar that closed.
- If an auxiliary dataset is essential, check it explicitly and raise with a clear message; never silently change the logic:

```python
if "dataset_2" not in data_aux or data_aux["dataset_2"].empty:
    raise ValueError("This strategy requires dataset_2 (higher-timeframe filter). Select it in the UI.")
```

- Compute auxiliary indicators before the loop on the auxiliary DataFrame; never merge, join or reindex an auxiliary with `data`, never modify it, never interpolate.
- talipp on an auxiliary dataset uses the same `persist` pattern with the auxiliary's times, but feeds **every** row: an auxiliary dataset has no forming bar. Read its output with the close-time index `j`.

### 8.2 Alignment by close time (decisions on the closed bar)

MSF 1.1 · Auxiliary alignment — for a decision on [i-1], index the auxiliary bar that has CLOSED by the current primary bar.

An auxiliary bar is known only once it has **closed**. In a backtest that sees the whole auxiliary dataset, the bar that started before the current primary bar may still be open at that moment, and its `close` is the future. For a decision on the closed primary bar, align by the auxiliary bar's close time (the EMA's length goes in the auxiliary's `wilder_lengths`, §1.6):

```python
aux = data_aux["dataset_2"]
aux_t = aux["open_time"].to_numpy()
aux_step = int(np.median(np.diff(aux_t))) if len(aux_t) > 1 else 0
aux_close_t = aux_t + aux_step                         # when each auxiliary bar closes
aux_close = aux["close"].to_numpy()
aux_ema = ta.ema(aux["close"], length=macro_len).to_numpy()

for i in range(1, n):
    ...
    j = int(np.searchsorted(aux_close_t, tms[i], side="right")) - 1   # last auxiliary bar closed by now
    macro_bullish = j >= 0 and aux_close[j] > aux_ema[j]
```

```python wrong
j = int(np.searchsorted(aux_t, tms[i], side="right")) - 1   # the bar that STARTED: still open in backtest
```

- Always handle `j < 0` (no closed auxiliary bar yet).
- `median(diff)` assumes a regular interval. With monthly (1M) bars or a gap in the auxiliary, pass the interval as a parameter instead.
- A strategy aligned by close time gives the same result with the auxiliary cut at each run or complete.
- Charts: project auxiliary series onto the primary timeline with the same index `j` (see `mindstrat://msf/visualization`).

### 8.3 On time, and in the middle of the primary bar

- **An auxiliary bar is seen when it closes.** The first run of a primary bar sees every auxiliary bar that closed by its open.
- **An auxiliary faster than the primary makes the strategy run when each of its bars closes**, also in the middle of the primary bar: with the primary bar forming up to that moment and the primary's last price, which is the price of a market order requested there. A strategy on ADA 1h can enter at the moment a BTC 15m bar closes.
- **To decide with the auxiliary bar that just closed,** read the last row of `data_aux[key]` **only on the forming row** (`i == len(data) - 1`). On earlier rows the auxiliary's last row is not that moment's.
- The auxiliary bar that closes exactly on the primary bar's boundary is seen by the first run of the next primary bar.
- There is no run for the auxiliary before the primary bar's first trade: auxiliary bars that close before it are seen by the bar's first run.
- **A backtest has to cut `data_aux` at the moment of each run** to see what live sees.

### 8.4 One decision per auxiliary bar: bar=

MSF 1.1 · bar= — the key of a market order becomes the auxiliary bar that decided it; one entry per auxiliary bar.

```python
engine.buy(signal="IMPULSE", bar=("btc", aux_bar_open_time))
engine.close(signal="BTC_EXIT", bar=("btc", aux_bar_open_time))
```

Without `bar=`, the key of a market request carries the **primary** bar (§2.4): two BTC impulse bars inside the same ADA bar would be one request. With `bar=(key, open_time)` the key carries **that auxiliary bar**: two auxiliary bars are two requests, also with the same signal, and the same bar requested again does not repeat.

**When to use it:** to decide at the moment an auxiliary bar closes (§8.3). A decision taken on the closed primary bar `[i-1]`, even one that reads auxiliary bars, goes **without** `bar=`: with `bar=`, an auxiliary bar the strategy saw on an earlier primary bar does not create an entry. The exception is the auxiliary bar that closes exactly on the primary bar's boundary: requested from the re-evaluation of `i-1` on the first run of `i`, it creates the entry, and the record carries bar `i-1`.

**The rules:**
- **`bar`** is a tuple `(key, open_time)`: the key of one of the strategy's auxiliaries and the open time of one of its bars the strategy received in `data_aux[key]`. The open time is an integer (an integral float or a numpy integer also work). `EngineError` on any row: an open time that is not integral (a price, a string, a bool) and `bar=` together with `when=`, `tp=`, `sl=`, `trailing=` or their `_pct`. **Only on the rows that can trade** (the forming row and the re-evaluation of the last one): a bar that has not closed yet, one earlier than the first the strategy received, or something that is not an open time of the auxiliary. A bar that was in `data_aux` and left the window is not an error.
- **An entry is created only on the primary bar where the strategy saw that auxiliary bar for the first time.** Within that primary bar a deferred decision also creates it (the bar arrived with the position open, an exit closed it, and the strategy then requests it). Once created, requesting it again is the replay: it does nothing and returns the same id, also on later primary bars.
- **Requested for the first time on a later primary bar, it is not created:** it is recorded `not_executed` (`aux_bar_past`), with no order, and returns that record's id. So "the last spike" does not buy again.
- **With an auxiliary bar that arrived late, it is not created** (`aux_bar_late`): a warmup bar of the auxiliary, or one the strategy saw only when the auxiliary's next bar had already closed. In live, also one that came in through REST rather than the stream.
- **A close with `bar=`** is one per auxiliary bar on each primary bar, and it always goes out.
- **An entry that is not created does not go to safe mode** and does not fail the run: it is recorded as not executed.
- **Every entry that is not created stays in the record for the life of the strategy.** So request only the auxiliary bar that just closed, never every bar of the table:

```python
if i == n - 1:                                     # only on the forming row
    bt = btc["open_time"].values
    btc_interval = int(bt[-1] - bt[-2])
    fresh = bt[-1] + btc_interval >= t[i]          # it closed within this primary bar
    if fresh and condition_on_last_btc_bar:
        engine.buy(signal="IMPULSE", bar=("btc", int(bt[-1])))
```

- **Limits of the `fresh` test** above: it measures the interval from the last two bars, so with monthly bars or a gap in the auxiliary use a parameter with the interval; and on a primary bar with no trades the auxiliary bar is seen only on the next one, where `fresh` is false.
- **A level condition with `bar=` must look at the position.** "Buy every time a BTC bar closes above its EMA" would buy on every such auxiliary bar while the condition holds, pyramiding: guard it with `engine.is_flat` (`mindstrat://msf/examples` Example 4).

### 8.5 An auxiliary during a feed outage

After a feed outage within the primary bar, the strategy suddenly sees the auxiliary bars that closed during the outage, at the price after it. With `bar=` those entries are not created (they came in through REST). Without `bar=`, a strategy that decides with them decides late: a declared live-only limitation.

### 8.6 The auxiliary's market

An auxiliary is always from the strategy's market: a futures strategy's auxiliary is a futures bar. Its configuration has only the symbol and the interval.

### 8.7 What the app checks

- The Creator's and the Optimizer's auxiliary selectors only offer datasets of the primary's exchange and market, and a run that mixes them is refused (`aux.market_mismatch`).
- Auxiliary keys the strategy did not declare are refused.
- More than 3 declared auxiliaries are rejected by the validator (F8), before any dataset is picked.

---

## 9. Costs, sizing and equity

MSF 1.1 · Costs — commission, slippage and equity.

- **Commission** (`capital_cfg`): `"percent"` → `price * size * commission / 100` per fill; `"fixed"` → `commission` per fill. In live real trading the exchange charges it; in demo and backtest, the one from `capital_cfg`. The engine applies it; the strategy never computes fees or PnL.
- **Slippage:** always against the order: a buy pays more, a sell receives less. In demo it is the fixed `slippage_bps`: `price × (1 ± bps / 10000)`. The other slippage modes of `capital_cfg` are ignored by live, so the backtest uses that one to give the same record.
- **Live real trading:** prices, quantities and fees are the exchange's.
- **The capital comes from the record.** Each row adds to it: an entry (a pyramid too) subtracts its `fee`; a close (a partial too) adds its PnL against the average cost, minus its `fee`; dust written off subtracts its cost; a deposit adds and a withdrawal subtracts. The capital is `initial_capital` plus that sum, and a trade's PnL is the sum of its orders, without the dust. On live real futures, the fee and the price the exchange confirms later are written into the row and correct the capital.
- **`engine.equity`:** the run's capital. The engine fixes it at the start of each run, with the rows of earlier runs: an order of the same run does not change it, and a re-entry on the tick of an exit is sized with the equity from before that exit. A deposit or withdrawal by the strategy does change it at once. Streaks still go by trade: they change when the whole trade closes (on live real, with the confirmed PnL).
- **`engine.available`:** the available capital: `engine.equity` minus what is invested at cost in the open position (`|qty| × avg_cost`, the notional, as 1x), without the unrealized PnL. The position is the live one: a buy in the run lowers it for the next decision, and selling a lot raises it by the lot's cost (its PnL enters the next run, with the equity). The engine does not block a buy without available capital: the strategy reads it and decides. It can be negative (buying all of it leaves that buy's fee against it): use `max(0, engine.available)`.
- **`engine.deposit(amount, signal="DEPOSIT")` / `engine.withdraw(amount, signal="WITHDRAW")`:** the strategy adds or takes out capital, in quote currency. The capital is virtual: no exchange transfer, no order.
  - `amount` a finite number greater than 0 (not a `bool`); `signal` a non-empty string. Otherwise `EngineError`, also on a warmup or history row.
  - A deposit always executes. A withdrawal executes if it does not exceed `max(0, engine.available)`; otherwise it is `not_executed` with `insufficient_available` and the strategy goes on.
  - It applies at once: `equity` and `available` see it in the rest of the run (a deposit and a buy on the same bar are sized with the deposit).
  - Like a market order: ignored on warmup and on the replay of an earlier bar, and the key drops the repeated request of the same bar and `signal` (the first amount wins). Unlike an order, safe mode and a feed outage do not block it.
  - It returns the id of its row; None on a warmup or history row, like `buy()`.
- **`engine.capital_moves`:** deposits and withdrawals, the strategy's and the user's (§10.8), in order and with the same id sequence as `entries`. Each one: `id`, `time`, `type` (`"deposit"` / `"withdraw"`), `amount`, `origin` (`"strategy"` / `"user"`), `signal` (`None` on a user's), `status` and `reason`.
- **A periodic deposit or withdrawal is guarded against the record,** never with a counter: walk `capital_moves` from the end and stop at an earlier date.

  ```python
  today = day_of(tms[i])
  done = False
  for m in reversed(engine.capital_moves):
      if day_of(m["time"]) < today:
          break
      if m["origin"] == "strategy" and m["signal"] == "INJECTION":
          done = True
          break
  if today.day in (7, 22) and not done:
      engine.deposit(50, signal="INJECTION")
  ```
- **Backtest metrics** never count a deposit or withdrawal as profit or loss: the return is time-weighted, and the drawdown is measured on the unit index.
- **Streaks:** read `engine.custom.get("consecutive_losses", 0)` / `.get("consecutive_wins", 0)` (live: real results since deploy; backtest: the keys appear with the first closed trade, §4.2). A trade with PnL 0 does not change them.

A risk gate blocks new entries only — never skip the rest of the loop body, which also holds the management of the open position and the book requests:

```python
for i in range(1, n):
    ...
    risk_off = engine.custom.get("consecutive_losses", 0) >= max_losses
    if engine.is_flat and not risk_off and entry_signal[i - 1]:
        engine.buy(signal="BUY")
```

```python wrong
if engine.custom.get("consecutive_losses", 0) >= max_losses:
    continue      # also skips the signal exits and the book requests written after it
```

To trade smaller after losses, size the entry itself — `engine.buy(size=base_size * fraction, signal="BUY")` — never buy full and close part.

---

## 10. What only happens in live

MSF 1.1 · Live only — safe mode, rejections, failed closes, dust, feed outages, several strategies per account.

Live has an exchange and a data feed in between. What follows has no equivalent in a backtest, and the strategy does not control it: it sees it in the record.

### 10.1 Safe mode

**It is triggered by:** an exception from the strategy, or an `EngineError`; an entry against the position (`opposite_position`); an entry with an unknown result, or rejected for something other than balance or a transient rejection (the exchange's request limit, a temporarily banned IP) (§10.2); a data feed that does not recover.

**What happens:**
- everything requested in the run that raised is discarded, including what was requested before the error;
- **armed exits keep firing**, and the strategy keeps running and **only closes**: a signal exit goes out, entries are recorded `not_executed` (`safe_mode`). If the strategy raises on every run, only its armed exits close it;
- the user is alerted (`STRATEGY_SAFE_MODE`);
- **it ends with the user's stop, or when flat:** once flat the strategy can no longer do anything, and the engine stops it and alerts. With a position, it stops it when the position closes.

**These stop the strategy without going through safe mode**, with an alert that says what to close by hand: a close that could not be completed (§10.3); an entry with an unknown result the engine cannot resolve in 9 minutes, or that turned out executed after its trade had already closed; a position with no armed exit in a strategy that can no longer run; a change in the rule the exchange uses to build bars.

In the backtest, an exception or an entry against the position fails the run: it is a strategy error, and the backtest is where the user must see it.

### 10.2 Entries the exchange does not execute

| Case | Record | The strategy |
|---|---|---|
| Insufficient balance or margin | `insufficient_balance` | continues |
| A transient rejection: the exchange's request limit or a banned IP | `order_rejected`, with an alert | continues; may request it again within the bar after a wait |
| A server error or a timeout when sending it | the engine checks whether it executed | if still unknown: `order_unknown` and safe mode |
| Any other rejection, the minimum notional included | `order_rejected` | safe mode |
| A quantity below the symbol's minimum | `qty_below_min`, not sent, with an alert | continues |

The engine never retries an entry.

### 10.3 A close that fails

Two retries, at 3 s and 6 s. An unknown result is only queried, never resent. If it is not resolved, the close is recorded `close_failed`, the strategy stops and the user is alerted to close it by hand on the exchange.

### 10.4 Dust

What stays open below the exchange minimum, which no order can close, is written off on the same tick: a `DUST` close, not executed (`below_exchange_minimum`), and an alert.

### 10.5 A feed outage

On reconnecting, the engine fetches the outage's trades and evaluates the armed exits against them, in order: whatever crossed exits on reconnection, at market, with the bar of the crossing. Entries do not fire with outage data. On the bars that closed during the outage no positions are opened, because the decision arrives late: a market entry is recorded `feed_disconnected` if there was a position when the outage started; without a position, those bars behave like warmup (`is_warming_up` is True) and the request is ignored with no record. An entry trigger requested on those bars is not armed.

### 10.6 The bar that closes

The engine closes the bar with the trades it saw, on the next bar's first tick, without waiting for the exchange's kline. When the kline arrives it confirms the bar: if it differs in anything but the trade count, the row is replaced and the strategy runs again, without undoing what it already decided. A bar the engine could not close cleanly (a reconnection, a gap in the trades) comes in through its kline, and a decision that depended on it goes out when it arrives, at that tick's price.

### 10.7 Several strategies on the same account and symbol

They are allowed, with a warning when created. The exchange holds one position per account and symbol, and each strategy holds its own in its record: a virtual position. Closes are the opposite trade, a plain order. **A manual close on the exchange or a liquidation is not reconciled:** the strategy still believes it holds its position, and its next close may open an opposite one.

### 10.8 Hot order_size and capital, activity and demo

- **`order_size`** can be changed from the app while the strategy runs: the engine reads it every 30 s and it applies from the next entry, with or without a position, a pyramid of the open trade included.
- **The capital**: the user deposits or withdraws capital from the app. They are sums: a deposit adds its amount to the equity and the available capital, a withdrawal subtracts it (it cannot exceed the available capital). It sizes with `percent_of_equity`. The engine reads them every 30 s and applies them as soon as it reads them, between two ticks: an entry in that window is sized with the previous capital. Each one is a row of `engine.capital_moves` with `origin: "user"`, and the strategy runs on the next tick. A withdrawal lowers equity without being a loss: a strategy that keeps an equity peak in `persist`, or compares equity with `initial_capital` (for example "stop if equity falls below 80% of the initial"), discounts the sum of the executed moves in `capital_moves`. The capital is virtual: it moves no money on the exchange.
- **High activity:** more than 30 orders in 60 s raises an alert, once per episode. It blocks nothing.
- **Demo** is paper trading on the exchange's live data: orders are not sent, the fill is the tick's price adjusted by `slippage_bps`, and the commission is the one from `capital_cfg`. It is the live mode closest to a backtest.

### 10.9 Backtest and live: what still differs

| Topic | Backtest | Live | What the strategy does |
|---|---|---|---|
| `open_time` | seconds | milliseconds | pass it as-is; intervals from the data |
| Current bar | finished (the future) | forming | decide on `[i-1]`; levels in the book |
| `price=` on a market order | fills at that price | ignored | never pass it |
| An exception or an entry against the position | the run fails | safe mode | no forbidden actions |
| Rejections, failed closes, feed outages | none | `not_executed` with a reason | read `entries` |
| `get_trades()` | every completed trade | only this run's | read `entries` |
| `equity` | from the record: the run's (§9) | the same; on live real futures corrected with what the exchange confirms; also the user's deposits and withdrawals (§10.8) | discount the moves in `capital_moves` when comparing with `initial_capital` |
| Deposits and withdrawals | the strategy's (`deposit` / `withdraw`) | also the user's, `origin: "user"` | read `capital_moves` |
| `available` | equity minus what is invested at cost (§9) | the same, with the live position | `max(0, engine.available)` |
| Streak keys in `custom` | appear with the first closed trade | present from the first tick | `.get(key, 0)` |
| Warmup | none | warmup bars never trade | nothing; `is_warming_up` if accumulating |
| Several strategies on one account | one | virtual positions, not reconciled | — |
| Re-entering inside a bar with `rearm` | sees the few prices of the bar or its sub-bars | sees every tick: in a whipsaw it can re-enter many more times | use it only if the logic needs it, with `max_intraday_filled_orders` (§6.12) |
| Visualization | drawn | ignored | — |
| Ticks | sub-bars of the bar or of a finer timeframe (§2.9) | real trades | turn intrabar on for results you keep (§2.10) |
| A level crossed continuously | fills at the level (plus slippage) | fills at the tick that crossed it | nothing |
| A run on an auxiliary close, mid-bar | at the end of the sub-bar holding the close (without intrabar: the bar's close) | at the close's tick | intrabar on, with a timeframe that divides the auxiliary's |
| A market order's result in `engine.entries` | visible in the same run | visible from the next run | in the asking run, use the returned id and `avg_cost` |
| `orden`, `orden_tipo`, `gap` on a record that is not a book order | present, as None | absent (`KeyError`) | `r.get(...)` |
| The exchange's minimum quantity, dust | not applied (only the step) | `qty_below_min`, `DUST` | keep `order_size` above the minimum |
| Moments the strategy runs | bar start, book fills, after results (deposits and withdrawals included), auxiliary closes | the same, plus klines, backfills, `order_size` and safe-mode changes, the user's deposits and withdrawals, confirmed fees and prices | never depend on how many times it runs |

---

## 11. Migrating code written for earlier formats

MSF 1.1 · Migrating — what code written before MSF 1.1 does, and what replaces it. Never write these; rewrite them to 1.1.

When the user brings a strategy without `msf_version = "1.1"`, rewrite it to 1.1 before anything else: declare the version and replace every pattern below.

| If you see | Why it fails | In 1.1 |
|---|---|---|
| No `msf_version`, or `msf_version = "1.0"` | it is not written for this format | `msf_version = "1.1"` and the rest of this table |
| `engine._fills` to count entries or closes | internal; it can show operations that were not executed | `trade_records(engine)` for stages, `open_entries(engine)` for open lots (§3.4) |
| `fill = engine._fills[-1]` right after `buy()` | the `buy` may be a replayed no-op, or not executed | the entry price is `engine.avg_cost` right after `buy()`; the id `buy()` returns in the same run; the real fill in the record on the next run |
| `engine._bar`, `engine._is_live` | internal | the bar values passed to `on_bar`; nothing else is needed |
| `engine.consecutive_wins` / `consecutive_losses` fields | framework-internal | `engine.custom.get("consecutive_losses", 0)` |
| lots, budgets or "bars since last trade" kept in `persist` or `engine.custom` | they drift from reality on every non-executed order | derive them from `entries` (§4.1) |
| `set_exit` before the entry, or while flat | ignored: levels are armed after the entry | `buy()` first, then `set_exit(...)` or `close(tp=…, sl=…)` |
| A partial at market when `h[i-1]` reached a level | it exits on the next bar, at its open | `close(size_pct=…, tp=…, signal=…)` in the book (§6.2) |
| A per-lot TP decided on the closed bar | the same | `close(lot=id, tp=…, signal=…)` |
| A "touch" approximated with `h[i-1] >= level` and a market entry on the next bar | it enters a bar late, at another price | `buy(when=engine.above(level), signal=…)` (§6.3). A breakout confirmed by the close (`c[i-1] > level`, at market) is valid 1.1: keep it |
| A hand-rolled trailing on `h[i]` / `c[i]` | it depends on the ticks seen | `close(trailing=…)` or `set_exit(trailing=…)` |
| A break-even by re-calling `set_exit` after a manual partial | the partial and the stop belong in the book | `close(sl=…, signal="SL")` + `close(size_pct=…, tp=…, signal="TP1")` + `modify("SL", when_filled="TP1", sl_at="entry")`. Move the SL out of `set_exit`: `modify` does nothing on `set_exit` levels (§6.4) |
| A guard "do not re-enter on the bar of an automatic exit" | optional now: the strategy runs on the exit's tick | keep it if the user does not want a re-entry on the exit bar; without it the strategy can re-enter at the exit's tick. Only a second entry on the same bar needs its own signal (§2.4); an entry trigger without `rearm` cannot fire twice on the same bar (§6.3) |
| `buy(price=…)` / `close(price=…)` | live ignores it | no `price`; for a level, an entry trigger |
| `engine.get_trades()` for decisions | empty in live except for this run | `entries` |
| `close(size=total)` with a total the strategy summed | not what is open when an entry was not executed | `close()`, `close(lot=id)`, `close(size_pct=…)`, or a size from `entries` |
| auxiliary aligned by open time | look-ahead in backtest | align by close time (§8.2) |
| talipp fed with `update()` on the forming bar, or `output_values[-n:]` | drifts in live; misaligned arrays | closed bars only + padding (§7.3, §7.4) |
| `datetime.now()`, `time.time()`, `random` | the clock and randomness are forbidden | the bar's `open_time`; bar counts |
| A path-dependent indicator through pandas-ta (`ta.supertrend`, `ta.psar`, `ta.obv`, `ta.vwap`) or a hand-rolled NumPy loop over the window | passes the backtest, drifts in live as the window slides | talipp + `persist`, closed bars only (§7.2, §7.3); DIY recipe for what talipp lacks (§7.5) |
| A talipp object created at module level | the Optimizer reuses the module across trials | `engine.persist(key, factory=…)` (§7.2) |
| `data["col"] = …` | the Optimizer shares one DataFrame across trials | a local numpy array (§7.1) |
| A risk gate with `continue` | it also skips the exits and the book requests after it | block only the entries (§9) |
| A `signal` built from a changing value (`f"BUY {rsi:.1f}"`) | a new key every time the value changes: extra orders | a constant string (§2.4) |
| Assigning `engine.qty`, `engine.avg_cost`, `engine.side`, `engine.equity`, `engine.available` | read-only facts of the engine | read them; never assign |
| `engine.get_trades()[k]["fills"]` | backtest-only, empty in live | `entries` |

---

## 12. Detection and the validator

The runtime recognises an MSF strategy by its **fifth parameter** being named `engine`:

```python
params_list = list(inspect.signature(fn).parameters)
is_msf = len(params_list) >= 5 and params_list[4] == "engine"
```

The app's code validator (run on every backtest, every optimization and before every live deploy) rejects:
- **F4** — talipp instantiated at module level (imports, subclasses and factory functions are fine; build the objects inside `trading_strategy` through `engine.persist`). A module-level instance would carry state across optimizer trials.
- **F5** — mutating the input `data` DataFrame.
- **F6** — reading the clock.
- **F7** — randomness, also seeded.
- **F8** — more than 3 entries in `auxiliary_datasets`.

On top of the validator, the backtest refuses a strategy that declares `msf_version = "1.1"` without a row loop it can re-run (§2.9). Nothing else is checked mechanically: the Live-Readiness Audit in `mindstrat://msf/parity` covers the rest.
