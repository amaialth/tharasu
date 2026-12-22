"""Agent skills, prompts and deterministic risk rules — the command centre's static side.

Everything the Mission Control dashboard shows about *what an agent is* lives
here rather than in the frontend: the skill each node loads, the prompt it runs
under, and the guardrails that are scripts rather than opinions.

Two honesty rules govern this file:

* A prompt shown is a prompt that is actually used. Where the app does not run
  an agent's own prompt (the paper runner is deterministic), the entry says so
  in ``runtime`` instead of inventing instructions the model never saw.
* Where a value is configurable, the displayed value is read from the module
  that enforces it, so the dashboard cannot drift from the behaviour.
"""

from __future__ import annotations

from typing import Any

# Where each node's instructions live and how it actually runs.
# runtime:
#   "orchestrator"  a node of the langgraph multi-agent pipeline (LLM)
#   "module"        a deterministic Python stage; "skill" names what it reads
SKILLS: dict[str, dict[str, Any]] = {
    "market_data": {
        "runtime": "module",
        "skill": "yfinance daily + 1-minute bars",
        "prompt": (
            "Fetch OHLCV for the configured universe from Yahoo Finance.\n"
            "Daily bars for signals, 1-minute bars for the live price column.\n"
            "Cache under ~/.tradingagents/cache; never assume a bare NSE ticker\n"
            "resolves — append .NS explicitly."
        ),
        "outputs": ["close", "high", "low", "volume", "current_price_time"],
    },
    "indicators": {
        "runtime": "module",
        "skill": "backend/recommender.py — weighted signal rules",
        "prompt": (
            "From 1 year of daily bars compute: gaps, volume-confirmed breakouts,\n"
            "support/resistance proximity, RSI(14), EMA(9)/EMA(21) crossovers,\n"
            "RSI-confirmed crossovers, 50/200 SMA trend, volume spikes, 5-year\n"
            "monthly seasonality, and the Alpha101 cross-sectional factors.\n"
            "Each rule returns direction, weight and the numbers it used."
        ),
        "outputs": ["signals[]", "score", "bullish_signal_count", "bearish_signal_count"],
    },
    "risk_guardrail": {
        "runtime": "module",
        "skill": "risk_shield — deterministic, no model call",
        "prompt": (
            "Evaluate the hard limits before anything leaves the system.\n"
            "A rejection is final for the run: no LLM opinion can override it."
        ),
        "outputs": ["approved", "verdicts[]"],
    },
    "broker_router": {
        "runtime": "module",
        "skill": "paper / live router",
        "prompt": (
            "Route an approved decision. This app has no live execution path:\n"
            "PAPER records a paper trade row and sends nothing to a broker.\n"
            "A LIVE label is never displayed, because it can never be true."
        ),
        "outputs": ["mode", "trade_id"],
    },
    "market_analyst": {
        "runtime": "orchestrator",
        "skill": "market_analyst.md",
        "prompt": (
            "You are the Market Analyst. Read the price and technical report for\n"
            "{ticker} and write a concise analysis of trend, momentum, support and\n"
            "resistance, and the levels that would invalidate the view.\n"
            "Call out what the data does NOT show (no intraday data, no order book)."
        ),
        "outputs": ["market_report"],
    },
    "social_analyst": {
        "runtime": "orchestrator",
        "skill": "social_media_analyst.md",
        "prompt": (
            "You are the Social Analyst. Summarise retail sentiment for {ticker}\n"
            "from the available sources, and mark every claim with its timestamp.\n"
            "Do not treat sentiment as evidence of direction."
        ),
        "outputs": ["sentiment_report"],
    },
    "news_analyst": {
        "runtime": "orchestrator",
        "skill": "news_analyst.md",
        "prompt": (
            "You are the News Analyst. Report company and macro news that bear on\n"
            "{ticker} over the next 10 days: results, filings, regulatory action,\n"
            "RBI/SEBI events. Separate confirmed facts from speculation."
        ),
        "outputs": ["news_report"],
    },
    "fundamentals_analyst": {
        "runtime": "orchestrator",
        "skill": "fundamentals_analyst.md",
        "prompt": (
            "You are the Fundamentals Analyst. Assess valuation, leverage, margins\n"
            "and cash generation for {ticker} against its sector, and state which\n"
            "figures are stale and from which period."
        ),
        "outputs": ["fundamentals_report"],
    },
    "bull_researcher": {
        "runtime": "orchestrator",
        "skill": "bull_researcher.md",
        "prompt": (
            "You are the Bull Researcher. Build the strongest evidence-based case\n"
            "FOR {ticker}: catalysts, positioning, asymmetry. Cite the analyst\n"
            "reports. Where the bear is right, concede it."
        ),
        "outputs": ["investment_debate_state.bull_history"],
    },
    "bear_researcher": {
        "runtime": "orchestrator",
        "skill": "bear_researcher.md",
        "prompt": (
            "You are the Bear Researcher. Build the strongest evidence-based case\n"
            "AGAINST {ticker}: overhead supply, deteriorating fundamentals, event\n"
            "risk. Do not manufacture pessimism; concede what the bull gets right."
        ),
        "outputs": ["investment_debate_state.bear_history"],
    },
    "research_manager": {
        "runtime": "orchestrator",
        "skill": "research_manager.md",
        "prompt": (
            "You are the Research Manager. Judge the debate and return a plan:\n"
            "recommendation, rationale, and the specific evidence that would flip\n"
            "it. This is a recommendation, not an order."
        ),
        "outputs": ["investment_plan"],
    },
    "trader_decider": {
        "runtime": "orchestrator",
        "skill": "trader.md",
        "prompt": (
            "You are the Trader. Turn the research plan for {ticker} into a dated\n"
            "trade decision with entry, invalidation and horizon. Long-only: a\n"
            "SELL means 'do not buy or exit', never a short."
        ),
        "outputs": ["trader_investment_plan"],
    },
    "aggressive_analyst": {
        "runtime": "orchestrator",
        "skill": "aggressive_debator.md",
        "prompt": (
            "You are the Aggressive Risk Analyst. Argue for the larger position\n"
            "and say what return justifies that risk. Quantify it."
        ),
        "outputs": ["risk_debate_state.aggressive_history"],
    },
    "neutral_analyst": {
        "runtime": "orchestrator",
        "skill": "neutral_debator.md",
        "prompt": (
            "You are the Neutral Risk Analyst. Weigh the aggressive and\n"
            "conservative cases and recommend a balanced size."
        ),
        "outputs": ["risk_debate_state.neutral_history"],
    },
    "conservative_analyst": {
        "runtime": "orchestrator",
        "skill": "conservative_debator.md",
        "prompt": (
            "You are the Conservative Risk Analyst. Argue for the smaller position\n"
            "or none, and name the loss the account would survive badly."
        ),
        "outputs": ["risk_debate_state.conservative_history"],
    },
    "portfolio_manager": {
        "runtime": "orchestrator",
        "skill": "portfolio_manager.md",
        "prompt": (
            "You are the Portfolio Manager. Make the final call for {ticker} as a\n"
            "structured signal (BUY / HOLD / SELL) with the confidence and the\n"
            "reasoning a reader could audit."
        ),
        "outputs": ["final_trade_decision"],
    },
}

# Orders of magnitude for the context each LLM node receives. These are sizes,
# not prompts, so they are safe to show and are marked as estimates.
CONTEXT_TOKENS_EST = 3200


def risk_rules() -> list[dict[str, Any]]:
    """The deterministic checks, with the limit read from the module enforcing it."""
    from backend.paper_runner import DEFAULT_MAX_TRADES, MIN_ALIGNED

    rules: list[dict[str, Any]] = [
        {
            "id": "aligned_signals",
            "label": "Aligned signal minimum",
            "limit": f">= {MIN_ALIGNED} aligned signals",
            "source": "backend/paper_runner.py:MIN_ALIGNED",
            "enforced": True,
        },
        {
            "id": "trade_cap",
            "label": "Max new trades per run",
            "limit": f"{DEFAULT_MAX_TRADES} trades",
            "source": "backend/paper_runner.py:DEFAULT_MAX_TRADES",
            "enforced": True,
        },
        {
            "id": "duplicate_position",
            "label": "No duplicate open position",
            "limit": "one open trade per ticker",
            "source": "backend/paper_runner.py:_already_open",
            "enforced": True,
        },
        {
            "id": "long_only",
            "label": "Stock book is long-only",
            "limit": "a SELL pick is never shorted in the swing stock book",
            "source": "backend/routers/analysis.py, backend/paper_rules.py:allow_short",
            "enforced": True,
        },
        {
            "id": "one_share_cap",
            "label": "Per-share price cap",
            "limit": "skip a stock when one share costs over Rs 20,000",
            "source": "backend/paper_rules.py:max_one_share_inr",
            "enforced": True,
        },
        # The intraday node (Nautilus, sandbox venues) has rules of its own. It
        # does short futures and stocks, so "long-only" alone overstated things.
        {
            "id": "intraday_loss_cap",
            "label": "Intraday daily loss cap",
            "limit": "each intraday book stops opening trades after its daily loss cap",
            "source": "nautilus/india_nt/orb_base.py, opt_orb.py (fno/eq/opt_daily_loss_cap)",
            "enforced": True,
        },
        {
            "id": "intraday_hours",
            "label": "Intraday hours",
            "limit": "entries 09:30 to 14:30 IST, everything squared off at 15:15 IST",
            "source": "nautilus/india_nt/orb_base.py:SQUARE_OFF",
            "enforced": True,
        },
        {
            "id": "intraday_exits",
            "label": "Intraday exits",
            "limit": "winners: stop to break-even at +1R, then trails; target extends on strong moves. Losers: scratch on recovery, 60-minute time stop",
            "source": "backend/exit_manager.py (exit_* settings)",
            "enforced": True,
        },
        {
            "id": "no_live_orders",
            "label": "No live broker orders from the agents",
            "limit": "AI analyses and swing trades are paper only. Only the intraday books can go live, when a person arms them for the day",
            "source": "backend/execution/ (exec_mode_* settings)",
            "enforced": True,
        },
    ]

    # The sector limit is enforced by a check that runs per pick, so it is a
    # real rule. Its threshold is data-dependent (it reads the open book), so
    # the board shows the rule and its current reading rather than a fixed
    # number that would be wrong tomorrow.
    rules.append({
        "id": "sector_concentration",
        "label": "Sector concentration",
        "limit": "sector spread penalised per pick",
        "source": "backend/concentration.py",
        "enforced": True,
    })

    return rules


# Checks the requirement asks for that this app deliberately does NOT run,
# because it has no order path to protect. Listing them as "not applicable" is
# honest; drawing them as green ticks would claim a safety net that is absent.
NOT_APPLICABLE = [
    {
        "id": "daily_loss_limit",
        "label": "Daily loss limit (stock book)",
        "why": "the swing stock book has a drawdown pause instead; the intraday books have daily loss caps (above)",
    },
    {
        "id": "spread_liquidity",
        "label": "Spread / liquidity slippage",
        "why": "no order book; costs are modelled as a flat spread and a fixed fee stack",
    },
    {
        "id": "market_hours_circuit",
        "label": "Circuit breakers",
        "why": "the sandbox venues don't model circuit limits; stock-book entries use prices read after the close",
    },
]


def skill_for(node_id: str) -> dict[str, Any]:
    """Skill, prompt and outputs for a node; unmapped nodes say so plainly."""
    if node_id in SKILLS:
        return SKILLS[node_id]
    return {
        "runtime": "unknown",
        "skill": None,
        "prompt": (
            "No skill registered for this node. It fired during a run but is not\n"
            "part of the wired swarm, so this dashboard cannot show instructions\n"
            "it never loaded."
        ),
        "outputs": [],
    }
