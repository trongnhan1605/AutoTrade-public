# AutoTrade

AutoTrade is a full-stack algorithmic trading research and execution platform.
It combines market data collection, strategy research, backtesting, chart review,
and a live-worker runtime behind a React dashboard and Flask API.

The project is designed around a practical trading workflow:

1. collect and normalize candle data from exchange providers;
2. research a strategy in isolated Python modules;
3. backtest with event-ordered execution assumptions;
4. review entries, exits, structure, and reports in the dashboard;
5. promote only reviewed strategies into the live worker runtime.

> This repository is a software engineering portfolio project, not financial
> advice. Live trading requires exchange credentials, careful risk limits, and
> separate validation in paper/testnet or very small size before real capital is
> used.

## What This Project Demonstrates

- Full-stack product development with React, Vite, Flask, SQL Server, and Docker.
- A research-to-live architecture for trading systems instead of one-off scripts.
- Exchange data workflows, symbol/timeframe management, data health checks, and
  chart overlays for manual validation.
- Strategy modules with backtest entry, stop-loss, take-profit, and report output.
- Live-worker concerns such as strategy registry, order ownership, runtime
  heartbeat, reconciliation, and operational logs.
- Backend tests around strategy behavior, extrema detection, live registry, and
  timeline-style backtesting.

## Demo

### Chart Workspace

![Chart workspace](assets/demo/chart-workspace.png)

### Data Health

![Data health](assets/demo/data-health.png)

### Research Tools

![Research tools](assets/demo/research-tools.png)

## Core Features

### Research Dashboard

The frontend provides a workspace for market data review, strategy analysis, and
operational control. It includes:

- exchange/symbol/timeframe selection;
- candle chart rendering with structure overlays;
- peak/bottom, fractal, and zigzag swing detection review;
- historical report loading and visual inspection;
- live bot and worker status panels;
- account and exchange configuration screens.

### Backend API

The Flask backend owns data access, application services, backtest endpoints, and
strategy integration. Important responsibilities include:

- SQL Server persistence for candles, symbols, exchange metadata, and strategy
  state;
- provider-aware market data fetch/update workflows;
- chart and extrema APIs used by the dashboard;
- strategy discovery and execution helpers;
- live-bot orchestration endpoints;
- account, exchange, and admin services.

### Strategy Research

Strategies live under `Backend/strategies`. A strategy module can define signal
logic, backtest rules, risk parameters, and reporting behavior without being
coupled directly to the UI.

Representative strategy work includes:

- structure-based entry rules with stop-loss and take-profit;
- MSNR-style market-structure research;
- comparison of peak/bottom, fractal, and zigzag swing detection;
- backtest reports that can be reviewed from the chart workspace.

### Live Worker Runtime

The `Worker` process is separated from the API so live trading can be controlled
and observed independently. The runtime is built around:

- explicit strategy registration;
- exchange adapter boundaries;
- owned order tracking;
- heartbeat and health reporting;
- safer promotion from backtest/research into live execution.

## Tech Stack

- **Frontend:** React, Vite, lightweight-charts, lucide-react, ESLint
- **Backend:** Python, Flask, pytest, SQL Server
- **Worker:** Python live runtime process
- **Infrastructure:** Docker Compose, Windows/PowerShell helper scripts
- **Trading domain:** exchange candle sync, backtesting, market structure, live
  order lifecycle management

## Repository Structure

```text
AutoTrade/
|-- Backend/              # Flask API, services, repositories, tests, strategies
|-- Frontend/             # React/Vite dashboard
|-- Worker/               # Live worker entrypoint
|-- docs/                 # Public review notes; private runbooks stay local-only
|-- scripts/              # Local maintenance and database helper scripts
|-- deploy/               # Deployment-related files
|-- docker-compose.yml    # Local/container runtime composition
`-- README.md
```

## Local Setup

### Prerequisites

- Windows or a compatible shell environment
- Python 3.11+
- Node.js 20+
- SQL Server with a development database
- Exchange API credentials only if testing authenticated/live workflows

### Environment

Create local environment files from the examples and fill in your own values:

```powershell
Copy-Item .env.dev.example .env.dev
Copy-Item .env.example .env
```

Keep real credentials out of git. Use a development database for research and
backtesting. Do not point local experiments at a production/live trading
database.

### Backend

```powershell
cd Backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

### Frontend

```powershell
cd Frontend
npm install
npm run dev
```

### Worker

```powershell
cd Worker
$env:PYTHONPATH = '..\Backend'
..\Backend\.venv\Scripts\python.exe worker_main.py
```

### Unified Local Run

```powershell
cd Frontend
npm run build
python run_single.py
```

## Testing

Backend tests:

```powershell
cd Backend
.\.venv\Scripts\python.exe -m pytest tests
```

Frontend checks:

```powershell
cd Frontend
npm run lint
npm run build
```

## Documentation

The public-facing review notes are in
[docs/PUBLICATION_REVIEW.md](docs/PUBLICATION_REVIEW.md).

Detailed operational notes, deployment runbooks, private strategy reports, and
machine-specific setup documents are intentionally kept local-only and ignored by
git.

## Public Release Checklist

Before making this repository public or sending it to recruiters:

- remove deployment-specific tunnel configuration and local machine paths;
- rotate any credentials that may have appeared in git history;
- remove generated logs, private database backups, large model artifacts, and
  one-off report files unless they are intentionally published samples;
- add a `LICENSE`;
- add screenshots or a short demo video of the dashboard;
- add CI for backend tests and frontend build/lint;
- provide a small sample dataset or mock mode so reviewers can run the project
  without your private SQL Server.

## Current Limitations

- A full local run depends on SQL Server and seeded market data.
- Live trading is intentionally configuration-heavy and should not run from a
  public clone without private credentials and risk controls.
- Historical strategy reports can be useful for review, but they should be
  treated as research artifacts, not proof of future profitability.
