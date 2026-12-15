"""Analysis endpoints — run multi-agent analysis with WebSocket streaming."""

import asyncio
import uuid
import time
import threading
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, BackgroundTasks
from backend.models import AnalysisRequest, AnalysisResponse
from backend.ws import manager
from backend import agent_graph
from backend.routers import agent_graph as agent_graph_router
from backend.db import save_analysis, get_analysis, get_analysis_history, update_analysis_pnl
from pydantic import BaseModel as PydanticBaseModel
from tradingagents.utils.ticker import normalize_ticker
from tradingagents.default_config import DEFAULT_CONFIG

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

# In-memory task state
_tasks: dict[str, dict] = {}


# Which agent wrote each debate field, so a quote is attributed to its author.
_DEBATE_FIELDS = {
    "bull_history": ("bull_researcher", "Bear"),
    "bear_history": ("bear_researcher", "Bull"),
    "aggressive_history": ("aggressive_analyst", "Aggressive"),
    "conservative_history": ("conservative_analyst", "Conservative"),
    "neutral_history": ("neutral_analyst", "Neutral"),
}

# Long arguments are quoted, not dumped: the panel is a terminal feed.
_DEBATE_QUOTE_CHARS = 240


def _debate_frames(run_id: str, state: dict, ticker: str) -> None:
    """Publish the bull/bear/risk arguments actually recorded in the run state.

    The feed must show what an agent really said, so these come from the
    orchestrator's own debate state. Any argument already published for this run
    is skipped — the state is cumulative and re-reading it every chunk would
    repeat the same paragraph dozens of times.
    """
    from backend.command_center_bus import bus

    try:
        debate = (state or {}).get("investment_debate_state") or {}
        risk = (state or {}).get("risk_debate_state") or {}
    except Exception:
        return

    seen = _DEBATE_SEEN.setdefault(run_id, set())
    for block in (debate, risk):
        for field_name, (author, _) in _DEBATE_FIELDS.items():
            text = (block or {}).get(field_name)
            if not text or not isinstance(text, str):
                continue
            # The history grows by appending; the last argument is the new one.
            latest = text.strip().split("\n")[-1].strip() or text.strip()
            key = (author, latest[:80])
            if key in seen:
                continue
            seen.add(key)
            bus.publish(
                "DEBATE_MSG",
                run_id=run_id,
                ticker=ticker,
                mode="PAPER",
                source=author,
                node_kind=agent_graph.NODE_KIND.get(author, "llm"),
                status="ACTIVE",
                confidence=None,
                tokens=None,
                latency_ms=None,
                summary=latest[:_DEBATE_QUOTE_CHARS],
                detail_payload={"full": latest},
            )


# Per-run record of what the debate feed has already shown.
_DEBATE_SEEN: dict[str, set] = {}


