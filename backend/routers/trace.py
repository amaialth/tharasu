"""Live trace of a paper-trade run — stream what the engine is actually doing.

The paper trades this app opens are not placed by a chatty LLM agent. A
deterministic pipeline decides them:

    1. universe      nifty100 / nifty50 / bse250
    2. indicators    per-stock, computed from the last 6 months of bars
    3. market bias   FII/DII flow applied to every score
    4. concentration sector spread applied to every score
    5. scoring       weights summed into one score per stock
    6. gate          >= 2 aligned signals, max 8 trades, no duplicate open trade
    7. order         a paper trade row is written with an entry price

`/api/trace/ws` replays a real run through that pipeline as events, so the UI
can draw it. The events are honest: every number is the one the runner
actually used, and a skipped stock is reported as skipped, not hidden.

`dry_run` (the default) reads the same data and writes nothing. Turning it off
runs the real daily runner, which opens paper trades — the caller must opt in.
"""

from __future__ import annotations

import asyncio
import threading
import traceback
from datetime import datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter(prefix="/api/trace", tags=["trace"])

# Node ids the frontend draws. Kept here so the trace and the diagram cannot
# drift apart: an event naming an unknown node is a bug, not a silent no-op.
NODES = {
    "universe": "Universe",
    "indicators": "Indicators",
    "fii_dii": "FII/DII flow",
    "concentration": "Concentration",
    "scoring": "Scoring",
    "gate": "Trade gate",
    "order": "Paper trade",
}

# Indicators the recommender can fire, grouped by what they read.
INDICATOR_GROUPS = {
    "price action": ["Gap Up (Filled)", "Gap Up (Unfilled)", "Gap Down (Filled - Reversal)",
                     "Gap Down (Unfilled)", "Breakout (Volume Confirmed)", "Breakout (Weak Volume)",
                     "Breakdown Below Support"],
    "levels": ["Near Major Support", "Near Major Resistance"],
    "momentum": ["RSI Oversold", "RSI Overbought", "EMA 9/21 Cross Up", "EMA 9/21 Cross Down",
                 "RSI Confirmed Cross Up", "RSI Confirmed Cross Down"],
    "trend": ["Strong Uptrend", "Strong Downtrend"],
    "volume": ["Volume Spike (Bullish)", "Volume Spike (Bearish)"],
    "seasonality": ["Cyclical (Bullish Month)", "Cyclical (Bearish Month)"],
    "flow": ["FII/DII Flow (BULLISH)", "FII/DII Flow (BEARISH)"],
    # Emitted by the concentration check, e.g. "Sector Concentration (FMCG)".
    "concentration": ["Sector Concentration"],
    # Cross-sectional factors: "Alpha101 001 (top quintile)" and so on. Grouped
    # separately so the calibration loop can tell a published factor's record
    # from the hand-written rules' record.
    "alpha": ["Alpha101"],
}


def _group_for(signal_type: str) -> str:
    for group, names in INDICATOR_GROUPS.items():
        for name in names:
            # Some signals carry a suffix the caller fills in: the sector name
            # in "Sector Concentration (FMCG)", the id and quintile in
            # "Alpha101 012 (top quintile)".
            if (signal_type == name
                    or signal_type.startswith(name + " ")
                    or signal_type.startswith(name + " (")):
                return group
    return "other"


def _bus_stage(node: str, status: str, detail: str) -> None:
    """Mirror a trace stage onto the Mission Control bus as a NODE_STATE.

    The paper pipeline is deterministic, so ``node_kind`` says so. A UI that
    painted these as LLM agents would be describing a pipeline that does not
    exist.
    """
    from backend.command_center_bus import bus

    bus.publish(
        "NODE_STATE",
        run_id=_bus_run_id(),
        mode="PAPER",
        source=node,
        node_kind="deterministic",
        status="ACTIVE" if status == "running" else "APPROVED",
        confidence=None,
        tokens=None,
        latency_ms=None,
        summary=detail,
        detail_payload={"stage_status": status},
    )


def _bus_run_id() -> str:
    """One id per paper run, so the dashboard can group a run's frames."""
    from datetime import datetime, timezone

    global _CURRENT_RUN
    if _CURRENT_RUN is None:
        _CURRENT_RUN = "paper_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return _CURRENT_RUN


_CURRENT_RUN: str | None = None


