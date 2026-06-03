# Publication Review

This is a direct review of the project from the perspective of a technical
recruiter or hiring engineer.

## Strong Signals

- The project is materially more complex than a tutorial app. It has a frontend,
  backend, worker, database layer, strategy modules, and operational docs.
- The architecture shows real domain thinking: data ingestion, chart review,
  backtesting, strategy promotion, live-worker runtime, order ownership, and
  reconciliation are separate concerns.
- Backend tests exist for several important areas, including strategy behavior,
  extrema detection, live strategy registry, and timeline-style backtesting.
- The dashboard is tied to real workflows instead of being a static showcase.
  A reviewer can see that the UI is meant for repeated analysis and operation.
- The project contains evidence of iteration through strategy lifecycle code,
  safety checks, and live execution boundaries.

## Red Flags Before Public Release

- The repository still needs a clean demo path. Requiring a private SQL Server
  and private market data makes it difficult for a recruiter to run quickly.
- There is no `LICENSE`, so an external reviewer does not know the usage terms.
- There is no visible CI workflow. A hiring engineer will likely expect automated
  backend tests plus frontend lint/build checks.
- Some UI/source text appears to have encoding issues in parts of the frontend.
  Mojibake in a public demo damages polish even if the core system works.
- A few backend modules are still large and operationally dense. Files such as
  database access and live runtime code may need further decomposition before the
  project reads like a maintainable production codebase.
- Strategy performance claims need careful framing. Without clear methodology,
  sample period, fees, slippage, and out-of-sample validation, a reviewer may read
  strong backtest results as curve fitting.

## Harsh Employer Assessment

As a trading-system portfolio project, this is strong because it solves a real
problem end to end. It shows persistence, domain responsibility, and the ability to
connect UI, backend, database, and runtime automation.

As a public GitHub project, it becomes much stronger after private operational
files, generated artifacts, reports, and deployment-specific material are kept
out of git. The remaining weakness is presentation: a reviewer still needs a
small sample dataset, screenshots, CI, and a license to evaluate it quickly.

The best public framing is:

> AutoTrade is a full-stack trading research platform built to connect market
> data ingestion, strategy backtesting, chart-based validation, and a live worker
> runtime. The engineering focus is workflow design, system boundaries,
> operational safety, and research reproducibility.

Avoid framing it as a guaranteed profitable trading bot. That invites the wrong
review and weakens the engineering story.