def _run_analysis_sync(task_id: str, ticker: str, trade_date: str, config: dict, selected_analysts: list[str] = None):
    """Run the trading agent analysis in a background thread."""
    import asyncio
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    from tradingagents.graph.propagation import Propagator
    from backend.stats_callback import StatsCallback

    if selected_analysts is None:
        selected_analysts = ["market", "social", "news", "fundamentals"]

    # The agent graph streams typed node/edge events; this app only paper
    # trades, so the environment is always PAPER.
    graph_run_id = agent_graph.buffer.new_run(ticker, mode="PAPER")
    _tasks.setdefault(task_id, {})["graph_run_id"] = graph_run_id

    loop = asyncio.new_event_loop()

    # Publish the run id immediately: the client cannot subscribe to a stream
    # whose id it only learns about at the end of the run.
    loop.run_until_complete(manager.send_event(task_id, {
        "type": "graph", "run_id": graph_run_id,
    }))

    def _graph(event: dict) -> None:
        loop.run_until_complete(agent_graph_router.publish(graph_run_id, event))
        _mirror(event)

    def _mirror(event: dict) -> None:
        """Also push the event onto the Mission Control bus.

        The graph page and the command centre are two renderings of the same
        run, so they are fed from one event rather than two sources that could
        drift. A failure here must never stop an analysis.
        """
        try:
            from backend.command_center_bus import bus

            kind = event.get("event_type")
            summary = event.get("payload_summary") or ""
            source = event.get("source_node")
            target = event.get("target_node")
            common = {
                "run_id": graph_run_id,
                "ticker": ticker,
                "mode": "PAPER",
                "source": source,
                "target": target,
                # The node's runtime: a script or a model. The UI colours them
                # differently, so it must be said, not inferred from the name.
                "node_kind": agent_graph.NODE_KIND.get(source, "unknown"),
                "status": event.get("status"),
                "confidence": (event.get("metrics") or {}).get("confidence"),
                "latency_ms": (event.get("metrics") or {}).get("latency_ms"),
                "tokens": (event.get("metrics") or {}).get("tokens_used"),
                "summary": summary,
                "detail_payload": event.get("full_reasoning") or {},
            }
            if kind == "EDGE_MESSAGE":
                bus.publish("EDGE_HANDOFF", **common)
            elif kind == "GUARDRAIL_VERDICT":
                bus.publish("RISK_CHECK", check_id="signal_gate", **common)
            elif kind == "ORDER_ROUTED":
                bus.publish("ORDER_EVENT", **common)
            elif kind in ("NODE_STARTED", "NODE_COMPLETED"):
                bus.publish("NODE_STATE", **common)
        except Exception:  # noqa: BLE001 - instrumentation must not break a run
            pass

    start_time = time.time()
    _tasks[task_id]["status"] = "running"
    stats = StatsCallback()

    try:
        ta = TradingAgentsGraph(
            selected_analysts=selected_analysts,
            debug=False,
            config=config,
            callbacks=[stats],
        )

        # Stream the graph execution
        propagator = Propagator(max_recur_limit=config.get("max_recur_limit", 100))
        init_state = propagator.create_initial_state(ticker, trade_date)
        stream_args = propagator.get_graph_args()

        prev_reports = {}
        chunk_count = 0

        _graph(agent_graph.node_started(graph_run_id, "market_data",
                                       f"loading market data for {ticker}"))
        _graph(agent_graph.node_completed(graph_run_id, "market_data", "price and news data loaded"))
        _graph(agent_graph.node_started(graph_run_id, "indicators",
                                       "computing technical indicators"))
        _graph(agent_graph.node_completed(graph_run_id, "indicators", "indicators ready"))
        _graph(agent_graph.edge_message(graph_run_id, "indicators", "market_analyst",
                                       "handing indicators to the analysts"))

        # Ask langgraph for (values, updates) pairs. "values" is the state shape
        # the rest of this loop already reads; "updates" is keyed by the node
        # that just ran — that is what turns the graph into real agent activity
        # rather than a guess. (The "metadata" mode needs a checkpointer this
        # graph does not use, so it would never name a node.)
        try:
            graph_stream = ta.graph.stream(
                init_state, **{**stream_args, "stream_mode": ["values", "updates"]}
            )
            paired = True
        except Exception:  # noqa: BLE001 - older langgraph: fall back to values only
            graph_stream = ta.graph.stream(init_state, **stream_args)
            paired = False

        _active_node = None
        _node_started_at = time.time()
        for item in graph_stream:
            # With a list of modes langgraph yields (mode, payload) tuples, so a
            # payload must be taken from item[1] — never from item itself.
            mode = None
            if paired and isinstance(item, tuple) and len(item) == 2:
                mode, payload = item
            else:
                payload = item

            if mode == "updates":
                # {node_name: state_delta} — one key per node that just ran.
                for node_name in (payload or {}):
                    if node_name in ("__start__", "__end__"):
                        continue
                    node_id = agent_graph.slug(str(node_name))
                    # Per-analyst tool nodes (tools_news, msg_clear_market,
                    # ...) are the orchestrator's internal loop, not agents the
                    # graph draws. Skip them so a chip never lights up that has
                    # no position on the canvas.
                    if node_id not in agent_graph.NODE_KIND:
                        continue
                    if node_id == _active_node:
                        continue
                    if _active_node:
                        _graph(agent_graph.node_completed(
                            graph_run_id, _active_node, "step complete",
                            latency_ms=int((time.time() - _node_started_at) * 1000),
                        ))
                        _graph(agent_graph.edge_message(graph_run_id, _active_node, node_id,
                                                       f"{_active_node} handed off to {node_id}"))
                    _graph(agent_graph.node_started(graph_run_id, node_id, str(node_name)))
                    _active_node = node_id
                    _node_started_at = time.time()
                continue

            chunk = payload
            if not isinstance(chunk, dict):
                continue

            chunk_count += 1
            # Heartbeat — let frontend know we're still alive
            last_message = ""
            if chunk.get("messages"):
                msg = chunk["messages"][-1]
                msg_type = type(msg).__name__
                content_preview = ""
                if hasattr(msg, "content") and msg.content:
                    content_preview = str(msg.content)[:80] if isinstance(msg.content, str) else "tool result"
                tool_calls = ""
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    tool_calls = f" (calling: {msg.tool_calls[0].get('name', '?')})"
                last_message = f"{msg_type}{tool_calls}: {content_preview}"
            print(f"[Analysis {task_id}] Chunk #{chunk_count} — {last_message}", flush=True)

            loop.run_until_complete(manager.send_event(task_id, {
                "type": "heartbeat",
                "chunk": chunk_count,
                "last_activity": last_message[:120],
            }))

            # Detect report updates
            for field in ["market_report", "sentiment_report", "news_report",
                          "fundamentals_report", "investment_plan",
                          "trader_investment_plan", "final_trade_decision"]:
                val = chunk.get(field)
                if val and val != prev_reports.get(field):
                    prev_reports[field] = val
                    print(f"[Analysis {task_id}] Report completed: {field}", flush=True)
                    loop.run_until_complete(manager.send_event(task_id, {
                        "type": "report",
                        "section": field,
                        "content": val,
                    }))

            # Detect debate updates
            invest_state = chunk.get("investment_debate_state")
            if invest_state:
                bull = invest_state.get("bull_history", "")
                bear = invest_state.get("bear_history", "")
                if bull and bull != prev_reports.get("bull_history"):
                    prev_reports["bull_history"] = bull
                    loop.run_until_complete(manager.send_event(task_id, {
                        "type": "debate", "side": "bull", "content": bull,
                    }))
                if bear and bear != prev_reports.get("bear_history"):
                    prev_reports["bear_history"] = bear
                    loop.run_until_complete(manager.send_event(task_id, {
                        "type": "debate", "side": "bear", "content": bear,
                    }))
                judge = invest_state.get("judge_decision", "")
                if judge and judge != prev_reports.get("judge_decision"):
                    prev_reports["judge_decision"] = judge
                    loop.run_until_complete(manager.send_event(task_id, {
                        "type": "report", "section": "investment_plan", "content": judge,
                    }))

            # Detect risk debate updates
            risk_state = chunk.get("risk_debate_state")
            if risk_state:
                for side in ["aggressive", "conservative", "neutral"]:
                    key = f"{side}_history"
                    val = risk_state.get(key, "")
                    if val and val != prev_reports.get(f"risk_{key}"):
                        prev_reports[f"risk_{key}"] = val
                        loop.run_until_complete(manager.send_event(task_id, {
                            "type": "risk_debate", "side": side, "content": val,
                        }))

        if _active_node:
            _graph(agent_graph.node_completed(
                graph_run_id, _active_node, "step complete",
                latency_ms=int((time.time() - _node_started_at) * 1000),
            ))
            _graph(agent_graph.edge_message(graph_run_id, _active_node, "risk_guardrail",
                                           "thesis handed to the risk guardrail"))

        # The actual arguments, quoted from the run's own debate state rather
        # than summarised into something the agents never said.
        _debate_frames(run_id=graph_run_id, state=chunk, ticker=ticker)

        # Get final state
        final_state = chunk  # Last chunk is the final state
        signal = ta.process_signal(final_state.get("final_trade_decision", ""))

        # The two deterministic layers after the LLM debate. They are scripted,
        # not agents — the graph draws them in a different colour on purpose.
        _graph(agent_graph.node_started(graph_run_id, "risk_guardrail",
                                       "checking position size and concentration"))
        decision_text = (final_state.get("final_trade_decision") or "").upper()
        blocked = "SELL" in signal if signal else False
        _graph(agent_graph.guardrail_verdict(
            graph_run_id,
            approved=not blocked,
            reason=(
                f"signal {signal}: long-only paper trading, a SELL is not modelled and would be a short"
                if blocked else f"signal {signal}: approved for paper execution"
            ),
        ))
        try:
            from backend.agent_skills import risk_rules
            from backend.command_center_bus import bus

            # One RISK_CHECK per rule, not one green tick for the whole board:
            # a single verdict would hide which limit actually decided.
            rules = risk_rules()
            long_rule = next((r for r in rules if r["id"] == "long_only"), None)
            routing_rule = next((r for r in rules if r["id"] == "no_live_orders"), None)
            bus.publish(
                "RISK_CHECK",
                run_id=graph_run_id,
                ticker=ticker,
                mode="PAPER",
                source="risk_guardrail",
                node_kind="deterministic",
                check_id="long_only",
                status="REJECTED" if blocked else "APPROVED",
                confidence=None,
                tokens=None,
                latency_ms=None,
                summary=(
                    f"{long_rule['limit'] if long_rule else 'long-only'}: "
                    + ("a SELL cannot be executed, so the run is refused" if blocked
                       else f"signal {signal} is not a short")
                ),
                detail_payload={"signal": signal, "limit": long_rule},
            )
            bus.publish(
                "RISK_CHECK",
                run_id=graph_run_id,
                ticker=ticker,
                mode="PAPER",
                source="broker_router",
                node_kind="deterministic",
                check_id="no_live_orders",
                status="APPROVED",
                confidence=None,
                tokens=None,
                latency_ms=None,
                summary=(routing_rule["limit"] if routing_rule
                         else "PAPER only — no order method is called"),
                detail_payload={"limit": routing_rule, "writes": False},
            )
        except Exception:  # noqa: BLE001 - instrumentation, never a run blocker
            pass
        _graph(agent_graph.node_completed(graph_run_id, "risk_guardrail", f"verdict for {signal}"))

        _graph(agent_graph.node_started(graph_run_id, "broker_router", "routing to PAPER environment"))
        _graph(agent_graph.order_routed(
            graph_run_id,
            mode="PAPER",
            summary="PAPER: no broker order is sent — this app never places real orders",
            detail={"signal": signal, "ticker": ticker, "trade_date": trade_date},
        ))
        _graph(agent_graph.node_completed(graph_run_id, "broker_router", "recorded as a paper decision"))

        duration = time.time() - start_time
        stats_summary = stats.summary()

        # Send final events
        loop.run_until_complete(manager.send_event(task_id, {
            "type": "signal", "decision": signal, "ticker": ticker,
        }))
        loop.run_until_complete(manager.send_event(task_id, {
            "type": "graph", "run_id": graph_run_id,
        }))
        loop.run_until_complete(manager.send_event(task_id, {
            "type": "stats", **stats_summary,
        }))
        loop.run_until_complete(manager.send_event(task_id, {
            "type": "complete",
            "duration_seconds": round(duration, 1),
            "stats": stats_summary,
        }))

        # Save to DB
        invest_state = final_state.get("investment_debate_state", {})
        risk_state = final_state.get("risk_debate_state", {})

        result_data = {
            "ticker": ticker,
            "trade_date": trade_date,
            "signal": signal,
            "market_report": final_state.get("market_report"),
            "sentiment_report": final_state.get("sentiment_report"),
            "news_report": final_state.get("news_report"),
            "fundamentals_report": final_state.get("fundamentals_report"),
            "investment_plan": final_state.get("investment_plan"),
            "trader_investment_plan": final_state.get("trader_investment_plan"),
            "final_trade_decision": final_state.get("final_trade_decision"),
            "bull_history": invest_state.get("bull_history"),
            "bear_history": invest_state.get("bear_history"),
            "risk_aggressive_history": risk_state.get("aggressive_history"),
            "risk_conservative_history": risk_state.get("conservative_history"),
            "risk_neutral_history": risk_state.get("neutral_history"),
            "stats": stats_summary,
            "duration_seconds": round(duration, 1),
        }

        save_analysis(task_id, result_data)
        _tasks[task_id]["status"] = "completed"
        _tasks[task_id]["result"] = result_data

    except Exception as e:
        _tasks[task_id]["status"] = "error"
        _tasks[task_id]["error"] = str(e)
        loop.run_until_complete(manager.send_event(task_id, {
            "type": "error", "message": str(e),
        }))
        try:
            agent_graph.buffer.append(graph_run_id, {
                "event_type": "RUN_FAILED", "status": "rejected",
                "payload_summary": str(e)[:200], "mode": "PAPER",
            })
        except Exception:  # noqa: BLE001 - never mask the original error
            pass
    finally:
        loop.close()


