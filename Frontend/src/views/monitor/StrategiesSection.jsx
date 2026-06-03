import React from 'react'
import { useI18n } from './i18n'

function formatPct(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  return `${num.toFixed(4)}%`
}

function pnlTone(value) {
  const num = Number(value)
  if (!Number.isFinite(num) || num === 0) return 'flat'
  return num > 0 ? 'positive' : 'negative'
}

function formatSignedNumber(value, digits, formatNum) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  const prefix = num > 0 ? '+' : ''
  return `${prefix}${formatNum(num, digits)}`
}

function finiteOrNull(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function formatMaybeNumber(value, digits, formatNum) {
  const num = finiteOrNull(value)
  return num == null ? '-' : formatNum(num, digits)
}

function getStrategyToken(strategy, summary) {
  return String(
    summary.strategy ||
    strategy.display_name ||
    strategy.strategy_name ||
    strategy.strategy_key ||
    '',
  ).toUpperCase()
}

export default function StrategiesSection({
  strategies,
  formatNum,
  getStrategyLabel,
  updateStrategyAlias,
}) {
  const { t } = useI18n()
  return (
    <div className="monitor-section-stack">
      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('strategies.panelKicker')}</p>
            <h4>{t('strategies.title')}</h4>
          </div>
        </div>
        <div className="monitor-inline-note">
          <strong>{t('strategies.title')}</strong>
          <span>{t('strategies.help')}</span>
        </div>
        <div className="monitor-strategy-grid">
          {strategies.length === 0 ? (
            <div className="monitor-empty-card">{t('strategies.noStrategies')}</div>
          ) : strategies.map((strategy) => (
            <article key={strategy.strategy_key} className="monitor-strategy-card">
              {(() => {
                const report = strategy.backtest_report || null
                const summary = report?.summary || {}
                const exitReasonCounts = summary.exit_reason_counts || {}
                const totalTrades = finiteOrNull(summary.total_trades)
                const strategyToken = getStrategyToken(strategy, summary)
                const isSellOnly = strategyToken.includes('SELL')
                const isBuyOnly = strategyToken.includes('BUY')
                const finalCloseTrades = finiteOrNull(exitReasonCounts.FINAL_CLOSE) ?? 0
                const countedTrades = totalTrades == null ? null : Math.max(totalTrades - finalCloseTrades, 0)
                const sellTradesRaw = finiteOrNull(summary.sell_trades) ?? (isSellOnly ? totalTrades : isBuyOnly ? 0 : null)
                const buyTradesRaw = finiteOrNull(summary.buy_trades) ?? (isBuyOnly ? totalTrades : isSellOnly ? 0 : null)
                const sellTrades = sellTradesRaw == null ? null : Math.max(sellTradesRaw - (isSellOnly ? finalCloseTrades : 0), 0)
                const buyTrades = buyTradesRaw == null ? null : Math.max(buyTradesRaw - (isBuyOnly ? finalCloseTrades : 0), 0)
                const stopLossTrades = finiteOrNull(exitReasonCounts.STOP_LOSS) ?? finiteOrNull(summary.loss_trades)
                const trailingStopTrades = finiteOrNull(exitReasonCounts.TRAILING_STOP) ?? finiteOrNull(summary.trailing_stop_trades) ?? finiteOrNull(summary.win_trades)
                const exitWinRate = countedTrades ? (Number(trailingStopTrades || 0) / countedTrades) * 100 : null
                const rejectedByGapFilter = finiteOrNull(summary.skipped_break_gap_filter) ?? finiteOrNull(summary.rejected_by_gap_filter)
                const metricRows = [
                  ['Trades', formatMaybeNumber(countedTrades, 0, formatNum)],
                  ['SELL trades', formatMaybeNumber(sellTrades, 0, formatNum)],
                  ['BUY trades', formatMaybeNumber(buyTrades, 0, formatNum)],
                  ['Net profit', formatSignedNumber(summary.net_profit, 3, formatNum), `monitor-pnl-value small ${pnlTone(summary.net_profit)}`],
                  ['Win rate', formatPct(exitWinRate)],
                  ['Profit factor', formatMaybeNumber(summary.profit_factor, 4, formatNum)],
                  ['Max drawdown', formatMaybeNumber(summary.max_drawdown, 4, formatNum)],
                  ['STOP_LOSS', formatMaybeNumber(stopLossTrades, 0, formatNum)],
                  ['TRAILING_STOP', formatMaybeNumber(trailingStopTrades, 0, formatNum)],
                  ['Rejected by gap filter', formatMaybeNumber(rejectedByGapFilter, 0, formatNum)],
                ]
                return (
                  <>
                    {report ? (
                      <>
                        <h4>{getStrategyLabel(strategy.strategy_key)}</h4>
                        <label className="monitor-field monitor-strategy-alias-field">
                          <span>Tên hiển thị</span>
                          <input
                            type="text"
                            value={getStrategyLabel(strategy.strategy_key)}
                            onChange={(event) => updateStrategyAlias(strategy.strategy_key, event.target.value)}
                          />
                        </label>
                        <div className="monitor-strategy-metrics">
                          {metricRows.map(([label, value, valueClass]) => (
                            <div key={label}>
                              <span>{label}</span>
                              <strong className={valueClass || undefined}>{value}</strong>
                            </div>
                          ))}
                        </div>
                      </>
                    ) : (
                      <div className="monitor-inline-note monitor-inline-note-compact">
                        <strong>{t('strategies.noReport', {}, 'No backtest report')}</strong>
                        <span>{t('strategies.noReportHelp', {}, 'Run this strategy backtest to generate a report for this live preset.')}</span>
                      </div>
                    )}
                  </>
                )
              })()}
            </article>
          ))}
        </div>
      </section>
    </div>
  )
}
