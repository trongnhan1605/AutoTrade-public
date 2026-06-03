import React from 'react'
import { Bot, Server, Users, Wallet } from 'lucide-react'
import { useI18n } from './i18n'

export default function OverviewSection({
  counts,
  overview,
  accounts,
  bots,
  users,
  workerStatus,
  performance,
  formatDateTime,
  timezoneLabel,
}) {
  const i18n = useI18n()
  const { t } = i18n
  const visibleAccounts = accounts?.length ? accounts : (overview?.accounts || [])
  const visibleBots = bots?.length ? bots : (overview?.bots || [])
  const performanceBots = performance?.bots || []
  const accountWarnings = visibleAccounts.filter((account) => account.balance_error)
  const botWarnings = visibleBots.filter((bot) => bot.last_error || bot.status === 'ERROR')
  const perfSummary = performance?.summary || {}
  const workerLabel = workerStatus?.is_online ? 'ONLINE' : workerStatus?.status === 'starting' ? 'STARTING' : 'OFFLINE'
  const workerAlerts = Array.isArray(workerStatus?.operation_alerts) ? workerStatus.operation_alerts : []
  const alertsTotal = accountWarnings.length + botWarnings.length + workerAlerts.length
  const formatPnl = (value) => {
    return i18n.formatPnl(value)
  }
  const pnlTone = (value) => {
    const num = Number(value)
    if (!Number.isFinite(num) || num === 0) return 'flat'
    return num > 0 ? 'positive' : 'negative'
  }
  const getBotName = (item) => (
    item.bot_name
      || visibleBots.find((bot) => bot.bot_id === item.bot_id)?.bot_name
      || item.bot_id
      || '-'
  )
  const accountNameById = new Map(visibleAccounts.map((account) => [account.account_id, account.account_name || account.account_id]))
  const accountPnlMap = new Map()
  performanceBots.forEach((bot) => {
    const accountId = bot.account_id || 'unknown'
    const current = accountPnlMap.get(accountId) || {
      account_id: accountId,
      name: accountNameById.get(accountId) || accountId,
      today_realized_pnl: 0,
      seven_day_realized_pnl: 0,
      thirty_day_realized_pnl: 0,
    }
    current.today_realized_pnl += Number(bot.today_realized_pnl || 0)
    current.seven_day_realized_pnl += Number(bot.seven_day_realized_pnl ?? bot.week_realized_pnl ?? 0)
    current.thirty_day_realized_pnl += Number(bot.thirty_day_realized_pnl ?? bot.month_realized_pnl ?? 0)
    accountPnlMap.set(accountId, current)
  })
  visibleAccounts.forEach((account) => {
    if (!accountPnlMap.has(account.account_id)) {
      accountPnlMap.set(account.account_id, {
        account_id: account.account_id,
        name: account.account_name || account.account_id,
        today_realized_pnl: 0,
        seven_day_realized_pnl: 0,
        thirty_day_realized_pnl: 0,
      })
    }
  })
  const accountPnlRows = Array.from(accountPnlMap.values())
  const botPnlRows = (performanceBots.length ? performanceBots : visibleBots).map((bot) => ({
    bot_id: bot.bot_id,
    name: getBotName(bot),
    today_realized_pnl: bot.today_realized_pnl || 0,
    seven_day_realized_pnl: bot.seven_day_realized_pnl ?? bot.week_realized_pnl ?? 0,
    thirty_day_realized_pnl: bot.thirty_day_realized_pnl ?? bot.month_realized_pnl ?? 0,
  }))
  const renderPnlTable = (rows, emptyText) => (
    <div className="monitor-table-wrap">
      <table className="monitor-table monitor-overview-pnl-table">
        <thead>
          <tr>
            <th>{t('overview.name')}</th>
            <th>{t('overview.today')}</th>
            <th>7D</th>
            <th>30D</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan="4" className="monitor-empty-row">{emptyText}</td>
            </tr>
          ) : rows.map((row) => (
            <tr key={row.account_id || row.bot_id || row.name}>
              <td className="monitor-table-wrap-text">{row.name}</td>
              <td className={`monitor-pnl-value ${pnlTone(row.today_realized_pnl)}`}>{formatPnl(row.today_realized_pnl)}</td>
              <td className={`monitor-pnl-value ${pnlTone(row.seven_day_realized_pnl)}`}>{formatPnl(row.seven_day_realized_pnl)}</td>
              <td className={`monitor-pnl-value ${pnlTone(row.thirty_day_realized_pnl)}`}>{formatPnl(row.thirty_day_realized_pnl)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )

  return (
    <div className="monitor-section-stack">
      <section className="monitor-health-grid">
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Server />
          </span>
          <span className="monitor-stat-label">{t('overview.worker')}</span>
          <strong className="monitor-stat-value-sm">{i18n.status(workerLabel)}</strong>
          <small>
            PID {workerStatus?.pid || '-'} | Process {workerStatus?.process_count ?? 0}
            {workerStatus?.updated_at ? ` | ${formatDateTime(workerStatus.updated_at)} ${timezoneLabel}` : ''}
          </small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Users />
          </span>
          <span className="monitor-stat-label">{t('overview.users')}</span>
          <strong>{counts.users_total ?? users?.length ?? '-'}</strong>
          <small>{counts.users_active ?? users?.filter((user) => user.is_active).length ?? 0} {t('overview.active')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Wallet />
          </span>
          <span className="monitor-stat-label">{t('overview.accounts')}</span>
          <strong>{counts.accounts_total ?? visibleAccounts.length}</strong>
          <small>{counts.accounts_active ?? visibleAccounts.filter((account) => account.is_active).length} {t('overview.active')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Bot />
          </span>
          <span className="monitor-stat-label">{t('overview.runningBots')}</span>
          <strong>{counts.bots_running ?? visibleBots.filter((bot) => bot.status === 'RUNNING').length}</strong>
          <small>{counts.bots_total ?? visibleBots.length} {t('overview.totalBots')} | {alertsTotal || perfSummary.alerts_count || counts.bots_error || 0} {t('overview.alert')}</small>
        </article>
      </section>

      {workerAlerts.length > 0 && (
        <section className="monitor-panel-card">
          <div className="monitor-panel-head">
            <div>
              <p className="monitor-panel-kicker">{t('overview.workerStatus')}</p>
              <h4>{t('overview.workerStatusList')}</h4>
            </div>
            <span className="monitor-pill warn">{workerAlerts.length} ALERT</span>
          </div>
          <div className="monitor-table-wrap">
            <table className="monitor-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>{t('overview.status')}</th>
                  <th>{t('overview.detail')}</th>
                  <th>{t('overview.action')}</th>
                </tr>
              </thead>
              <tbody>
                {workerAlerts.map((alert, index) => (
                  <tr key={alert.code || `${alert.label}-${index}`}>
                    <td>{index + 1}</td>
                    <td>{i18n.label(alert.label || alert.code || '-')}</td>
                    <td className="monitor-table-wrap-text">{i18n.error(alert.detail || '-')}</td>
                    <td className="monitor-table-wrap-text">{i18n.error(alert.action || '-')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="monitor-content-grid monitor-content-grid-2">
        <article className="monitor-panel-card monitor-overview-pnl-card">
          <div className="monitor-panel-head">
            <div>
              <p className="monitor-panel-kicker">PnL</p>
              <h4>{t('overview.profitByAccount')}</h4>
              <small>
                {performance?.fetched_at
                  ? `${t('overview.updated')} ${formatDateTime(performance.fetched_at)} ${timezoneLabel}`
                  : t('overview.realizedSource')}
              </small>
            </div>
          </div>
          {renderPnlTable(accountPnlRows, t('overview.noAccountProfit'))}
        </article>

        <article className="monitor-panel-card monitor-overview-pnl-card">
          <div className="monitor-panel-head">
            <div>
              <p className="monitor-panel-kicker">PnL</p>
              <h4>{t('overview.profitByBot')}</h4>
            </div>
          </div>
          {renderPnlTable(botPnlRows, t('overview.noBotProfit'))}
        </article>
      </section>
    </div>
  )
}