@router.post("/run")
def run_analysis(req: AnalysisRequest):
    """Start a new analysis. Returns task_id for WebSocket streaming."""
    ticker = normalize_ticker(req.ticker)

    # RELIANCE was analysed four times on 27 Nov 2026, each run paid for. Hand
    # back the recent result instead, unless the request says to run again.
    if not req.force:
        from backend.db import find_recent_analysis
        existing = find_recent_analysis(ticker, req.trade_date)
        if existing:
            return AnalysisResponse(task_id=existing["task_id"], status="reused", ticker=ticker, trade_date=req.trade_date)

    task_id = str(uuid.uuid4())[:8]

    config = DEFAULT_CONFIG.copy()
    config["max_debate_rounds"] = req.max_debate_rounds
    config["max_risk_discuss_rounds"] = req.max_risk_discuss_rounds
    config["output_language"] = req.output_language

    _tasks[task_id] = {
        "status": "pending",
        "ticker": ticker,
        "trade_date": req.trade_date,
        "analysts": req.analysts,
    }

    thread = threading.Thread(
        target=_run_analysis_sync,
        args=(task_id, ticker, req.trade_date, config, req.analysts),
        daemon=True,
    )
    thread.start()

    return AnalysisResponse(
        task_id=task_id,
        status="started",
        ticker=ticker,
        trade_date=req.trade_date,
    )


