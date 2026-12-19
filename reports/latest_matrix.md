# COT Decision Matrix: positions as of 2026-12-16

CFTC Legacy Futures-Only · data: socrata (fresh, fetched 2026-12-19 11:38 UTC) · thresholds: example defaults

## Macro regime

**MIXED**

Unchanged from 2026-12-14 (MIXED).

Neither the Risk-Off rule nor the Growth rule is met.

## Contract matrix

| Contract | Group | Label | Gate | Spec net | WoW flow | Spec index | Comm index | Flags |
|---|---|---|---|---|---|---|---|---|
| JPY | Safe-haven FX | NEUTRAL | 4 | 4,824 | -9,954 | 55.5 | 47.5 |  |
| CHF | Safe-haven FX | NEUTRAL | 4 | -20,840 | +2,868 | 51.9 | 36.3 |  |
| USD | US benchmark / cyclical FX | BULLISH TREND | 3 | 17,617 | +115 | 59.9 | 40.9 |  |
| EUR | US benchmark / cyclical FX | BEARISH TREND | 3 | -80,294 | -4,539 | 48.8 | 44.9 |  |
| GBP | US benchmark / cyclical FX | EXTREME LONG | 2 | -10,105 | +3,275 | 100.0 | 0.0 | comm divergence, sign mismatch |
| CAD | US benchmark / cyclical FX | BEARISH TREND | 3 | -126,089 | -4,041 | 36.2 | 62.7 |  |
| AUD | US benchmark / cyclical FX | BEARISH TREND | 3 | -88,451 | -9,489 | 57.7 | 48.6 |  |
| NZD | US benchmark / cyclical FX | BULLISH UNWIND | 1 | -45,911 | +362 | 25.5 | 75.3 |  |
| XAU | Commodities | NEUTRAL | 4 | 168,557 | +844 | 18.8 | 82.6 |  |
| WTI | Commodities | EXTREME SHORT | 2 | 28,824 | -3,184 | 0.0 | 100.0 | comm divergence, sign mismatch |
| ES | Equities | BEARISH TREND | 3 | -46,234 | -8,649 | 65.2 | 23.5 |  |
| ZN | Sovereign rates | EXTREME LONG | 2 | -673,617 | +25,279 | 100.0 | 0.0 | comm divergence, sign mismatch |

## Label changes

Since 2026-12-14:

- **CHF**: BEARISH TREND → NEUTRAL
- **EUR**: NEUTRAL → BEARISH TREND
- **GBP**: NEUTRAL → EXTREME LONG
- **AUD**: NEUTRAL → BEARISH TREND
- **ES**: NEUTRAL → BEARISH TREND

## FX cross matrix

A Bullish currency lined up against a Bearish one. Commodities, equities and bonds are never paired.

| Long | Short | Long label | Short label |
|---|---|---|---|
| USD | EUR | BULLISH TREND | BEARISH TREND |
| USD | CAD | BULLISH TREND | BEARISH TREND |
| USD | AUD | BULLISH TREND | BEARISH TREND |
| NZD | EUR | BULLISH UNWIND | BEARISH TREND |
| NZD | CAD | BULLISH UNWIND | BEARISH TREND |
| NZD | AUD | BULLISH UNWIND | BEARISH TREND |

## Regime history

| Week | Regime | Change |
|---|---|---|
| 2026-11-03 | MIXED |  |
| 2026-11-10 | MIXED |  |
| 2026-11-17 | MIXED |  |
| 2026-11-24 | MIXED |  |
| 2026-12-01 | MIXED |  |
| 2026-12-08 | MIXED |  |
| 2026-12-14 | MIXED |  |
| 2026-12-16 | MIXED |  |

## Data quality

**Data quality:** 0 error(s), 12 warning(s), 12 note(s)

| Severity | Contract | Check | Detail |
|---|---|---|---|
| warning | AUD | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | CAD | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | CHF | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | ES | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | EUR | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | GBP | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | JPY | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | NZD | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | USD | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | WTI | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | XAU | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| warning | ZN | irregular_spacing | Reports on 2026-12-14 and 2026-12-16 are only 2 day(s) apart. |
| info | AUD | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | CAD | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | CHF | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | ES | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | EUR | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | GBP | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | JPY | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | NZD | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | USD | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | WTI | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | XAU | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |
| info | ZN | holiday_shift | 2 report(s) not dated on a Tuesday: 2026-12-14 (Monday), 2026-12-16 (Wednesday). Usually a holiday week. |

## Contract notes

- **GBP**: Label follows the index; speculators are net short (D-002).
- **WTI**: Label follows the index; speculators are net long (D-002).
- **ZN**: Label follows the index; speculators are net short (D-002).

## Limits

Positions are as of Tuesday and published three days later. Labels describe how large speculators are positioned. They are not price forecasts, and this is an educational project, not financial advice.
