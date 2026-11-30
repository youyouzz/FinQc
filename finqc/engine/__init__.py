"""The only gateway from FinQc to the TradeMaster backtest engine.

Everything else in `finqc` imports engine types from here (or from `finqc.engine.*`), never from
`trademaster` directly, so swapping or upgrading the engine touches this package alone.
"""

from trademaster.backtest import BacktestDay, Policy, Snapshot, backtest

__all__ = ["BacktestDay", "Policy", "Snapshot", "backtest"]
