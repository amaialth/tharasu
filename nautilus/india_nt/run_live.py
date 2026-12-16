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


if __name__ == "__main__":
    node = build()
    try:
        node.run()
    finally:
        node.dispose()
