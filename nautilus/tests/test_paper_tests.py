"""StocksInPlay and OptionsNoise in Nautilus's BacktestEngine with synthetic quotes and history set by hand."""
import importlib
from datetime import datetime

from nautilus_trader.model.data import CustomData
from nautilus_trader.model.identifiers import ClientId

from test_eq_opt import (BacktestEngine, BacktestEngineConfig, Decimal, DAY, Equity, INR, AccountType, InstrumentId, LoggingConfig, Money,
                         NFO, NOW_MS, NSE, OmsType, Price, Quantity, Symbol, env, ist, load_index_futures, load_index_options, q, sql)  # noqa: F401
from india_nt import volume


def test_live_node_loads_only_the_main_index_options_strategy(monkeypatch):
    import india_nt.run_live as live

    class Node:
        def __init__(self, config):
            self.config = config

        def add_data_client_factory(self, *_args):
            pass

        def add_exec_client_factory(self, *_args):
            pass

        def build(self):
            pass

    monkeypatch.setattr(live, "TradingNode", Node)
    monkeypatch.setattr(live, "feed_provider", lambda: "upstox")   # no app database on a CI runner
    node = live.build()
    options = [s.strategy_path for s in node.config.strategies if "opt_" in s.strategy_path]
    assert options == ["india_nt.opt_orb:IndexOptionsORB", "india_nt.opt_orb:IndexOptionsORB"]


def engine(venue):
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=venue, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    return eng


def stock(sym):
    return Equity(instrument_id=InstrumentId(Symbol(sym), NSE), raw_symbol=Symbol(sym), currency=INR, price_precision=2,
                  price_increment=Price(0.05, 2), lot_size=Quantity.from_int(1), ts_event=0, ts_init=0)


def sip_run(path, first_volumes, after):
    import india_nt.eq_sip as sip
    importlib.reload(sip)
    sip.px.DEFAULTS["sip_enabled"] = "1"  # Research test explicitly opts into the disabled-by-default rule.
    eng = engine(NSE)
    insts, ticks, vols = {}, [], []
    for sym, vol in first_volumes.items():
        insts[sym] = stock(sym)
        eng.add_instrument(insts[sym])
        i = insts[sym].id
        ticks += [q(i, "09:15", 99.95, 100.05), q(i, "09:18", 101.95, 102.05), q(i, "09:19", 100.95, 101.05)]
        vols.append(CustomData(volume.DATA_TYPE, volume.VolumeUpdate(i, vol, int((ist("09:19").timestamp() + 30) * 1e9))))
        ticks += [q(i, h, b, a) for h, b, a in after]
    eng.add_data(sorted(ticks, key=lambda t: t.ts_init))
    eng.add_data(sorted(vols, key=lambda d: d.ts_init), client_id=ClientId("VOL"))

    class Loaded(sip.StocksInPlay):
        def on_start(self):
            super().on_start()
            self.base = {sym: (1000.0, 4.0) for sym in first_volumes}

    Loaded.__name__ = "StocksInPlay"
    eng.add_strategy(Loaded(sip.StocksInPlayConfig(symbols=tuple(first_volumes), force_market_hours=False, order_id_tag="SIP")))
    eng.run()
    eng.dispose()
    return sql(path, "SELECT underlying, side, units, stop, reason, pnl, strategy, status FROM eq_intraday_trades ORDER BY underlying")


def test_stocks_in_play_is_disabled_by_default():
    import india_nt.eq_sip as sip
    importlib.reload(sip)
    assert sip.px.DEFAULTS["sip_enabled"] == "0"


def test_only_the_top_three_by_opening_volume_trade_and_hold_to_close(env):
    *_, path = env
    got = sip_run(path, {"AAA": 9000, "BBB": 8000, "CCC": 7000, "DDD": 6000, "EEE": 2000},
                  [("09:25", 102.45, 102.55), ("11:00", 105.0, 105.1), ("15:16", 106.0, 106.1)])
    assert [r[0] for r in got] == ["AAA", "BBB", "CCC"], got
    for _s, side, units, stop, why, pnl, strategy, status in got:
        assert side == "LONG" and why == "squareoff" and status == "closed" and pnl > 0 and "StocksInPlay" in strategy
        assert units == 500 and abs(stop - 100.55) < 0.01          # Rs 1,000 / (half of ATR 4), stop 2 below the entry price


