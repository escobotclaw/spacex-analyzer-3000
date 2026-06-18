# SpaceX Analyzer 3000

A small command-line Python tool that turns public SpaceX-related information into a concise research snapshot.

## What it does

- Pulls a public company summary from Wikipedia
- Pulls recent headlines from Google News RSS
- Scores headline tone with a lightweight keyword-based sentiment pass
- Groups headlines into themes like launch cadence, Starlink, valuation / IPO, and regulatory risk
- Clearly warns that SpaceX is private and that `SPCX` is not a verified exchange listing

## Why the warning matters

SpaceX is not a normal publicly traded stock.
This tool treats `SPCX` as a research alias and will not pretend there is a confirmed public equity quote when there isn't one.
If Yahoo Finance or another public page labels the symbol in a confusing way, the script still presents that as an unverified label, not a guarantee.

## Requirements

- Python 3.10+
- Internet access for live public-data lookups
- No third-party packages

## Usage

```bash
python3 spacex_analyzer_3000.py
python3 spacex_analyzer_3000.py SPCX
python3 spacex_analyzer_3000.py "SpaceX"
python3 spacex_analyzer_3000.py --json
```

## Output

The text report includes:

- a short verdict
- headline sentiment
- theme pulse
- a public-market note
- a compact company snapshot
- top recent headlines

## Design goals

- truthful about what is and is not public
- concise enough to read quickly
- useful as a research starting point, not a fake valuation machine

## Notes

This is not financial advice.
It is a public-information summarizer for curiosity, context, and rough screening.