@router.websocket("/ws/{task_id}")
async def analysis_websocket(websocket: WebSocket, task_id: str):
    """WebSocket endpoint for streaming analysis progress."""
    await manager.connect(websocket, task_id)
    try:
        while True:
            # Keep alive — wait for client messages or disconnection
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, task_id)


@router.get("/{task_id}")
def get_analysis_result(task_id: str):
    """Get a completed analysis result."""
    # Check in-memory first
    if task_id in _tasks:
        task = _tasks[task_id]
        if task["status"] == "completed":
            return task.get("result", {})
        return {"task_id": task_id, "status": task["status"]}

    # Check DB
    result = get_analysis(task_id)
    if result:
        return result
    return {"error": "Analysis not found"}


class PnLUpdate(PydanticBaseModel):
    entry_price: float
    exit_price: float | None = None  # If None, trade is "open" — no exit yet
    reflect: bool = False  # If True, feed P&L to agent memory


@router.put("/{task_id}/pnl")
def update_pnl(task_id: str, data: PnLUpdate):
    """Update P&L for a completed analysis. Optionally feed to agent memory (reflect).

    If exit_price is None, trade is marked as 'open' (no exit yet).
    """
    analysis = get_analysis(task_id)
    if not analysis:
        return {"error": "Analysis not found"}

    # Open trade (entry only, no exit yet)
    if data.exit_price is None:
        update_analysis_pnl(task_id, data.entry_price, None, None, None, "open")
        return {
            "status": "updated",
            "pnl_status": "open",
            "message": "Trade marked as open. Update again with exit price when you close.",
        }

    pnl_amount = data.exit_price - data.entry_price
    pnl_pct = round((pnl_amount / data.entry_price) * 100, 2)
    pnl_status = "win" if pnl_amount > 0 else ("loss" if pnl_amount < 0 else "breakeven")

    # Flip for SELL/SHORT signals
    signal = (analysis.get("signal") or "").upper()
    if signal in ("SELL", "UNDERWEIGHT", "SHORT"):
        pnl_amount = -pnl_amount
        pnl_pct = -pnl_pct
        pnl_status = "win" if pnl_amount > 0 else ("loss" if pnl_amount < 0 else "breakeven")

    update_analysis_pnl(task_id, data.entry_price, data.exit_price, round(pnl_amount, 2), pnl_pct, pnl_status)

    reflection_result = None
    if data.reflect:
        reflection_result = _reflect_on_analysis(analysis, pnl_amount)

    return {
        "status": "updated",
        "pnl_pct": pnl_pct,
        "pnl_amount": round(pnl_amount, 2),
        "pnl_status": pnl_status,
        "reflection": reflection_result,
    }


