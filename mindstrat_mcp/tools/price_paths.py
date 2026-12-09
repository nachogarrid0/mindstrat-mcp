"""The Market Monte Carlo (price-paths robustness test) through the MCP.

The test re-runs ONE saved strategy over hundreds of altered price histories
and answers three questions with three verdicts that are never averaged:
perturbation (does it hold on similar histories), stress (does it survive the
worst), luck (is there an edge at all). It runs as an optimization whose
cycles are its paths, configured with configure_optimization's
``robustness.price_paths`` and started with start_optimization; when it
completes the backend attaches it to the strategy.

The backend serves the whole evidence (one record per path, equity curves) so
the app can draw it. A model needs the verdicts and the numbers they rest on,
so everything here is shaped down: no path rows, no curves.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import config
from ..client import BackendClient
from ..errors import McpToolError
from ..shaping import round_numbers

_KEY_FIELDS = ("key", "value", "threshold", "mark", "count", "total", "context", "ci", "scope", "cut",
               "kind", "trials", "clusters", "trials_basis", "psr", "days", "status", "direction", "placements",
               "non_monotone", "p95", "limit", "basis", "candidates", "criterion")
_QS = ("p10", "p50", "p90")


def _pick(src: Any, keys) -> dict[str, Any]:
    if not isinstance(src, Mapping):
        return {}
    return {k: src[k] for k in keys if src.get(k) is not None}


def _quant(q: Any, keys=_QS) -> dict[str, Any] | None:
    return _pick(q, keys) or None


def is_run_bucket(value: Any) -> bool:
    """A run's (or a strategy's attached) evidence and analysis, as opposed
    to one path's detail (``path`` + ``matches_run``)."""
    return isinstance(value, Mapping) and ("analytics" in value or "run" in value)


def digest(bucket: Any) -> dict[str, Any] | None:
    """The run's verdict in a few lines: the gate, its three pillars and what
    limits it, the user's own limits, the numbers each pillar is judged on,
    and whether the run itself can be trusted (quality)."""
    if not isinstance(bucket, Mapping):
        return None
    a = bucket.get("analytics")
    if not isinstance(a, Mapping):
        return {"opt_id": bucket.get("opt_id"), "analysis": "missing"}
    if a.get("error"):
        return {"opt_id": bucket.get("opt_id"), "analysis_error": a.get("error")}
    q = a.get("quality") or {}
    stylized = q.get("stylized") or {}
    return round_numbers({
        "opt_id": bucket.get("opt_id"),
        "gate": a.get("gate"),
        "limits": a.get("limits"),
        "thresholds_version": a.get("thresholds_version"),
        "base": a.get("base"),
        "key_numbers": [_pick(k, _KEY_FIELDS) for k in a.get("key_numbers") or []],
        "quality": {
            "complete": q.get("complete"),
            "identity_ok": q.get("identity_ok"),
            "rebuilt_vs_saved": q.get("rebuilt_vs_saved") or None,
            # Not the backtest that was saved (another window, data or costs).
            # {} when the run's base is the saved backtest; None for runs from
            # before the saved metrics travelled with the run.
            "differs_from_saved": q.get("differs_from_saved"),
            "paths": q.get("paths"),
            "failed_paths": q.get("failed_paths"),
            "stopped_in": q.get("stopped_in"),
            "aborted": q.get("aborted"),
            "inactive_families": q.get("inactive_families") or None,
            "legacy_families": q.get("legacy_families") or None,
            "skipped_scenarios": [s.get("preset") for s in q.get("skipped") or [] if isinstance(s, Mapping)] or None,
            "histories_look_real": stylized.get("ok"),
            "bad_prints": (q.get("bad_prints") or {}).get("count"),
        },
    })


