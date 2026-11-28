# Screenshot sources

The README uses four square 1000×1000 captures of the actual Windows source app:

| File | View |
|---|---|
| `screenshots/charts.png` | NVDA candles with a browser SMA20 indicator. |
| `screenshots/backtests.png` | Generic EMA example, actual engine results and trade list. |
| `screenshots/history.png` | Run 2 reopened from History with its retained bars/trades/overlays. |
| `screenshots/assistant.png` | Signed-out ChatGPT connection and the workflow picker; no model response is simulated. |

Three 390×844 portrait captures were added on November 27, 2026:
`screenshots/mobile-chart.png`, `screenshots/mobile-results.png` and
`screenshots/mobile-assistant.png`. These show the actual chart, retained run 2
and signed-out connection UI on the same historical NVDA input. They are
desktop-browser viewport captures, not physical-phone or remote-transport proof.
No provider/model response or phone frame was fabricated. The result remains
the original six-trade loss; replay did not dispatch another backtest.

Captured 2026-11-22 in the isolated screenshot profile. Market input is the same
390 regular-session five-minute [Yahoo Finance NVDA](https://finance.yahoo.com/quote/NVDA/)
bars retrieved 2026-11-22, covering November 16–20, 2026 (USD, America/New_York).
These are historical provider prices; adjustment status is unverified. Raw
responses and CSVs stay outside the source repository.

The bundled untuned EMA example produced six trades and a loss. The images are
software walkthroughs, not evidence of a profitable strategy. No private
strategy, account, credential, conversation or order is shown.

The header `pinelab-header.png` is original AI-generated branding, created on
November 27 with the built-in image generator. The owner selected option B:
charcoal, ivory and sage, with the exact title and tagline. Its abstract chart
is decorative, not market data or a measured result. The previous unused header
and alternate options are kept outside this source repository.

The exact reviewed image bytes are allowlisted by `scripts/check_public_tree.py`.
For another capture use [the demo/screenshot skill](../../skills/pinelab-demo/SKILL.md).