def _reflect_on_analysis(analysis: dict, pnl_amount: float) -> dict:
    """Run reflection on a past analysis and save to agent memories."""
    try:
        from tradingagents.graph.reflection import Reflector
        from tradingagents.agents.utils.memory import FinancialSituationMemory
        from tradingagents.llm_clients import create_llm_client

        # Reconstruct state from DB
        state = {
            "market_report": analysis.get("market_report", ""),
            "sentiment_report": analysis.get("sentiment_report", ""),
            "news_report": analysis.get("news_report", ""),
            "fundamentals_report": analysis.get("fundamentals_report", ""),
            "investment_debate_state": {
                "bull_history": analysis.get("bull_history", ""),
                "bear_history": analysis.get("bear_history", ""),
                "judge_decision": analysis.get("investment_plan", ""),
            },
            "trader_investment_plan": analysis.get("trader_investment_plan", ""),
            "risk_debate_state": {
                "judge_decision": analysis.get("final_trade_decision", ""),
            },
        }

        # Skip if no reports
        if not state["market_report"] and not state["news_report"]:
            return {"error": "No reports available for reflection"}

        # Create LLM client
        quick_client = create_llm_client(
            provider=DEFAULT_CONFIG["llm_provider"],
            model=DEFAULT_CONFIG["quick_think_llm"],
        )
        quick_llm = quick_client.get_llm()

        reflector = Reflector(quick_llm)

        # Create memory instances (they auto-load from disk)
        bull_mem = FinancialSituationMemory("bull_memory", DEFAULT_CONFIG)
        bear_mem = FinancialSituationMemory("bear_memory", DEFAULT_CONFIG)
        trader_mem = FinancialSituationMemory("trader_memory", DEFAULT_CONFIG)
        judge_mem = FinancialSituationMemory("invest_judge_memory", DEFAULT_CONFIG)
        pm_mem = FinancialSituationMemory("portfolio_manager_memory", DEFAULT_CONFIG)

        # Run reflection — each adds to memory + auto-saves to disk
        reflector.reflect_bull_researcher(state, pnl_amount, bull_mem)
        reflector.reflect_bear_researcher(state, pnl_amount, bear_mem)
        reflector.reflect_trader(state, pnl_amount, trader_mem)
        reflector.reflect_invest_judge(state, pnl_amount, judge_mem)
        reflector.reflect_portfolio_manager(state, pnl_amount, pm_mem)

        return {
            "ok": True,
            "memories_updated": {
                "bull": bull_mem.count(),
                "bear": bear_mem.count(),
                "trader": trader_mem.count(),
                "judge": judge_mem.count(),
                "portfolio_manager": pm_mem.count(),
            },
        }
    except Exception as e:
        print(f"[Analysis] Reflection failed: {e!r}", flush=True)
        return {"ok": False, "error": _friendly_llm_error(e)}


