# PURE S&R: backtest audit and edge investigation

26 December 2026. Data: 13 instruments from a retail broker's MT5 terminal, plus separate 2012 to 2022 history for 9 of them.

**Conclusion: the current rules have no proven edge.** Before costs, entries perform like random entries. Spread and slippage then turn a zero result into a loss. No tested entry, stop or target fixes this. Keep the system in signal-only mode.

R means the amount risked on one trade. Ranges in square brackets are 95% intervals.

## 1. Backtest implementation audit

The strategy was written a second time as slow, literal loops that share no strategy code with the app. Both versions were compared on 8 instrument and timeframe pairs.

| Check | Result |
|---|---|
| Signals, SL, TP and rejection candle | 529 of 529 identical |
| Exit time, exit price and result | 390 of 390 identical |
| Look-ahead and repainting in the logic | None: deleting all later candles changes no decision |
| Swing timing, zones, volume, wick, engulfing | Match the written rules |
| Entry | Next candle open, plus spread and slippage |
| SL and TP inside one candle | 0.06% of trades; SL assumed first |
| Original report reproduced from saved data | Yes: engine A 12,498 trades against 12,495 |

## 2. Errors found

| # | Problem | Effect | Status |
|---|---|---|---|
| 1 | The broker serves one bar per day labelled H1 or H4 before mid-2021. The test treated it as a completed hour, which is look-ahead | 17 of 12,498 engine A trades, 236 of 60,790 for B | Fixed and tested |
| 2 | The same candle was counted again for each parent timeframe | 27% of engine A trades were repeats | Fixed in the pooled report |
| 3 | The backtest took trades that live trading would refuse because the spread was too large | Made results look worse than live rules would | Fixed: same limit in both |
| 4 | Confidence ranges treated trades in the same week as unrelated | Ranges were too narrow | Fixed: whole weeks are resampled |
| 5 | History was described as 8 to 10 years for H1 and H4 | Real H1 and H4 history starts in mid-2021 | Corrected |
| 6 | Development and validation periods differ by timeframe | Pooled splits overlap in time | Documented |
| 7 | Overnight swap is not included | H1 and H4 results are slightly optimistic | Open |

Correcting error 1 moved engine A from -0.206R to -0.204R in development. **The errors do not explain the losses.** The original files are unchanged in `research/original_results`.

## 3. Performance decomposition

Corrected data, development plus validation, counted as in the original report.

| Measure | A | B | C | D |
|---|---:|---:|---:|---:|
| Trades | 12,486 | 60,581 | 53,192 | 11,386 |
| Win rate | 17.7% | 15.8% | 15.1% | 17.9% |
| Loss rate | 82.3% | 84.2% | 84.9% | 82.1% |
| Win rate needed to break even | 21.4% | 21.0% | 19.7% | 21.8% |
| Average win | 3.77R | 3.90R | 4.20R | 3.68R |
| Average loss | -1.03R | -1.04R | -1.03R | -1.03R |
| Median win | 2.76R | 2.76R | 3.00R | 2.71R |
| Median loss | -1.02R | -1.02R | -1.02R | -1.02R |
| Largest win | 32.1R | 107.0R | 60.8R | 25.3R |
| Largest loss | -5.9R | -29.9R | -14.7R | -5.9R |
| Expectancy | -0.178R | -0.259R | -0.241R | -0.183R |
| Cost per trade | 0.214R | 0.260R | 0.244R | 0.210R |
| Profit factor | 0.79 | 0.70 | 0.72 | 0.78 |
| Maximum drawdown | 2,260R | 15,711R | 12,905R | 2,133R |
| Total | -2,224R | -15,691R | -12,815R | -2,084R |

For every engine the cost per trade is as large as the loss. Losses beyond -1R come from price gaps through the stop.

## 4. Why it loses

**The entry does not predict direction.** With costs removed and a fixed target, engine A wins as often as chance:

| Target | Chance | Engine A before costs | Engine A after costs |
|---|---:|---:|---:|
| 1R | 50.0% | 50.0% | 40.3% |
| 2R | 33.3% | 33.6% | 27.1% |
| 3R | 25.0% | 25.5% | 20.5% |
| 4R | 20.0% | 20.4% | 16.9% |

**Each rule adds almost nothing.** All rows use a fixed 2R target, before costs:

| Group | Trades | Average |
|---|---:|---:|
| Engine A | 17,607 | +0.009R [-0.016, +0.034] |
| Low volume instead of high | 107,877 | +0.003R [-0.010, +0.015] |
| No engulfing (C) | 76,264 | -0.016R [-0.029, -0.003] |
| With sweep (D) | 16,260 | +0.008R [-0.017, +0.033] |
| Same candles away from any zone | 11,965 | -0.034R [-0.063, -0.004] |
| Random entries | 73,372 | +0.003R [-0.010, +0.015] |

Zones do slightly better than no zone, but only by about 0.04R. That is far less than the 0.21R cost.

