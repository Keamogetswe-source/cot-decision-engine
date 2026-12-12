# COT Decision Matrix: positions as of 2026-12-08

CFTC Legacy Futures-Only · data: socrata (fresh, fetched 2026-12-12 21:45 UTC) · thresholds: example defaults

## Macro regime

**MIXED**

Unchanged from 2026-12-01 (MIXED).

Neither the Risk-Off rule nor the Growth rule is met.

## Contract matrix

| Contract | Group | Label | Gate | Spec net | WoW flow | Spec index | Comm index | Flags |
|---|---|---|---|---|---|---|---|---|
| JPY | Safe-haven FX | BEARISH UNWIND | 1 | 40,557 | -50,058 | 67.3 | 34.4 |  |
| CHF | Safe-haven FX | BEARISH TREND | 3 | -20,487 | -12,235 | 55.6 | 42.9 |  |
| USD | US benchmark / cyclical FX | NEUTRAL | 4 | 11,746 | -756 | 11.6 | 86.9 |  |
| EUR | US benchmark / cyclical FX | NEUTRAL | 4 | -82,516 | +12,578 | 39.2 | 64.2 |  |
| GBP | US benchmark / cyclical FX | EXTREME LONG | 2 | -10,735 | +25,280 | 100.0 | 0.0 | comm divergence, sign mismatch |
| CAD | US benchmark / cyclical FX | BEARISH TREND | 3 | -105,031 | -39,936 | 50.6 | 48.9 |  |
| AUD | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -95,822 | +71,559 | 49.3 | 55.6 |  |
| NZD | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -52,069 | +6,689 | 17.3 | 85.3 |  |
| XAU | Commodities | NEUTRAL | 4 | 160,260 | +9,022 | 9.8 | 91.0 |  |
| WTI | Commodities | NEUTRAL | 4 | 41,910 | +320 | 0.3 | 97.7 |  |
| ES | Equities | BEARISH TREND | 3 | -68,495 | -27,085 | 61.1 | 34.9 |  |
| ZN | Sovereign rates | NEUTRAL | 4 | -826,190 | +53,856 | 94.0 | 0.0 |  |

## Label changes

Since 2026-12-01:

- **CHF**: NEUTRAL → BEARISH TREND
- **EUR**: BULLISH UNWIND → NEUTRAL
- **CAD**: NEUTRAL → BEARISH TREND
- **XAU**: EXTREME SHORT → NEUTRAL
- **WTI**: EXTREME SHORT → NEUTRAL
- **ES**: NEUTRAL → BEARISH TREND
- **ZN**: BULLISH UNWIND → NEUTRAL

## FX cross matrix

A Bullish currency lined up against a Bearish one. Commodities, equities and bonds are never paired.

| Long | Short | Long label | Short label |
|---|---|---|---|
| AUD | JPY | BULLISH UNWIND | BEARISH UNWIND |
| AUD | CHF | BULLISH UNWIND | BEARISH TREND |
| AUD | CAD | BULLISH UNWIND | BEARISH TREND |
| NZD | JPY | BULLISH UNWIND | BEARISH UNWIND |
| NZD | CHF | BULLISH UNWIND | BEARISH TREND |
| NZD | CAD | BULLISH UNWIND | BEARISH TREND |

## Regime history

| Week | Regime | Change |
|---|---|---|
| 2026-10-20 | MIXED |  |
| 2026-10-27 | MIXED |  |
| 2026-11-03 | MIXED |  |
| 2026-11-10 | MIXED |  |
| 2026-11-17 | MIXED |  |
| 2026-11-24 | MIXED |  |
| 2026-12-01 | MIXED |  |
| 2026-12-08 | MIXED |  |

## Data quality

**Data quality:** no issues found.

## Contract notes

- **GBP**: Label follows the index; speculators are net short (D-002).

## Limits

Positions are as of Tuesday and published three days later. Labels describe how large speculators are positioned. They are not price forecasts, and this is an educational project, not financial advice.