def test_stop_is_half_the_daily_range_and_quiet_stocks_are_ignored(env):
    *_, path = env
    got = sip_run(path, {"AAA": 9000, "BBB": 2900}, [("09:25", 102.45, 102.55), ("11:00", 100.0, 100.1)])
    assert len(got) == 1 and got[0][0] == "AAA" and got[0][4] == "stop" and got[0][5] < 0, got


def noise_run(fut_quotes, option_points, sigma=0.002):
    import india_nt.opt_noise as on
    importlib.reload(on)
    on.px.DEFAULTS["noise_enabled"] = "1"  # Research test explicitly opts into the disabled-by-default rule.
    fc, _k, _l = load_index_futures(("NIFTY",), months=1, now_ms=NOW_MS)["NIFTY29DEC26"]
    opts = load_index_options(26000.0, "NIFTY", expiries=1, width=300, min_days=2, now_ms=NOW_MS)
    eng = engine(NFO)
    eng.add_instrument(fc)
    for oc, _k, _l in opts.values():
        eng.add_instrument(oc)
    data = [q(fc.id, h, p - 0.5, p + 0.5) for h, p in fut_quotes]
    for oc, _k, _l in opts.values():
        data += [q(oc.id, h, b, a, 1) for h, b, a in option_points]
    eng.add_data(sorted(data, key=lambda t: t.ts_init))

    class Loaded(on.OptionsNoise):
        def on_start(self):
            super().on_start()
            self.prev_close = 26000.0
            self.sigma = {f"{t:%H:%M}": sigma for t in on.CHECKS}

    Loaded.__name__ = "OptionsNoise"
    eng.add_strategy(Loaded(on.OptionsNoiseConfig(underlying="NIFTY", order_id_tag="NOISE")))
    eng.run()
    eng.dispose()


def test_noise_buys_outside_the_band_and_sells_back_inside(env, monkeypatch):
    px, fs, eq, op, path = env
    sent = []
    monkeypatch.setattr(op.xr, "send", lambda *a, **k: sent.append(a))
    noise_run([("09:15", 26000), ("10:00", 26100), ("10:30", 26110), ("11:00", 26010), ("12:00", 25900), ("15:00", 25890)],
              [("09:15", 100, 101), ("10:00", 100, 101), ("10:30", 120, 121), ("11:00", 110, 111), ("12:00", 90, 91),
               ("15:16", 130, 131)])
    got = sql(path, "SELECT instrument, reason, status, pnl, strategy, setup FROM opt_paper_trades ORDER BY id")
    assert len(got) == 2, got
    assert got[0][0].endswith("CE.NFO") and got[0][1] == "back inside the band" and "OptionsNoise" in got[0][4]
    assert got[1][0].endswith("PE.NFO") and got[1][1] == "squareoff" and got[1][3] > 0 and "usual range" in got[1][5]
    assert sent == []


def test_noise_stays_out_inside_the_band(env):
    px, fs, eq, op, path = env
    noise_run([("09:15", 26000), ("10:00", 26010), ("14:30", 25990)], [("10:00", 100, 101)])
    fs.ensure()
    assert sql(path, "SELECT COUNT(*) FROM opt_paper_trades")[0][0] == 0


def test_history_maths():
    from india_nt.eq_sip import baseline
    from india_nt.opt_noise import sigmas
    rows = [(f"2026-11-{d:02d}T{t}:00+05:30", 100.0, 102.0, 99.0, 101.0, 500.0) for d in range(1, 17) for t in ("09:15", "09:30")]
    assert baseline(rows) == (500.0, 3.0) and abs(sigmas(rows)["09:30"] - 0.01) < 1e-9
    assert baseline(rows[:20]) is None and sigmas(rows[:20]) == {}


def test_bank_nifty_copies_have_their_own_premium_limit(env):
    """A Rs 24,000 Bank Nifty premium is above the Nifty limit and inside Bank Nifty's."""
    import india_nt.opt_noise as on
    import india_nt.opt_or30 as or30
    importlib.reload(on)
    importlib.reload(or30)
    for cls, cfg in ((or30.OptionsOR30, or30.IndexOptionsORBConfig), (on.OptionsNoise, on.OptionsNoiseConfig)):
        assert cls(cfg(underlying="NIFTY"))._cfg()["max_prem"] == 15000
        assert cls(cfg(underlying="BANKNIFTY"))._cfg()["max_prem"] == 30000