Your seven suspects, in order of importance:

1. **Transaction costs: the main cause.** They account for the whole loss.
2. **Weak entry information** from zones, volume and engulfing: gross result is close to zero.
3. **Stop placement: a contributor.** 55% of stops sit inside the zone. Tight stops make the spread expensive.
4. **Take profit: not the cause.** No alternative was better.
5. **Entry timing: not the cause.**

## 5. Strongest and weakest combinations

After costs, engine A, each candle counted once within its group.

| Entry timeframe | Trades | After costs | Spread as share of risk |
|---|---:|---:|---:|
| M1 | 1,942 | -0.330R [-0.47, -0.14] | 31% |
| M5 | 2,797 | -0.184R [-0.28, -0.09] | 15% |
| M15 | 4,170 | -0.129R [-0.21, -0.04] | 10% |
| H1 | 965 | +0.139R [-0.10, +0.40] | 4% |
| H4 | 283 | +0.168R [-0.16, +0.55] | 3% |

| Split | Weakest | Relatively better |
|---|---|---|
| Zone and entry pair | M15/M1 -0.33R, H1/M1 -0.32R | W1/H1 +0.38R, W1/H4 +0.27R |
| Instrument | NZDUSD -0.31R, USDJPY -0.25R, XAGUSD -0.25R, BTCUSD -0.24R | ETHUSD +0.10R, GBPUSD +0.06R, XAUUSD +0.05R |
| Direction | SELL -0.19R | BUY -0.11R |
| Session | London -0.21R | New York -0.08R |
| Relative volume | 1.5 to 2: -0.17R | Above 3.5: -0.04R |
| Wick and body | 1.5 to 2.5: -0.21R | 1.0 to 1.5: -0.10R |
| Wick share of candle | Under 40%: -0.39R | 50 to 60%: -0.13R |
| Engulfing definition | Not beyond previous range: -0.19R | Beyond previous range: -0.12R |
| Zone strength | 3 or more touches: -0.25R | 2 touches: -0.07R |
| Sweep | With: -0.15R | Without: -0.10R |
| Volatility | Lowest quarter: -0.22R | Highest quarter: -0.04R |

**None of the 87 groups is reliably positive** after correcting for the number of comparisons. The better groups are ideas, not findings.

## 6. Entry timing

| Entry | Taken | After costs |
|---|---:|---:|
| At the engulfing close | 10,187 | -0.149R |
| Next candle open (original) | 10,173 | -0.148R |
| 50% retracement within 6 candles | 9,295 | -0.194R |
| 38% retracement within 6 candles | 9,494 | -0.171R |
| Engulfing beyond previous range | 6,287 | -0.123R |
| Engulfing body of 1 ATR or more | 2,476 | -0.100R [-0.21, +0.01] |

Close and next open are the same. Waiting for a retracement is worse because it misses the winners: the missed trades averaged +0.60R and the filled ones -0.32R.

## 7. Stop loss and take profit

| Stop, with the original zone target | After costs |
|---|---:|
| Rejection candle low, +0.1 ATR | -0.212R |
| Sweep low, +0.1 ATR (original) | -0.148R |
| Beyond the whole zone, +0.1 ATR | -0.086R |
| Beyond the whole zone, +1.0 ATR | -0.061R [-0.13, +0.01] |

A wider structural stop helps only because the spread becomes a smaller share of the risk. Before costs, all stops give about zero.

| Target, with the original stop | After costs |
|---|---:|
| Next opposing zone (original) | -0.148R |
| Fixed 2R | -0.208R |
| Fixed 3R | -0.201R |
| Fixed 4R | -0.181R |
| Half at 2R, then trail behind swings | -0.214R |

## 8. Controlled experiments and walk-forward

30 variants were set in advance and tested in 4 timeframe groups. Rules were chosen on past data and applied to the next period, five times.

| Entry timeframe | Walk-forward trades | Walk-forward | Original rules, same period |
|---|---:|---:|---:|
| M1 | 505 | -0.187R [-0.37, -0.06] | -0.313R |
| M5 | 615 | -0.032R [-0.18, +0.13] | -0.145R |
| M15 | 1,429 | +0.036R [-0.10, +0.17] | -0.112R |
| H1 and above | 541 | -0.141R [-0.32, +0.03] | +0.163R |

Optimising reduced losses on low timeframes, but no result is distinguishable from zero profit. On H1 and above it made results worse. **None of the 120 cells had an interval above zero.**

Limiting the spread to 6% of the risk was also tested:

| Data | No limit | Spread at most 6% of risk |
|---|---:|---:|
| Development and validation | -0.148R | +0.030R [-0.09, +0.15] |
| Newest 20% | -0.103R | +0.009R [-0.19, +0.21] |
| Independent 2012 to 2022 | -0.080R | +0.004R [-0.09, +0.09] |

The corrected app then repeated the engine test on your PC. With the 6% limit, development and validation gave:

| Engine | Trades | Development | Validation |
|---|---:|---:|---:|
| A | 2,319 | -0.033R [-0.16, +0.09] | -0.008R [-0.22, +0.23] |
| B | 8,067 | -0.107R [-0.17, -0.04] | +0.025R [-0.10, +0.15] |
| C | 7,159 | -0.078R [-0.17, +0.02] | -0.010R [-0.13, +0.13] |
| D | 2,160 | -0.022R [-0.15, +0.11] | +0.030R [-0.20, +0.27] |

This is the most consistent result in the study: controlling cost moves the strategy **from losing to roughly zero**, on all three data sets. It does not create a profit.

## 9. Out-of-sample results

The best candidate was the original rules with entries on H1 or higher.

| Data | Trades | After costs |
|---|---:|---:|
| Development and validation | 1,254 | +0.144R [-0.07, +0.37] |
| Newest 20% | 559 | +0.141R [-0.16, +0.48] |
| Independent 2012 to 2022 | 2,904 | -0.032R [-0.16, +0.10] |

Joining both sources without gaps, 2012 to 2026 gives **+0.026R [-0.08, +0.14] over 4,442 trades**. This is not proof of an edge:

- The external years 2018 to 2020 lost 0.13R to 0.32R per trade.
- Without the best 1% of trades the average is -0.18R.
- Without crypto it is -0.01R.
- About 7,400 trades are needed to detect a true +0.10R edge reliably.

The newest 20% has now been used, and part of it (W1/H1 engine D) was already opened in the original test. Only data after 26 December 2026 is truly unseen.

## 10. Changes made and next research

Changes to the app, all covered by 53 passing tests:

1. Mislabelled daily bars are removed.
2. Backtests apply the live spread limit. Its default is now 6% of the risk, from 20%.
3. The scanner watches W1/H1, W1/H4, D1/H1 and D1/H4. It can be changed in Settings.
4. An optional stop beyond the whole zone was added. It is off, so the original rule is the baseline.
5. Reports show results before costs, cost per trade and the win rate needed.
6. The live-trading dialog states that no edge was found.

Recommended next steps:

1. **Forward test.** Record H1 and H4 signals in signal-only mode. This is the only clean new data.
2. **Do not tune thresholds further.** Volume, wick and engulfing settings carry almost no information.
3. **Study zones without the candle pattern.** Zones showed the only small difference from the control group.
4. **Add swap costs** before trusting any H1 or H4 result.
5. **Decide in advance when to stop:** if the forward average is not positive after an agreed number of trades, retire these rules.

## 11. Follow-up: results by pair and new zone ideas

**By pair.** Engine A with W1 and D1 zones and H1 and H4 entries, July 2021 to December 2026, on the PC. Each trade risks at most 10 USD. Spread, slippage and swap are included, with no compounding.

| Pair | Net, USD | Profit | Loss | Trades | Won | Skipped: smallest lot risks over 10 USD |
|---|---:|---:|---:|---:|---:|---:|
| ETHUSD | +680 | 1,130 | 450 | 60 | 14 | 27 |
| USDCAD | +276 | 952 | 676 | 106 | 26 | 0 |
| EURUSD | +201 | 1,214 | 1,013 | 144 | 25 | 2 |
| BTCUSD | +131 | 389 | 258 | 37 | 6 | 66 |
| USDCHF | +58 | 846 | 787 | 116 | 24 | 3 |
| GBPUSD | +1 | 816 | 815 | 116 | 16 | 10 |
| XAGUSD | 0 | 0 | 0 | 0 | 0 | 33 |
| USDJPY | -45 | 684 | 728 | 92 | 19 | 4 |
| AUDUSD | -50 | 621 | 671 | 95 | 16 | 4 |
| GBPJPY | -112 | 277 | 390 | 62 | 12 | 13 |
| XAUUSD | -121 | 67 | 188 | 26 | 2 | 78 |
| NZDUSD | -175 | 149 | 323 | 44 | 6 | 1 |
| EURJPY | -567 | 172 | 739 | 61 | 11 | 12 |
| **Total** | **+279** | 7,316 | 7,038 | 959 | 177 | 253 |

The total is **not proven**: the average is +0.02R [-0.18, +0.25]. Without ETHUSD it is -402 USD. The largest fall from a peak was 990 USD. EURJPY includes 627 USD of swap, because the broker currently reports an unusually high rate for buying it (-458.5 points a night). Without swap it made about 60 USD.

**New ideas.** Three zone rules without volume or engulfing were tested: a resting order at the zone, a breakout entry, and a breakout retest. They were developed on 2012 to 2021 data and checked on broker data. **None of the 72 variants was reliably positive on either data set**, so none was added.

A first version showed about +0.2R. That was false: a target was counted in the same candle that filled the order, although price may have reached it before the entry. The simulator was corrected. The retracement results in section 6 change by 0.002R or less.
