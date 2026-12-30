# Pure S&R Trading System

A support and resistance trading workstation for MetaTrader 5, built together with an independent audit that asks one question: does the strategy have an edge?

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6)
![License](https://img.shields.io/badge/License-MIT-green)

> **Research conclusion:** the current rules have **no proven edge**. Before costs, entries perform like random entries. Keep the system in signal-only mode. This is not financial advice.

## Overview

The application watches higher-timeframe support and resistance zones. It waits for a volume rejection candle and then for a separate engulfing candle on a lower timeframe. It provides live monitoring, guarded order execution, backtesting and alerts in a local web dashboard.

The `research/` folder is as important as the application. It re-implements the strategy independently, compares both versions trade by trade and reports the outcome openly.

## Project Purpose

- Build a trading system whose live and backtest logic are identical.
- Test the strategy strictly, with costs, control groups and unseen data.
- Show how a negative result is found and reported.

## Key Features

- **One entry engine** for live signals, charts and backtests.
- **Four engines (A to D)** that isolate the effect of volume, engulfing and liquidity sweeps.
- **Signal-only by default.** Live mode must be confirmed and is lost after a restart, a disconnection or a settings change.
- **No duplicate orders:** each setup is locked in a SQLite database before its order is sent.
- **Position sizing** from the broker's own specifications, always rounded down.
- **Sealed out-of-sample test:** the newest 20 % of the data stays closed until you open it.
- **Alerts** with a separate sound for each stage.

## System Architecture

```
MetaTrader 5 ──> mt5_connector ──> market_data (completed bars only)
                                        │
          support_resistance · volume · engulfing · liquidity_sweep · conflict_resolution
                                        │
                                   entry_engine
                     ┌──────────────────┼───────────────────┐
                live_monitor     backtesting_engine     dashboard (FastAPI) ──> web/
                     │
        risk_manager ──> execution_engine ──> SQLite lock ──> MetaTrader 5
```

## Technologies Used

- Python 3.11 or newer, FastAPI, Uvicorn, NumPy and SQLite
- MetaTrader5 Python package
- JavaScript with [Lightweight Charts](https://github.com/tradingview/lightweight-charts) (Apache-2.0) and IBM Plex fonts
- pytest

## Project Structure

| Path | Purpose |
|---|---|
| `pure_sr/` | Application: engines, risk, execution, monitor and dashboard server |
| `web/` | Dashboard, with vendored libraries and their licences |
| `research/REPORT.md` | Full audit and edge investigation |
| `research/audit_reference.py` | Independent re-implementation of the strategy |
| `research/experiments/`, `research/results/` | Experiments and their outputs |
| `tests/` | Automated tests with a fake MetaTrader 5 |
| `config.example.json` | Default settings |

## Installation Requirements

- Windows 10 or 11, 64-bit
- Python 3.11 to 3.14, 64-bit
- MetaTrader 5, logged in

## Installation Instructions

```powershell
git clone https://github.com/mponjo/pure-sr-trading-system.git
cd pure-sr-trading-system
.\INSTALL.bat
```

## Configuration

Copy `config.example.json` to `config.json`, or change the settings in the dashboard.

| Section | Contents |
|---|---|
| `symbols`, `combos` | Instruments and timeframe pairs, such as `H4/M15` |
| `strategy` | Swing size, zone width, volume threshold, engine and stop mode |
| `risk` | Risk per trade, open positions, daily and weekly loss limits, spread limit |
| `backtest` | Starting balance, slippage, commission and data split |
| `port`, `mt5_path` | Dashboard port (8791) and terminal path |

## How to Run

| Launcher | Purpose |
|---|---|
| `START.bat` | Start the application and open the dashboard |
| `TEST_ENGINES.bat` | Test engines A to D on your own terminal's history |
| `EXPORT_HISTORY.bat` | Save history for offline research |
| `RUN_TESTS.bat` | Run the automated tests |

## How It Works

For a buy (a sell is the mirror image):

1. A swing low is confirmed after three later candles close. The zone extends 0.35 ATR above it and never moves.
2. A candle enters the zone with at least 1.5 × average volume, a long lower wick and a close in its upper half.
3. A different candle, within the next three, engulfs the previous body and closes back inside or above the zone.
4. No intermediate timeframe may have accepted a breakdown of the zone.
5. The stop goes below the lowest point of the setup, and the target is the next resistance zone.

### What the audit found

| Check | Result |
|---|---|
| Signals compared with the independent version | 529 of 529 identical |
| Exits compared with the independent version | 390 of 390 identical |
| Look-ahead or repainting in the logic | None found |
| Expectancy after costs, engines A / B / C / D | −0.178R / −0.259R / −0.241R / −0.183R |

For every engine, the average loss per trade is close to the average cost. The complete study, including the errors that were found and fixed, is in [research/REPORT.md](research/REPORT.md).

## Screenshots / Demonstrations

No screenshots are published, because the dashboard shows account information. The charts and tables of the study can be read in `research/REPORT.md`.

## Current Development Status

**Complete as a research project; signal-only use is recommended.** All 58 automated tests passed on 30 December 2026.

## Future Improvements

- A forward test in signal-only mode, which is the only clean new data.
- Swap costs in the main backtest.
- A study of zones without the candle pattern.

## Limitations

- Forex, metals and crypto at a CFD broker provide tick volume, not exchange volume.
- Candle data does not show the price order inside a candle. Ticks are used when they are available; otherwise the stop is assumed first.
- Reproducing the study needs price history, which is not included because it belongs to the data provider.

## Security Considerations

- The server binds to `127.0.0.1`. The MetaTrader 5 password is never requested, read or stored.
- Loss limits, spread limits and a price-drift check guard every order.
- `config.json` and `data/` are excluded from Git.

## License

Released under the [MIT License](LICENSE). Vendored components keep their own licences in `web/vendor/`.
