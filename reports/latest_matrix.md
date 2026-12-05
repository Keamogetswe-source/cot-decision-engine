# COT Decision Matrix: positions as of 2026-12-01

CFTC Legacy Futures-Only · data: socrata (fresh, fetched 2026-12-05 15:20 UTC) · thresholds: example defaults

## Macro regime

**MIXED**

Unchanged from 2026-11-24 (MIXED).

Neither the Risk-Off rule nor the Growth rule is met.

## Contract matrix

| Contract | Group | Label | Gate | Spec net | WoW flow | Spec index | Comm index | Flags |
|---|---|---|---|---|---|---|---|---|
| JPY | Safe-haven FX | BEARISH UNWIND | 1 | 90,615 | -49,103 | 83.8 | 19.3 |  |
| CHF | Safe-haven FX | NEUTRAL | 4 | -8,252 | -4,217 | 88.6 | 0.0 |  |
| USD | US benchmark / cyclical FX | NEUTRAL | 4 | 12,502 | -649 | 52.7 | 47.6 |  |
| EUR | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -95,094 | +27,810 | 32.6 | 66.8 |  |
| GBP | US benchmark / cyclical FX | EXTREME LONG | 2 | -36,015 | +598 | 95.0 | 18.0 | comm divergence, sign mismatch |
| CAD | US benchmark / cyclical FX | NEUTRAL | 4 | -65,095 | -30,124 | 77.8 | 23.5 |  |
| AUD | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -167,381 | +17,447 | 8.6 | 93.2 |  |
| NZD | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -58,758 | +4,456 | 8.5 | 93.3 |  |
| XAU | Commodities | EXTREME SHORT | 2 | 151,238 | -6,111 | 0.0 | 100.0 | comm divergence, sign mismatch |
| WTI | Commodities | EXTREME SHORT | 2 | 41,590 | -10,845 | 0.0 | 100.0 | comm divergence, sign mismatch |
| ES | Equities | NEUTRAL | 4 | -41,410 | +10,836 | 75.7 | 25.2 |  |
| ZN | Sovereign rates | BULLISH UNWIND | 1 | -880,046 | +216,536 | 75.3 | 18.2 |  |

## Label changes

Since 2026-11-24:

- **JPY**: EXTREME LONG → BEARISH UNWIND
- **CHF**: EXTREME LONG → NEUTRAL
- **GBP**: NEUTRAL → EXTREME LONG
- **CAD**: EXTREME LONG → NEUTRAL
- **AUD**: EXTREME SHORT → BULLISH UNWIND
- **ZN**: EXTREME SHORT → BULLISH UNWIND

## FX cross matrix

A Bullish currency lined up against a Bearish one. Commodities, equities and bonds are never paired.

| Long | Short | Long label | Short label |
|---|---|---|---|
| EUR | JPY | BULLISH UNWIND | BEARISH UNWIND |
| AUD | JPY | BULLISH UNWIND | BEARISH UNWIND |
| NZD | JPY | BULLISH UNWIND | BEARISH UNWIND |

## Regime history

| Week | Regime | Change |
|---|---|---|
| 2026-10-13 | MIXED |  |
| 2026-10-20 | MIXED |  |
| 2026-10-27 | MIXED |  |
| 2026-11-03 | MIXED |  |
| 2026-11-10 | MIXED |  |
| 2026-11-17 | MIXED |  |
| 2026-11-24 | MIXED |  |
| 2026-12-01 | MIXED |  |

## Data quality

**Data quality:** no issues found.

## Contract notes

- **GBP**: Label follows the index; speculators are net short (D-002).
- **XAU**: Label follows the index; speculators are net long (D-002).
- **WTI**: Label follows the index; speculators are net long (D-002).

## Limits

Positions are as of Tuesday and published three days later. Labels describe how large speculators are positioned. They are not price forecasts, and this is an educational project, not financial advice.
