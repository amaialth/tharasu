"""Live node: Upstox quotes in, Reactor watching the open paper trades. Paper only, no execution client.

Run:  nautilus/.venv-naut/bin/python -m india_nt.run_live      (from the nautilus/ folder)
"""

from nautilus_trader.config import ImportableStrategyConfig, LoggingConfig, TradingNodeConfig
from nautilus_trader.live.node import TradingNode

from india_nt.data import UPSTOX, UpstoxDataClientConfig, UpstoxLiveDataClientFactory


def build() -> TradingNode:
    config = TradingNodeConfig(
        trader_id="IND-PAPER-001",
        logging=LoggingConfig(log_level="INFO", use_pyo3=False),
        data_clients={UPSTOX: UpstoxDataClientConfig(symbols=())},       # empty = every NSE equity is loadable
        exec_clients={},                                                  # NO execution client: nothing can trade
        strategies=[ImportableStrategyConfig(
            strategy_path="india_nt.reactor:Reactor", config_path="india_nt.reactor:ReactorConfig",
            config={"refresh_seconds": 60})],
    )
    node = TradingNode(config=config)
    node.add_data_client_factory(UPSTOX, UpstoxLiveDataClientFactory)
    node.build()
    return node


if __name__ == "__main__":
    node = build()
    try:
        node.run()
    finally:
        node.dispose()