class _Emitter:
    """Collects events in the worker thread; the endpoint forwards them."""

    def __init__(self) -> None:
        self.queue: list[dict] = []
        self.done = threading.Event()

    def emit(self, event: dict) -> None:
        event.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
        self.queue.append(event)
        # Instrumentation is best-effort: a dashboard must never be a reason for
        # the runner to fail.
        try:
            if event.get("type") == "stage":
                _bus_stage(event.get("node"), event.get("status", ""),
                           event.get("detail", ""))
            elif event.get("type") == "pick":
                from backend.command_center_bus import bus

                passed = event.get("status") == "pass"
                bus.publish(
                    "RISK_CHECK",
                    run_id=_bus_run_id(),
                    ticker=event.get("ticker"),
                    mode="PAPER",
                    source="risk_guardrail",
                    node_kind="deterministic",
                    check_id="trade_gate",
                    status="APPROVED" if passed else "REJECTED",
                    confidence=event.get("score") if passed else None,
                    tokens=None,
                    latency_ms=None,
                    summary=(
                        f"{event.get('aligned')} aligned signals, score {event.get('score')}"
                        if passed else str(event.get("reason") or "skipped")
                    ),
                    detail_payload=event,
                )
            elif event.get("type") == "filled":
                from backend.command_center_bus import bus

                bus.publish(
                    "ORDER_EVENT",
                    run_id=_bus_run_id(),
                    ticker=event.get("ticker"),
                    mode="PAPER",
                    source="broker_router",
                    node_kind="deterministic",
                    status="APPROVED",
                    confidence=None,
                    tokens=None,
                    latency_ms=None,
                    summary=(
                        f"PAPER {event.get('direction')} {event.get('ticker')} "
                        f"at {event.get('entry_price')} — nothing sent to a broker"
                    ),
                    detail_payload=event,
                )
        except Exception:  # noqa: BLE001
            pass