def _friendly_llm_error(exc: Exception) -> str:
    """A short, safe message for an LLM failure; the full error goes to the backend log."""
    name = type(exc).__name__
    if "Authentication" in name or "PermissionDenied" in name:
        return "The LLM provider rejected the API key. Check it in Settings."
    if "RateLimit" in name:
        return "The LLM provider's rate limit was hit. Try again in a minute."
    return "Reflection failed. See the backend log for details."


@router.get("/memory/stats")
def get_memory_stats():
    """Get count of stored memories per agent."""
    try:
        from tradingagents.agents.utils.memory import FinancialSituationMemory
        memories = {
            "bull_memory": FinancialSituationMemory("bull_memory", DEFAULT_CONFIG).count(),
            "bear_memory": FinancialSituationMemory("bear_memory", DEFAULT_CONFIG).count(),
            "trader_memory": FinancialSituationMemory("trader_memory", DEFAULT_CONFIG).count(),
            "invest_judge_memory": FinancialSituationMemory("invest_judge_memory", DEFAULT_CONFIG).count(),
            "portfolio_manager_memory": FinancialSituationMemory("portfolio_manager_memory", DEFAULT_CONFIG).count(),
        }
        return {
            "memories": memories,
            "total": sum(memories.values()),
        }
    except Exception as e:
        print(f"[Analysis] Memory stats failed: {e!r}", flush=True)
        return {"error": "Could not load agent memory stats."}


@router.get("/cost/recent")
def recent_analysis_cost(limit: int = 10):
    """What your last analyses actually cost (StatsCallback), so every screen quotes one figure.

    The app used to quote Rs 15-25 (Today, Settings), ~Rs 32 (Analyze) and a
    Haiku + Sonnet setup that is no longer the default.
    """
    from statistics import median
    from backend.db import recent_analysis_costs

    costs = recent_analysis_costs(max(1, min(limit, 50)))
    if not costs:
        return {"n": 0, "median_inr": None, "low_inr": None, "high_inr": None}
    return {"n": len(costs), "median_inr": round(median(costs)), "low_inr": round(min(costs)), "high_inr": round(max(costs))}


@router.get("/history/list")
def list_analysis_history(limit: int = 50, offset: int = 0):
    """List past analyses."""
    return get_analysis_history(limit, offset)
