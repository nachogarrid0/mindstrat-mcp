# Runtime Constraints & Prohibitions — MSF 1.1
> These are HARD RULES. Some are enforced (the validator rejects the code, or the engine raises `EngineError` and the backtest fails). The rest are not enforced and fail **only in live** — which is worse. Each rule says which.

## 1. Strictly Prohibited Code Patterns

### Pure Python, complete
- The code you load into the app (`editor_load_code`, a deploy) is **pure Python**: no Markdown fences (` ```python `), no wrapping triple quotes.
- **FORBIDDEN**: placeholders — `...`, `pass`, `# implementation here`, `# imports here`. Leaving `strategy_parameters` empty or incomplete.
- **REQUIRED**: every function and variable fully defined.

### No interactive functions
The strategy runs headless.
- **FORBIDDEN**: `input()`, `print()`, `plt.show()`, `fig.show()`. Charts come from the returned visualization dict.

### No clock, no randomness (validator: F6, F7)
- **FORBIDDEN**: `time.time`, `time.monotonic`, `time.perf_counter`, `time.process_time` and their `_ns` versions; `time.localtime()`, `time.gmtime()`, `time.ctime()` without an argument; any `now()`, `utcnow()`, `today()` (`datetime.now()`, `date.today()`, `pd.Timestamp.now()`); `pd.Timestamp("now")`, `np.datetime64("now")`.
- **FORBIDDEN**: the `random` and `secrets` modules and `numpy.random` / `np.random.*` — also with a seed.
- **Why**: they depend on when and how many times the strategy runs, not on the data. The backtest cannot reproduce them.
- **ALLOWED**: converting a bar's `open_time` to a date (UTC). Time logic counts bars or reads the closed bar's time.

### No mutable module globals
- **FORBIDDEN**: a module-level list, dict or counter that `trading_strategy` modifies. In live the module lives between runs, so the result would depend on how many times it ran. Cross-run state goes in `engine.persist`. (Not enforced.)

---

## 2. Structural Constraints

### Global scope
- `msf_version`, `strategy_parameters`, `strategy_options`, `auxiliary_datasets` and `warmup_spec` **MUST** be at **module level**, in that order, after the imports.
- **DO NOT** define them inside `trading_strategy` or any other function.
- Capital configuration arrives via the `capital_cfg` argument — injected by the runtime, never declared.

### msf_version
- **REQUIRED**: `msf_version = "1.1"` right after the imports.
- With `"1.1"` declared, the backtest **refuses** a strategy whose row loop it cannot re-run: the loop must be a `for` over the rows whose body calls `engine.on_bar(bar=..., time=...)` as its own statement (not inside an `if`).

### Imports
- **REQUIRED**: `import pandas_ta as ta` when any convergent indicator is used.
- **ALLOWED (always)**: `pandas`, `numpy`, `math`, `datetime`, `typing`.
- **ALLOWED (only when used)**: `talipp`, `talipp.indicators`, `talipp.indicators.<Name>` (e.g. `talipp.indicators.SuperTrend`), `talipp.ohlcv`.
- **PROHIBITED**: `sklearn`, `tensorflow`, `torch`, `ccxt`, `requests`, `random`, `secrets`, `if __name__`, `while True`.

### Parameter naming
- **DO NOT** use a generic `"source"` key if multiple indicators take a source.
- **USE**: `"rsi_source"`, `"ma_source"`, `"atr_source"`.
- **MATCH**: every key in `strategy_options` exists in `strategy_parameters`.
- **ONLY scalars** in `strategy_parameters` (`int`, `float`, `bool`, `str`): in live a list or dict becomes text.

### auxiliary_datasets
- **REQUIRED**: `auxiliary_datasets: Dict[str, str]` at module level. `{}` if none.
- **AT MOST 3** (validator: F8 — rejected before the user can pick a dataset).
- **FORBIDDEN**: hardcoding symbols or timeframes. The user picks the data in the UI.
- **REQUIRED**: keys in `warmup_spec["auxiliary"]` are a subset of `auxiliary_datasets`.
- An auxiliary is always of the strategy's own exchange and market; the app refuses a run that mixes them.

### warmup_spec
- **EXACTLY four top-level keys**: `simple_windows`, `wilder_lengths`, `epsilon`, `auxiliary`. Do not invent others.
- Lists hold **parameter names**. A lone literal number in `wilder_lengths` raises at live start-up; elsewhere unknown entries are silently ignored. Rules for each list: `mindstrat://msf/canon` §1.6.
- **`"epsilon": 1e-8`** in the primary and in each entry of `auxiliary` (an auxiliary does not inherit it). A look-back written as a number (`c[i-3]`) needs its own parameter in `simple_windows`. `warmup_bars` at most 1,489 (futures) / 989 (spot), or the strategy does not start in live; when 1e-8 does not fit, 1e-6, then 0.001 only as §1.6 allows.

---

## 3. Data & Execution

### NaN handling
- Indicators produce `NaN` at the start. talipp `output_values` hold `None` during warmup (handle them with the padding pattern and `np.nan`).
- **REQUIRED**: logic handles NaN safely — skip initial bars or guard with `np.isnan`. `warmup_spec` is live-only and the backtest never reads it, so nothing trims the leading bars for you.
- `volume` may be NaN in some sources; guard it before arithmetic.

### Array lengths
- If logic reads `arr[i-1]`, ensure `i >= 1` (the loop starts at `range(1, n)`); `arr[i-2]` needs `i >= 2`.
- pandas-ta returns a Series with the input's index: `.to_numpy()` keeps the length.
- **CRITICAL**: every series in the visualization dict has the length of `data`. Auxiliary-derived overlays must be projected onto the primary timeline (aligned by close, §7) before being returned.
- **CRITICAL**: talipp arrays MUST go through the padding pattern (§5).

### Function signature
- `trading_strategy` **MUST** take exactly five parameters in this order: `data, data_aux, params, capital_cfg, engine`. The fifth **MUST** be named `engine` — the runtime detects MSF by it.
- **WRONG**: `def trading_strategy(data, params, capital_cfg, engine)` (four parameters); `def trading_strategy(data, data_aux, params, capital_cfg, eng)` (fifth not named `engine`).

### Return type
- **MUST** return a single `Dict[str, Any]` — the visualization dict. Not a tuple, not a trade list, not a state dict.

### Time units
- `open_time` is in **seconds** in the backtest and **milliseconds** in live. Pass it to `on_bar` as is; derive intervals from the data (`t[1] - t[0]`); detect the unit from the value. Never hardcode `3600` or `3_600_000`.

---

## 4. Engine Constraints

### on_bar() is MANDATORY, first and unconditional
- `engine.on_bar(bar=(o, h, l, c), time=t)` **MUST** be the **first** statement of every loop iteration, **unconditionally**, as its own statement. Not behind an `if` (`if hasattr(engine, "on_bar"):`), not after any other engine call.
- Any action without a prior `on_bar()` raises `EngineError("on_bar() must be called before any action.")`. A loop where `on_bar` is not its own statement cannot be re-run by the backtest (§2).

### NO manual profit, position or size tracking
- **FORBIDDEN**: `profit = (fill - entry) * size`, `trades.append({...})`, building a trade list — the engine records everything.
- **FORBIDDEN**: `position = "long"` / `position = None` — use `engine.is_flat` / `is_long` / `is_short`.
- **FORBIDDEN**: `size = order_val / price` — the engine sizes from `capital_cfg`; pass `size=` only to deliberately override it.

### Facts from the engine, state in persist
- **Trading facts** (open lots, number of entries, time of the last entry, whether TP1 filled, capital spent) are **read from `engine.entries` and `engine.orders`** in every run. **FORBIDDEN**: copying them into `persist` — the copy drifts every time an order is not executed. (Not enforced.)
- **Strategy state** (talipp objects, a calendar, a cooldown the strategy decided) goes in `engine.persist(key, factory)`, each accumulation behind a `last_t` timestamp guard. Locals reset every run.
- **FORBIDDEN**: a `state` argument (it does not exist), `engine._fills`, `engine._bar`, `engine._is_live`, the `engine.consecutive_wins` / `consecutive_losses` attributes.
- **Record fields that may be absent**: `orden`, `orden_tipo` and `gap` exist only on book-order records in live — read them with `r.get("orden")`. The app's backtest writes them on every record (as None), so `r["orden"]` passes the backtest and raises `KeyError` in live (safe mode). (Not enforced.)

### Reserved keys in `engine.custom`
- `engine.custom["consecutive_losses"]` and `["consecutive_wins"]` are **framework-managed**. READ them with `.get(key, 0)` (in the backtest they appear only after the first closed trade); **NEVER WRITE** or reuse those names.
- In live they reflect real results since the deploy.
- A streak brake blocks **new entries only** — never a `continue` that also skips exits and book requests.

### Direction changes
- **FORBIDDEN**: `engine.buy()` while short / `engine.sell()` while long — `EngineError` in the backtest, `opposite_position` + safe mode in live. Close first, or use a stop-and-reverse in the book.
- **ALLOWED**: `buy()` while long / `sell()` while short — a pyramid.
- A trigger entry left armed on the opposite side is the same error when it fires: **cancel it when the position opens**.

### The two channels (THE parity rule)
- **Channel 1 — the order book:** the ONLY place with intra-bar precision. Every "when the price reaches a level" — TP, SL, trailing, a partial at a level, a TP per lot, a breakout or dip entry, a pyramid at a level — is a conditional `close(...)`, a trigger `buy`/`sell(when=…)` or `set_exit`. Live evaluates it against every tick; the backtest against the replayed sub-bars (intrabar off by default: a bar spanning both TP and SL is booked as the stop; see `msf_canon §2.10`).
- **Channel 2 — market orders the loop decides:** chart-bar granularity, decided on the **closed bar `[i-1]`**.

**The hard rule:** NEVER read the current bar's `h[i]`/`l[i]`/`c[i]` for a decision, a level, or an exit. In the backtest `[i]` is the bar's finished values — look-ahead; in live it is the forming bar, different in each run. The safe current-bar reads are `o[i]` and the engine (`avg_cost`, `qty`, `entries`, `orders`). Current-bar `h[i]/l[i]/c[i]` are legal ONLY inside a feed (`engine.on_bar(...)`, `OHLCV(...)`).

### Price-dependent logic goes in the book
- **FORBIDDEN**: hand-written `if c[i] > tp` / `if l[i] <= sl` exits, a peak-ratcheting manual trailing, a market partial when `h[i-1]` passed a level, a market entry the bar after a breakout. They act a bar late in both engines and at another price, and they bypass the intrabar replay. (Not enforced.)
- **USE**: `engine.close(tp=…/tp_pct=…, sl=…/sl_pct=…, trailing=…/trailing_pct=…, size_pct=…, lot=…, signal=…)`, `engine.buy/sell(when=engine.above(x) | engine.below(x), signal=…)`, `engine.modify(...)`, `engine.set_exit(...)`.
- **Anchor** levels to `engine.avg_cost`, to a `_pct` (computed by the engine from the entry price), or to a lot's `price` in `engine.entries`. **FORBIDDEN**: `entry = c[i]`.
- **AFTER the entry**: `set_exit` and conditional `close(...)` while flat are ignored. Ask for them once the position exists — in 1.1 the strategy runs on the entry's tick, so they are armed there.
- In 1.1 `set_exit` **never closes the position inside the call**; there is nothing to re-check after it.

### Book requests: what raises `EngineError`
| Call | Raises when |
|---|---|
| `close(...)` with a condition | `price=` given; `size` and `size_pct` together; a price and its `_pct` together; `lot` and `after` together; a non-positive / NaN / infinite value; `size_pct` outside (0, 100]; a non-integer `lot` or `after` (a bool too); `after=` without a condition; `bar=` with a condition; `signal` empty or `"CLOSE"` |
| `buy` / `sell(when=…)` | `price=` given; a `when` not built by `engine.above` / `engine.below`; a non-positive `size`; `with_position` or `rearm` without `when`; `when` and `bar=` together; `signal` empty, `"BUY"` or `"SELL"` |
| `modify(...)` | not exactly one of `tp`, `sl`, `sl_at`; an empty name or `when_filled`; `sl_at` other than `"entry"` / `"avg"` |
| market `close()` | while flat; `lot=` of an entry that is not open; a size larger than what is open |
| `bar=` | an open that is not an integer; with `when=` or a condition; on a tradable row, a candle not closed yet or not of that auxiliary |

These raise on **any** bar, warmup included, so they show in the backtest before live. Ignored without error: a conditional close asked while flat, with a lot not open, or with `after=None` / an `after` of an entry that did not execute.

### Orders that survive being asked again (not enforced)
- **Constant `signal` strings.** A `signal` built from a changing value is a new order every time it changes.
- **Book orders asked on every run** — same request = no-op, different request = replacement. **FORBIDDEN**: cancelling and re-asking the same order every run; clearing and reseeding a trailing every run.
- **`modify` after the order it moves**, in the same run.
- **Market-order management** (signal exit, partial, pyramid at market) guarded by "the last executed operation belongs to an earlier bar" (`msf_canon §5.7`).

### Engine API surface — allowlist
- Actions: `on_bar`, `buy`, `sell`, `close`, `set_exit`, `modify`, `cancel`, `above`, `below`, `persist`, and `get_trades()` (backtest-only, never for a decision). Reads: `entries`, `orders`, `is_flat`, `is_long`, `is_short`, `side`, `qty`, `avg_cost`, `last_fill_price`, `bars_in_trade`, `equity`, `is_warming_up`, `custom`.
- **DOES NOT EXIST**: `engine.closed_trades`, `closed_trades_count`, `n_trades`, `last_executed()`, `trade_records()`; `size_fraction=` / `fraction=` / `pct=` kwargs; `trade["pnl_pct"]`; `fill["side"]`. A hallucinated attribute read through `getattr(..., default)` fails **silently**. Full surface: `msf_canon §0`.

### Market-order price
- **Do not pass `price=`** to `buy`/`sell`/`close` at market: the backtest fills at it, live ignores it. Without it, the order books at the price of the tick it leaves on (the open of bar `i` for a decision on `[i-1]`).

---

## 5. Talipp Constraints

### Module-level instantiation is FORBIDDEN (validator: F4)
- **PROHIBITED**: `_GLOBAL_ST = SuperTrend(atr_period=14, mult=3.0)` at module scope, or a module-level loop/comprehension building talipp instances.
- **REQUIRED**: instantiate inside `trading_strategy()` via `engine.persist`:
  ```python
  st = engine.persist("st_obj", factory=lambda: SuperTrend(atr_period=14, mult=3.0))
  ```
- **Why**: the optimizer caches the strategy module across trials; a module-level instance would carry state from earlier trials.
- **ALLOWED at module level**: `from talipp.indicators import SuperTrend`, subclasses, factory functions that are not called there.

### State tracking dict
- **REQUIRED**: pair every persisted talipp object with a state dict tracking `last_t`:
  ```python
  st = engine.persist("st_obj", factory=lambda: SuperTrend(...))
  st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
  ```

### `add()` vs `update()` — CLOSED-BARS-ONLY
- `add(value)`: appends a permanent value; `output_values` grows by 1. **Closed bars only.**
- `update(value)`: replaces the last value. **PROHIBITED on the forming bar** — it makes path-dependent state depend on which ticks the strategy ran in (§11).
- **PROHIBITED anti-shape**: feeding closed bars with `add()` and then `update(forming_bar)` to "include" the forming bar. The forming bar gets a `None` slot in the output, never an `add()` or `update()`.
- **PROHIBITED**: `add()` for the same closed bar twice (duplicate state); `update()` before any `add()` (raises).
- **PROHIBITED**: feeding the primary's last row. Feeding loops go up to `n_closed = n - 1`, never `n`.

### `output_values` aligned with `n_closed`, NOT `n`
- With closed bars only, `len(output_values) == n_closed` in the backtest; in live it accumulates across runs past that. Slice the latest `n_closed` and append a `None` for the forming slot:
  ```python
  raw = list(st.output_values)
  if len(raw) < n_closed:
      raw = [None] * (n_closed - len(raw)) + raw    # pad start
  else:
      raw = raw[-n_closed:]                          # slice end
  raw.append(None)                                   # forming bar — undefined
  ```
- **PROHIBITED**: `raw = list(st.output_values)[-n:]` (no padding, no forming slot). Passes the backtest, breaks or shifts signals in live.

### Window-slid guard
- In live, if the window slid past `last_t` (container paused, feed gap, multi-bar recovery), the object holds stale state. Detect and reset:
  ```python
  if last_t > 0:
      if int(np.searchsorted(t[:n_closed], last_t, side="right")) == 0:
          engine.custom.pop("st_obj", None)
          engine.custom.pop("st_state", None)
          st = engine.persist("st_obj", factory=lambda: SuperTrend(...))
          st_state = engine.persist("st_state", factory=lambda: {"last_t": -1})
          last_t = -1
  ```
- It never triggers in the backtest; it is required for live. Full integrated pattern: `mindstrat://msf/template`.

### talipp on an auxiliary
- Same pattern, tracked with the auxiliary's `open_time`, but **feed every row**: `data_aux` holds only closed candles. Align the output to the primary by close (§7). Never mix primary and auxiliary bars in one object.

### Warmup of talipp Wilder-based indicators
- talipp RSI, ATR, etc. go in `warmup_spec["wilder_lengths"]` like their pandas-ta equivalents; SuperTrend's ATR goes repeated in a tuple (`("atr_period", "atr_period")`), because its trend state resets on each flip. A talipp indicator starts from the live window once and then adds closed bars, so the window decides where its state starts. Live sizes its window from it; the backtest ignores it.

---

## 6. Optimizer-Safe Code

### FORBIDDEN: mutating the input `data` DataFrame (validator: F5)
- **PROHIBITED**: `data["RSI"] = ta.rsi(...)`, or any `data[<column>] = <value>`.
- **Why**: the optimizer reuses one `data` DataFrame — backed by `multiprocessing.shared_memory` — across every trial in a worker. A new column reallocates the BlockManager out of the shared buffer; N workers × M trials → RAM exhaustion before the first cycle completes. It works in the Creator (which copies `data` per run) and silently dies in the optimizer.
- **REQUIRED**: compute every indicator into a LOCAL numpy array:
  ```python
  rsi_arr = ta.rsi(data["close"], length=rsi_len).to_numpy()
  adx_df  = ta.adx(data["high"], data["low"], data["close"], length=adx_len)
  adx_arr = adx_df[next(c for c in adx_df.columns if c.startswith("ADX_"))].to_numpy()
  ```
- **ALLOWED**: reading OHLCV via `.values` (a read-only view, free).

---

## 7. Auxiliary Datasets

### Read-only
- **FORBIDDEN**: modifying a DataFrame in `data_aux`; merging / joining / reindexing an auxiliary with `data` (it changes the primary's length and breaks the chart); interpolating between auxiliary bars.

### What the strategy sees
- `data_aux[key]` holds only the candles **closed up to the moment of the run**. Inside the row loop the backtest cuts it at each run; before the loop the code sees the full frame.

### No look-ahead: align by CLOSE
- **REQUIRED** for a decision on the closed bar `[i-1]`:
  ```python
  aux_close_t = aux_t + int(aux_t[1] - aux_t[0])                     # pre-loop
  idx = int(np.searchsorted(aux_close_t, t[i], side="right")) - 1    # in the loop
  ```
- **FORBIDDEN**: aligning by the auxiliary's **open** time (`searchsorted(aux_open_t, t[i], "right") - 1`): the auxiliary candle that started before the primary bar may still be open — look-ahead in the backtest. Also `side="left"` or omitting the `-1`.
- **REQUIRED**: handle `idx < 0` (no auxiliary candle closed yet).
- **The last row** of `data_aux[key]` is the candle that just closed only on the forming bar: read it only under `i == n - 1` (written literally).
- **One decision per auxiliary candle** uses `bar=(key, open_time)` and asks only for the candle that just closed (`msf_canon §8.4`).

### Essential auxiliaries must fail explicitly
```python
if "<key>" not in data_aux or data_aux["<key>"].empty:
    raise ValueError("This strategy requires <key>. Select an auxiliary dataset in the UI.")
```
- **FORBIDDEN**: silently changing the logic when an essential auxiliary is missing.

### Vectorize auxiliary indicators pre-loop
- **REQUIRED**: compute auxiliary indicators on the auxiliary DataFrame **before** the row loop, and extract the numpy arrays there.
- **FORBIDDEN**: pandas-ta or pandas operations on an auxiliary inside the loop — orders of magnitude slower than numpy indexing.

### What the app refuses
- More than 3 auxiliaries (validator F8); keys not declared in `auxiliary_datasets`; an auxiliary of another exchange or market than the primary (`aux.market_mismatch`).

---

## 8. Pandas-TA Output Handling

- **REQUIRED**: treat a result as a DataFrame when needed: `df = res.to_frame() if isinstance(res, pd.Series) else res`.
- **REQUIRED**: select multi-column outputs by position (`.iloc[:, 0]`) or by **prefix** (`next(c for c in df.columns if c.startswith("ADX_"))`), **NEVER** by a full hardcoded name: names carry the parameters and change when the user re-tunes.

---

## 9. Library Decision Rule (CRITICAL)

For each indicator the strategy uses, decide which engine handles it. Picking the wrong one is the most common source of strategies that pass the backtest and break in live.

### pandas-ta inline (convergent indicators)
Use when the indicator value at bar `t` is determined by a fixed window of past data, with no path dependency on bars BEFORE the window:

**RSI, ATR, ADX/DMI, MACD, Bollinger Bands, SMA, EMA, WMA, DEMA, TEMA, HMA, ALMA, VWMA, Stochastic, ROC, Momentum, CCI, Williams %R, MFI, Awesome Oscillator, Pivot Points (classic).**

### talipp + `engine.persist` (path-dependent indicators)
Use when the indicator value at bar `t` depends on the entire history since session/series start. Sliding windows would corrupt these:

**SuperTrend, ParabolicSAR, OBV, Accumulation/Distribution, session VWAP, Heikin-Ashi, Renko, ZigZag, KAMA, McGinleyDynamic, ChandeKrollStop, PivotsHL, SOBV, NVI, PVI, PVT.**

Heikin-Ashi, Renko, NVI, PVI and PVT are not in talipp: they use the DIY persist recipe (`mindstrat://msf/examples` Example 6). A cumulative sum (NVI, PVI, PVT, OBV, AccuDist) never forgets where it started — live starts it at the window, the backtest at the history — so use it only relative to itself (vs its own average or its change), never against a fixed level.

Also through talipp, but they converge — their memory is a fading or a finite one, which the window covers (`mindstrat://msf/canon` §1.6), and their levels can be used directly: Chaikin Oscillator, ForceIndex and KVO (EMAs of per-bar quantities: where a running total starts cancels out), EMV and Ichimoku (finite windows; pandas-ta's `ichimoku` reads future bars).

### Default error
The most common mistake is using pandas-ta vectorized for a path-dependent indicator (or a hand-rolled SuperTrend in NumPy). It passes the backtest (one pass, full history) but **breaks in live**, where the window slides and its start moves. When unsure, call `lookup_indicator(name)` — never decide from memory.

---

## 10. Commission & Slippage Model

Configured in `capital_cfg` (injected by the runtime) and applied by the engine on every fill:

```python
capital_cfg = {
    "commission": 0.05,           # percent per fill, or a flat amount
    "commission_type": "percent", # "percent" | "fixed"
    "slippage_mode": "fixed",     # "none" | "fixed" | "volume" | "random"
    "slippage_bps": 2.0,
}
```

- **percent**: `fee = price * size * (commission / 100)` per fill. **fixed**: `fee = commission` per fill.
- **Slippage** is applied adversely on every fill (a buy or a short's close pays up, a sell or a long's close collects less), book exits included; it may push a fill outside `[low, high]`, which is realistic.
- **Live has only the fixed mode** (`slippage_bps`); `volume` and `random` exist only in the backtest. For a backtest meant to match live, use `fixed`.
- Every cost default in the app is 0. Pass real costs explicitly on every run (`mindstrat://settings`).
- The strategy never calculates or tracks fees or slippage.

---

## 11. Forming-bar quarantine for path-dependent indicators (CRITICAL)

This is the rule that decides whether a strategy with path-dependent indicators matches the backtest 1:1 in live, or drifts by a few flips per day. (Not enforced.)

### The rule

> **Indicators held in `engine.persist` NEVER receive the forming bar.** Indicator feeding iterates up to `n_closed = n - 1`, NEVER up to `n`. The last row of the primary `data` is the forming bar in live; it is ALWAYS quarantined from path-dependent indicators.

### Why

In live the strategy runs many times inside one bar — at the bar's first tick, when a book order fires, after every result, when an auxiliary candle closes — and in each run the last row of `data` carries the forming bar's OHLC **up to that tick**. If the strategy calls `st.update(forming_bar_OHLC)` in each run, the path-dependent internal state (SuperTrend's final bands, Wilder-smoothed ATR, KAMA's efficiency ratio, OBV's cumulative sum) is computed from whichever partial values the runs happened to see. The closed bar's final OHLC matches, but the state accumulated through those partial updates does not, and occasionally `trend[bar_t]` in live differs from the backtest's — an extra trade, or a missing one.

In the backtest the same rows are fed their final OHLC, once. No drift.

### The correct pattern

```python
n = len(data)
n_closed = n - 1   # exclude the forming bar (always at index n-1)

last_t = st_state["last_t"]
if last_t < 0:
    for k in range(n_closed):                # NOT range(n)
        st.add(OHLCV(float(o[k]), float(h[k]), float(l[k]), float(c[k])))
    if n_closed > 0:
        st_state["last_t"] = int(t[n_closed - 1])
else:
    new_idx = int(np.searchsorted(t[:n_closed], last_t, side="right"))
    if new_idx < n_closed:
        for k in range(new_idx, n_closed):
            st.add(OHLCV(float(o[k]), float(h[k]), float(l[k]), float(c[k])))
        st_state["last_t"] = int(t[n_closed - 1])
    # else: no new closed bars — no-op. The forming bar is NEVER fed.

raw = list(st.output_values)            # length = n_closed
if len(raw) < n_closed:
    raw = [None] * (n_closed - len(raw)) + raw
else:
    raw = raw[-n_closed:]
raw.append(None)                         # forming bar: undefined
trend = np.array([
    (1.0 if v.trend == Trend.UP else -1.0) if v is not None else np.nan
    for v in raw
], dtype=np.float64)
```

### Why exits stay intra-bar

The quarantine applies only to indicators that feed signals. Exits and trigger entries live in the order book, which the engine evaluates against every tick (live) or every replayed sub-bar point (backtest), independently of any indicator value. The loop reads `signal[i-1]` — at the forming bar (`i == n - 1`) that is `signal[n-2]`, computed from the previous closed bar's final OHLC, bit-identical to the backtest.

### Forbidden vs allowed

- ❌ `for k in range(n): st.add(...)` — feeds the forming bar.
- ❌ `st.update(OHLCV(o[n-1], h[n-1], l[n-1], c[n-1]))` — feeds its partial OHLC.
- ❌ `raw = list(st.output_values)[-n:]` — assumes `n` outputs; there are `n_closed`.
- ✅ `for k in range(n_closed): st.add(...)` — closed bars only.
- ✅ `raw.append(None)` after slicing to `n_closed` — length `n`, NaN at the forming slot.
- ✅ Convergent pandas-ta indicators may be vectorized over the full column (no path state to corrupt); the forming value is partial but unused when decisions read `[i-1]`.
- ✅ talipp fed from an **auxiliary**: every row (no forming candle there).

### Which indicators are affected

Every indicator wrapped in `engine.persist`: SuperTrend, ParabolicSAR, OBV, AccuDist, ChaikinOsc, SOBV, ForceIndex, KVO, session VWAP, EMV, KAMA, McGinleyDynamic, ChandeKrollStop, PivotsHL, Ichimoku Senkou, ZigZag — and any DIY persisted indicator (Heikin-Ashi, Renko, custom hysteresis stops).

### Live-Readiness Audit dimension

The audit in `mindstrat://msf/parity` (dimension 3) verifies, for every path-dependent indicator, that the feeding loop iterates over `n_closed`, not `n`. A strategy that feeds the forming bar to a path-dependent indicator is **not live-ready ❌**.