def _run_trace(emitter: _Emitter, universe: str, dry_run: bool) -> None:
    """Run the real pipeline, narrating it. Runs in a worker thread."""
    try:
        from backend.paper_runner import (
            DEFAULT_MAX_TRADES, MIN_ALIGNED, _aligned_count, _already_open, _picks,
        )
        from backend.recommender import recommend

        emitter.emit({"type": "stage", "node": "universe", "status": "running",
                      "detail": f"scanning {universe}"})

        # The recommender is one call that does stages 2-5 internally; it is
        # narrated around rather than instrumented line by line, so the numbers
        # stay exactly what the runner uses.
        emitter.emit({"type": "stage", "node": "indicators", "status": "running",
                      "detail": "reading 6 months of bars per stock"})
        emitter.emit({"type": "stage", "node": "fii_dii", "status": "running",
                      "detail": "market bias from FII/DII flow"})
        emitter.emit({"type": "stage", "node": "concentration", "status": "running",
                      "detail": "sector spread penalty"})

        recommendation = recommend(universe=universe)

        total = recommendation.get("total_with_signals") or 0
        emitter.emit({"type": "stage", "node": "universe", "status": "done",
                      "detail": f"{total} stocks produced signals"})
        emitter.emit({"type": "stage", "node": "indicators", "status": "done",
                      "detail": "per-stock signals computed"})
        bias = recommendation.get("market_bias")
        bias_label = bias.get("bias") if isinstance(bias, dict) else (bias or "neutral")
        emitter.emit({"type": "stage", "node": "fii_dii", "status": "done",
                      "detail": str(bias_label)})
        emitter.emit({"type": "stage", "node": "concentration", "status": "done",
                      "detail": "applied"})

        picks = _picks(recommendation)
        emitter.emit({"type": "stage", "node": "scoring", "status": "running",
                      "detail": f"{len(picks)} picks scored above the threshold"})

        # Every pick's own signals, so the diagram can light up the indicators
        # that actually fired — this is the "what is it looking at" view.
        for rec in picks:
            for sig in rec.get("signals", []):
                emitter.emit({
                    "type": "signal",
                    "node": "indicators",
                    "ticker": rec.get("ticker"),
                    "group": _group_for(sig.get("type", "")),
                    "name": sig.get("type"),
                    "direction": sig.get("direction"),
                    "weight": sig.get("weight"),
                    "value": sig.get("value"),
                })
        emitter.emit({"type": "stage", "node": "scoring", "status": "done",
                      "detail": "scores summed"})

        emitter.emit({"type": "stage", "node": "gate", "status": "running",
                      "detail": f"min {MIN_ALIGNED} aligned signals, max {DEFAULT_MAX_TRADES} trades"})

        opened: list[dict] = []
        skipped: list[dict] = []
        for rec in picks:
            ticker = rec.get("ticker")
            if not ticker:
                continue
            aligned = _aligned_count(rec)
            if len(opened) >= DEFAULT_MAX_TRADES:
                skipped.append({"ticker": ticker, "reason": "trade cap reached"})
                continue
            if aligned < MIN_ALIGNED:
                skipped.append({"ticker": ticker, "reason": f"only {aligned} aligned signal(s)"})
                continue
            if _already_open(ticker):
                skipped.append({"ticker": ticker, "reason": "already has an open paper trade"})
                continue
            opened.append({"ticker": ticker, "direction": rec.get("direction"),
                           "score": rec.get("score"), "aligned": aligned,
                           "signals": [s.get("type") for s in rec.get("signals", [])]})
            emitter.emit({"type": "pick", "node": "gate", "status": "pass",
                          "ticker": ticker, "direction": rec.get("direction"),
                          "score": rec.get("score"), "aligned": aligned})

        for s in skipped:
            emitter.emit({"type": "pick", "node": "gate", "status": "skip",
                          "ticker": s["ticker"], "reason": s["reason"]})

        emitter.emit({"type": "stage", "node": "gate", "status": "done",
                      "detail": f"{len(opened)} passed, {len(skipped)} skipped"})

        if dry_run:
            emitter.emit({"type": "stage", "node": "order", "status": "skipped",
                          "detail": "dry run — no paper trades written"})
        else:
            # The real runner writes the trades. It re-scans, which is slower,
            # but keeps one code path for opening trades.
            from backend.paper_runner import run_daily_paper_trades

            emitter.emit({"type": "stage", "node": "order", "status": "running",
                          "detail": "writing paper trades"})
            summary = run_daily_paper_trades(universe=universe)
            for o in summary.get("opened", []):
                emitter.emit({"type": "filled", "node": "order", "ticker": o.get("ticker"),
                              "entry_price": o.get("entry_price"),
                              "trade_id": o.get("trade_id"),
                              "direction": o.get("direction")})
            emitter.emit({"type": "stage", "node": "order", "status": "done",
                          "detail": f"{len(summary.get('opened', []))} paper trades opened"})

        emitter.emit({"type": "complete", "dry_run": dry_run,
                      "opened": len(opened), "skipped": len(skipped)})
    except Exception as exc:  # noqa: BLE001 - report to the UI, never hang it
        emitter.emit({"type": "error", "message": str(exc),
                      "traceback": traceback.format_exc()[-1500:]})
        emitter.emit({"type": "complete", "error": True})
    finally:
        emitter.done.set()


@router.websocket("/ws")
async def trace_websocket(websocket: WebSocket):
    """Stream one paper-trade run, stage by stage.

    Query: universe (nifty50|nifty100|bse250), dry_run (1 by default).
    """
    await websocket.accept()
    try:
        universe = websocket.query_params.get("universe", "nifty100")
        if universe not in ("nifty50", "nifty100", "bse250"):
            universe = "nifty100"
        # Anything other than an explicit 0 is a dry run: opening trades must
        # be a deliberate choice, never a side effect of looking at the graph.
        dry_run = websocket.query_params.get("dry_run", "1") != "0"

        await websocket.send_json({
            "type": "init",
            "nodes": NODES,
            "indicator_groups": INDICATOR_GROUPS,
            "universe": universe,
            "dry_run": dry_run,
        })

        # A new trace starts a new paper run id, otherwise every scan for the
        # life of the process would be grouped as a single run.
        global _CURRENT_RUN
        _CURRENT_RUN = None

        emitter = _Emitter()
        worker = threading.Thread(target=_run_trace, args=(emitter, universe, dry_run), daemon=True)
        worker.start()

        sent = 0
        while True:
            while sent < len(emitter.queue):
                await websocket.send_json(emitter.queue[sent])
                sent += 1
            if emitter.done.is_set() and sent >= len(emitter.queue):
                break
            await asyncio.sleep(0.15)
    except WebSocketDisconnect:
        return
    except Exception as exc:  # noqa: BLE001
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001 - socket already gone
            pass
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass
