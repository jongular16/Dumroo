# Dumroo.ai Hackathon · Amazon trading simulator

**[Read the four-page backtest report (PDF)](Backtest_Report.pdf)** · [Run the demo](#run-the-demo) · [Verify the 2026 result](#verify-the-2026-result)

> “We are loyal to sustainability first, then profitability second.”

When Amazon’s share price falls, should we buy more, wait or sell? This project puts portfolio survival first. It checks customer satisfaction, delivery against revenue guidance, Federal Reserve news, Amazon’s return relative to SPY, and the broader market trend. The interactive replay shows the evidence behind each decision.

All trades are simulated. The engine makes decisions at the close, fills eligible orders at the next open and charges 0.10% per side. It has no brokerage connection.

## Run the demo

You need **Python 3.10 or newer** and a web browser. The project uses the Python standard library. The public demo needs **no API key, market data or package installs**.

Clone the repository, or download and extract the ZIP and open a terminal in the folder containing this README.

```sh
git clone https://github.com/jongular16/Dumroo.git
cd Dumroo
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe Dumroo\replay_page.py --sample --open
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python Dumroo/replay_page.py --sample --open
```

The browser opens a **40-session synthetic example** using the project’s decision engine. If it doesn’t open automatically, open `Dumroo/outputs/Sample.html` in your browser. The sample illustrates the rules. The PDF contains the historical results.

| Key | Action |
| --- | --- |
| **Space** | Play or pause at one trading session per second |
| **← / →** | Step backward or forward one session |
| **T** | Jump to the next trade signal |
| **D** | Open or close the design, risk and AI notes |
| **Home** | Restart |

Playback runs offline. Pressing Space never sends an API request.

## Backtest highlights

Each simulation started with $10,000. Returns include trading fees. The [report](Backtest_Report.pdf) covers benchmark comparisons on page 1, trades and monthly performance on page 2, development results on page 3, and individual factor tests and limitations on page 4.

| Period | Entry threshold | Net return | Maximum drawdown | Ending equity |
| --- | --- | ---: | ---: | ---: |
| Jan 2023 – Dec 2025 · original | Z ≤ −2 | +11.47% | −6.65% | $11,146.92 |
| Jan 2023 – Dec 2025 · revised | Z ≤ −1 | +18.36% | −5.93% | $11,836.12 |
| Jan 2 – Dec 24, 2026 · frozen test | Z ≤ −2 | +0.59% | −4.20% | $10,058.95 |

Z measures how unusual Amazon’s daily return relative to SPY was against the preceding 60 sessions. We relaxed the threshold **after** the 2026 evaluation. The revised strategy has development results only. The 2026 account averaged 14.92% invested and closed three positions. It had a smaller drawdown than buying and holding Amazon or SPY, but earned less than either.

## Run the checks

From the repository root, enter the source directory and run the offline tests. The remaining commands use this directory and the same virtual environment.

**Windows PowerShell**

```powershell
Set-Location Dumroo
..\.venv\Scripts\python.exe -m unittest discover -s tests -p test_weekly.py -v
```

**macOS or Linux**

```sh
cd Dumroo
../.venv/bin/python -m unittest discover -s tests -p test_weekly.py -v
```

## Historical runs and optional AI

The repository excludes private datasets, trading ledgers, API responses and keys. **An API key alone cannot reproduce the historical results.** The following steps are for reviewers who have the original files. Run them inside the inner `Dumroo/` directory. Replace `python` with `..\.venv\Scripts\python.exe` on Windows or `../.venv/bin/python` on macOS/Linux.

### Run the 2023–2025 development backtest

Place the original `prices.csv`, `quarterly.csv`, `satisfaction.csv`, `fed.csv` and `annotations.csv` in `inputs/`.

```sh
python -m unittest discover -s tests -v
python development.py
python replay_page.py --open
```

The revised rule writes reports to `outputs/current/AMZN/development/`. The interactive page is `outputs/Replay.html`. These runs use saved Fed ratings and require no API key.

### Try one weekly AI review

With the development inputs in place, run the following command in an interactive terminal.

```sh
python weekly.py --max-calls 1
```

Enter your own funded OpenAI API key at the hidden prompt, or supply it through the `OPENAI_API_KEY` environment variable. Keep it out of source files. The default model is `gpt-4.1-mini`, configurable with `OPENAI_MODEL`.

This command sends completed-week records and policy settings to OpenAI and permits **at most one new paid request**. The reviewer may keep the rules or adjust a bounded dip or news threshold for a later week. It cannot change portfolio risk limits. Results are cached under `outputs/current/weekly/`. Open the regenerated `outputs/Replay.html` and choose **Weekly AI**. Use `--max-calls 0` to reuse existing reviews offline. Omitting the cap can trigger many paid requests. The PDF excludes these adaptive runs.

## Verify the 2026 result

The frozen test uses the original Z ≤ −2 rule and requires **no API key**. Starting with the five development inputs above, restore these original files in the inner `Dumroo/` directory.

- `inputs/price_sources.csv`
- `AGENTS.md`, `HANDOFF.md` and the original inner `README.md` (keep the repository root README separate)
- `outputs/AMZN/development/summary.json` and `outputs/AMZN/development/ablations.csv` from the frozen baseline

The verifier checks the original file contents against [the freeze manifest](Dumroo/submission/freeze.json). Preserve line endings and leave the manifest unchanged.

**Replay the saved decisions.** Restore `ledger.csv` and `summary.json` in `outputs/AMZN/final_2026/` and run

```sh
python replay_2026.py
```

The script reruns the engine on saved observations and checks each session against the recorded ledger. Expect **247 matched sessions**, **$10,058.95** ending equity and **$13.15** in fees.

**Rebuild from original inputs.** In a separate clean copy with the verification files above, leave `outputs/AMZN/final_2026/` absent and place the original archive at `reserve/2026_inputs.zip`. Run

```sh
python final_eval.py
```

The script writes `outputs/AMZN/final_2026/report.md`, charts and ledgers. This reproduces the original evaluation. Keep the 2026 observations out of development and tuning.