def _families(perturbation: Mapping[str, Any]) -> dict[str, Any]:
    out = {}
    for name, f in (perturbation.get("families") or {}).items():
        if not isinstance(f, Mapping):
            continue
        metrics = f.get("metrics") or {}
        out[name] = {
            **_pick(f, ("n", "failed", "profitable", "profitable_share", "profitable_ci", "same_share",
                        "base_rank", "breached", "stop", "legacy_generator", "verdict")),
            "roi_pct": _quant(f.get("roi")),
            "roi_p10_ci": f.get("roi_p10_ci"),
            "drawdown_pct": _quant(f.get("drawdown_pct"), ("p50", "p95", "p99")),
            "market_move_pct": _quant(metrics.get("pp_market")),
            "trades": _quant(metrics.get("trades")),
        }
    return out


def _scenarios(stress: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for s in stress.get("scenarios") or []:
        if not isinstance(s, Mapping):
            continue
        rows.append({
            **_pick(s, ("key", "n", "failed", "profitable", "breached", "breach_share", "breach_ci", "dd_basis",
                        "severity", "verdict", "reason")),
            "event_drawdown_pct": _quant(s.get("drawdown_pct"), ("p50", "p90")),
            "event_return_vs_original_pct": _quant(s.get("event_ret_vs_base")),
            # The placement that ended worst, and the one that fell deepest during the event
            # (with the original's drawdown in that same window, base_drawdown_pct).
            "worst": s.get("worst"),
            "deepest": s.get("max_dd"),
            "max_exposure": s.get("max_exposure"),
        })
    return rows


def full(bucket: Any) -> dict[str, Any]:
    """Every pillar's own figures, still without paths or curves."""
    out = digest(bucket) or {}
    a = (bucket or {}).get("analytics") if isinstance(bucket, Mapping) else None
    if not isinstance(a, Mapping) or a.get("error"):
        return out
    pert, stress, luck, risk = (a.get(k) or {} for k in ("perturbation", "stress", "luck", "risk"))
    run = bucket.get("run") or {}
    cfg = bucket.get("cfg") or {}
    out.update(round_numbers({
        "perturbation": {"verdict": pert.get("verdict"), "families": _families(pert)},
        "stress": {
            **_pick(stress, ("verdict", "dd_basis", "base_over_limit", "asset_class", "dd_limit_pct")),
            "scenarios": _scenarios(stress),
            "breaking_headline": stress.get("breaking_headline"),
            "breaking": [_pick(b, ("hours", "direction", "anchor", "rank", "status", "depth", "record",
                                   "below_record", "non_monotone", "base_over_limit", "base_event_dd"))
                         for b in stress.get("breaking") or [] if isinstance(b, Mapping)],
        },
        "luck": {
            "verdict": luck.get("verdict"),
            "permutation": _pick(luck.get("permutation"), ("p", "k", "n", "stop", "scope", "cut", "detrend",
                                                           "verdict")) or None,
            "dsr": _pick(luck.get("dsr"), ("dsr", "kind", "sr_annual", "sr0_annual", "sr_se_annual", "n_trials",
                                           "n_clusters", "n_basis", "trials_source", "psr", "scope", "cut", "t",
                                           "oos", "verdict")) or None,
            "pbo": _pick(luck.get("pbo"), ("pbo", "prob_oos_loss", "degradation", "candidates", "criterion",
                                           "splits", "verdict")) or None,
        },
        "risk": _pick(risk, ("drawdown_pct", "drawdown_ci", "underwater_days", "cvar5_daily", "breached",
                             "dd_limit_pct", "worst5_roi", "worst5_n", "kill_switch_pct", "basis_paths")),
        "run": _pick(run, ("completed", "failed", "seconds", "phases_done", "stopped_in", "aborted",
                           "start_bar", "hold_days", "depth", "seed")),
        "configuration": cfg.get("config"),
        "strategy": _pick(cfg, ("saved_strategy_id", "symbol", "timeframe", "fine_timeframe",
                                "source_opt_id", "selection_cut")),
    }))
    return out


async def get_price_paths_result(client: BackendClient, opt_id: int, detail: bool = True) -> dict[str, Any]:
    """The analysis of a Market Monte Carlo run, as the app computes it when
    it opens the run (new thresholds re-rate old runs; nothing is recomputed
    here)."""
    payload = await client.get(f"/manager/optimizations/{opt_id}/metadata", timeout=config.LONG_TIMEOUT)
    if not isinstance(payload, Mapping):
        raise McpToolError(f"Unexpected metadata response for optimization {opt_id}")
    bucket = (payload.get("robustness") or {}).get("PricePaths")
    if not isinstance(bucket, Mapping):
        active = payload.get("active_tests") or []
        raise McpToolError(
            f"Optimization {opt_id} has no Market Monte Carlo result"
            + (" (it is not a Market Monte Carlo run)." if "PricePaths" not in active
               else " yet: the run may still be starting. Poll get_optimization_status.")
        )
    out = full(bucket) if detail else digest(bucket)
    out["how_to_read"] = (
        "gate.status is 'pass' only when all three pillars pass; the pillars are never averaged. "
        "Each key number carries its threshold and its own mark; a threshold with personal=true is "
        "the user's own limit. quality must say complete and identity_ok before any verdict is "
        "trusted. A stress scenario's drawdown is the account's during the event, from its earlier "
        "peak, so it includes what the strategy was already down; deepest.base_drawdown_pct is the "
        "original's in that same window, and the difference is what the event added. To look into "
        "one history, get_cycle_detail on this opt_id with its cycle number."
    )
    return out


async def get_price_paths_catalog(client: BackendClient, include_scenario_schema: bool = False) -> dict[str, Any]:
    """What a run can be configured with: the configuration's fields and
    defaults, the stress presets and the crashes they are anchored on, the
    real events the replicas splice in, and the fixed thresholds."""
    cat = await client.get("/optimizer/price-paths/catalog")
    if not isinstance(cat, Mapping):
        raise McpToolError("Unexpected price-paths catalogue response")
    schema = cat.get("config_schema") or {}
    defs = schema.get("$defs") or {}
    keep = ("type", "default", "description", "minimum", "maximum", "exclusiveMinimum",
            "exclusiveMaximum", "enum", "maxItems")
    fields = {}
    for name, spec in (schema.get("properties") or {}).items():
        if not isinstance(spec, Mapping):
            continue
        fields[name] = _pick(spec, keep)
        # perturbation, stress and luck are objects of their own: their fields
        # and limits, so a model knows what placements or block_days take.
        ref = str(spec.get("$ref") or "").rsplit("/", 1)[-1]
        nested = (defs.get(ref) or {}).get("properties") if ref else None
        if isinstance(nested, Mapping):
            fields[name]["fields"] = {sub: _pick(sp, keep) for sub, sp in nested.items() if isinstance(sp, Mapping)}
    out = {
        "configuration_defaults": cat.get("config_defaults"),
        "configuration_fields": fields,
        "presets": cat.get("presets"),
        "events": {name: _pick(ev, ("anchor", "pre_hours", "post_hours", "symbols", "about"))
                   for name, ev in (cat.get("events") or {}).items() if isinstance(ev, Mapping)},
        "jitter_levels": cat.get("jitter_levels"),
        "depths": cat.get("depths"),
        "thresholds": cat.get("thresholds"),
        "scenario_version": cat.get("scenario_version"),
    }
    if include_scenario_schema:
        out["scenario_schema"] = cat.get("scenario_schema")
    return out


async def validate_price_paths(
    client: BackendClient,
    strategy_id: int,
    price_paths: dict[str, Any] | None = None,
    intrabar_timeframe: str | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """A configuration checked against one saved strategy before anything
    starts: the same refusals the start would give, the warnings (costs at
    zero, few trades, limits no count can prove, replicas without data, no
    optimization behind the strategy), and an estimate of size and time from
    one real backtest."""
    body: dict[str, Any] = {"strategy_id": int(strategy_id), "config": dict(price_paths or {})}
    if intrabar_timeframe:
        body["intrabar_timeframe"] = intrabar_timeframe
    if workers:
        body["workers"] = int(workers)
    result = await client.post("/optimizer/price-paths/validate", json=body, timeout=config.LONG_TIMEOUT)
    if not isinstance(result, Mapping):
        raise McpToolError("Unexpected price-paths validation response")
    return round_numbers(dict(result))
