"""Live node: Upstox quotes in; Reactor (equity stop/target alerts) and IndexFutORB (index futures, simulated fills).
Paper only: the only execution client is Nautilus's sandbox venue.

Run:  nautilus/.venv-naut/bin/python -m india_nt.run_live      (from the nautilus/ folder)
"""

from nautilus_trader.adapters.sandbox.config import SandboxExecutionClientConfig
from nautilus_trader.adapters.sandbox.factory import SandboxLiveExecClientFactory
from nautilus_trader.config import ImportableActorConfig, ImportableStrategyConfig, LoggingConfig, TradingNodeConfig
from nautilus_trader.live.node import TradingNode

from india_nt.data import (GROWW, KITE, UPSTOX, GrowwLiveDataClientFactory, KiteLiveDataClientFactory, UpstoxDataClientConfig,
                           UpstoxLiveDataClientFactory, feed_provider)


def build() -> TradingNode:
    provider = feed_provider()                                           # 'upstox' (default), 'kite' or 'groww'
    config = TradingNodeConfig(
        trader_id="IND-PAPER-001",
        logging=LoggingConfig(log_level="INFO", use_pyo3=False),
        data_clients={{"kite": KITE, "groww": GROWW}.get(provider, UPSTOX): UpstoxDataClientConfig(symbols=())},   # empty = every NSE equity is loadable
        # Only a SANDBOX venue for index futures (simulated fills on live quotes). Equities have no execution client.
        exec_clients={
            "NFO": SandboxExecutionClientConfig(venue="NFO", starting_balances=["1000000 INR"], base_currency="INR", oms_type="NETTING", account_type="MARGIN"),
            "NSE": SandboxExecutionClientConfig(venue="NSE", starting_balances=["1000000 INR"], base_currency="INR", oms_type="NETTING", account_type="MARGIN"),
        },
        actors=[ImportableActorConfig(actor_path="india_nt.status:Monitor", config_path="india_nt.status:MonitorConfig", config={})],
        strategies=[
            ImportableStrategyConfig(strategy_path="india_nt.reactor:Reactor", config_path="india_nt.reactor:ReactorConfig",
                                     config={"refresh_seconds": 60}),
            ImportableStrategyConfig(strategy_path="india_nt.fno_orb:IndexFutORB", config_path="india_nt.fno_orb:IndexFutORBConfig",
                                     config={"order_id_tag": "ORB", "preload_daily": True}),
            ImportableStrategyConfig(strategy_path="india_nt.eq_orb:EquityIntradayORB", config_path="india_nt.eq_orb:EquityIntradayORBConfig",
                                     config={"order_id_tag": "EQ", "preload_daily": True}),
            # Off until switched on in Paper > Intraday (gap_enabled, trend_enabled, vwap_enabled). Same stocks and book as EQ: one strategy per stock.
            ImportableStrategyConfig(strategy_path="india_nt.extra_strategies:GapStrategy", config_path="india_nt.extra_strategies:GapStrategyConfig",
                                     config={"order_id_tag": "GAP", "preload_daily": True}),
            ImportableStrategyConfig(strategy_path="india_nt.extra_strategies:TrendCrossStrategy", config_path="india_nt.extra_strategies:TrendCrossStrategyConfig",
                                     config={"order_id_tag": "TRD"}),
            ImportableStrategyConfig(strategy_path="india_nt.extra_strategies:VwapPullbackStrategy", config_path="india_nt.extra_strategies:VwapPullbackStrategyConfig",
                                     config={"order_id_tag": "VWP"}),
            ImportableStrategyConfig(strategy_path="india_nt.opt_orb:IndexOptionsORB", config_path="india_nt.opt_orb:IndexOptionsORBConfig",
                                     config={"order_id_tag": "OPT"}),
            # Bank Nifty options: same rules, its own opening range and one trade a day; monthly expiries only
            ImportableStrategyConfig(strategy_path="india_nt.opt_orb:IndexOptionsORB", config_path="india_nt.opt_orb:IndexOptionsORBConfig",
                                     config={"order_id_tag": "OPTB", "underlying": "BANKNIFTY"}),
            # Paper test beside OPT: 30-minute range, held to 15:15, never sent to a broker
            ImportableStrategyConfig(strategy_path="india_nt.opt_or30:OptionsOR30", config_path="india_nt.opt_orb:IndexOptionsORBConfig",
                                     config={"order_id_tag": "OPT30"}),
            ImportableStrategyConfig(strategy_path="india_nt.opt_or30:OptionsOR30", config_path="india_nt.opt_orb:IndexOptionsORBConfig",
                                     config={"order_id_tag": "OPT30B", "underlying": "BANKNIFTY"}),
            # Paper tests, never sent to a broker: momentum outside the usual range (options) and the stock volume breakout
            ImportableStrategyConfig(strategy_path="india_nt.opt_noise:OptionsNoise", config_path="india_nt.opt_noise:OptionsNoiseConfig",
                                     config={"order_id_tag": "NOISE", "preload_daily": True}),
            ImportableStrategyConfig(strategy_path="india_nt.opt_noise:OptionsNoise", config_path="india_nt.opt_noise:OptionsNoiseConfig",
                                     config={"order_id_tag": "NOISEB", "preload_daily": True, "underlying": "BANKNIFTY"}),
            ImportableStrategyConfig(strategy_path="india_nt.eq_sip:StocksInPlay", config_path="india_nt.eq_sip:StocksInPlayConfig",
                                     config={"order_id_tag": "SIP", "preload_daily": True}),
            # Hedges (india_nt/hedge.py): off until switched on in Paper > Intraday (hedge_mkt_enabled, hedge_opt_enabled). Paper only.
            ImportableStrategyConfig(strategy_path="india_nt.hedge:MarketHedge", config_path="india_nt.hedge:MarketHedgeConfig",
                                     config={"order_id_tag": "HDG"}),
            ImportableStrategyConfig(strategy_path="india_nt.hedge:OptionProtect", config_path="india_nt.hedge:OptionProtectConfig",
                                     config={"order_id_tag": "PROT"}),
        ],
    )
    node = TradingNode(config=config)
    if provider == "kite":
        node.add_data_client_factory(KITE, KiteLiveDataClientFactory)
    elif provider == "groww":
        node.add_data_client_factory(GROWW, GrowwLiveDataClientFactory)
    else:
        node.add_data_client_factory(UPSTOX, UpstoxLiveDataClientFactory)
    node.add_exec_client_factory("NFO", SandboxLiveExecClientFactory)
    node.add_exec_client_factory("NSE", SandboxLiveExecClientFactory)
    node.build()
    return node


LOCK_PATH = __import__("pathlib").Path("~/.tradingagents/node.lock").expanduser()


def single_instance(path=None):
    """Hold an exclusive lock for this node's lifetime, or exit if another node already holds it.

    A second node would open a second broker stream: Upstox allows 2 feed connections per account and Kite 3 per API
    key, and refuses the rest (Upstox's 403). The lock is released by the OS when the process ends, even on a crash.
    """
    import fcntl
    import os
    import sys

    path = path or LOCK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.seek(0)
        other = handle.read().strip() or "?"
        print(f"Another trading node is already running (pid {other}). Stop it first: a second one would open a second "
              f"broker connection, which Upstox and Kite refuse.", file=sys.stderr)
        sys.exit(3)
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


if __name__ == "__main__":
    _lock = single_instance()
    node = build()
    try:                                  # live mode: compare Kite's positions with the app's every minute (backend/execution/live.py)
        import sys as _sys
        _sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))     # repo root
        from backend.execution import live as _live
        _live.start_position_checks()
    except Exception as exc:              # noqa: BLE001 - paper trading doesn't need it
        print(f"position check not started: {type(exc).__name__}: {exc}")
    try:
        node.run()
    finally:
        node.dispose()
