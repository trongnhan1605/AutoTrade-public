import React, { useMemo, useState } from 'react'
import { Bot, Calendar, DollarSign, TrendingUp } from 'lucide-react'
import ActionIconButton from './ActionIconButton'
import { useI18n } from './i18n'

function formatValue(value) {
  if (value === null || value === undefined || value === '') return '-'
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value.toLocaleString('en-US', { maximumFractionDigits: 6 }) : '-'
  }
  return String(value)
}

function formatMoneyValue(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  return num.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

let activeI18n = null

const SOURCE_LABELS = {
  'BINGX_ALL_ORDERS_API + RUNTIME_POSITION_STATE': 'BingX + Runtime',
  BINGX_OPEN_ORDERS_API: 'Lệnh mở BingX',
  EXCHANGE_OPEN_ORDERS_API: 'Lệnh mở BingX',
}

const STATUS_LABELS = {
  'Can xu ly': 'Cần xử lý',
  'Can xem lai': 'Cần xem lại',
  'Dang on': 'Đang ổn',
  'Da dung': 'Đã dừng',
  'Khong ro': 'Không rõ',
  BUY: 'Mua',
  SELL: 'Bán',
  PENDING: 'Chờ khớp',
  FILLED: 'Đã khớp',
  CANCELED: 'Đã hủy',
  CANCELLED: 'Đã hủy',
  NEW: 'Lệnh mới',
  OPEN: 'Đang mở',
  SYNCED: 'Đã đồng bộ',
  RUNNING: 'Đang chạy',
  READY: 'Sẵn sàng',
  STOPPING: 'Đang dừng',
  STOPPED: 'Đã dừng',
  ERROR: 'Lỗi',
  OK: 'Ổn',
  WARNING: 'Cảnh báo',
  Critical: 'Nghiêm trọng',
  Warning: 'Cảnh báo',
}

const ACTION_LABELS = {
  RECREATE_MISSING_ORDER_SAME_SLOT: 'Tạo lại lệnh thiếu cùng nến',
  RISK_BLOCKED: 'Bị chặn bởi quản trị rủi ro',
  DATA_SYNC_BLOCKED: 'Chặn do dữ liệu chưa đồng bộ',
  PLACE_ENTRY: 'Đặt lệnh vào',
  WAIT_SIGNAL: 'Chờ tín hiệu',
  NO_SIGNAL: 'Chưa có tín hiệu',
  SCAN_COMPLETED: 'Quét xong',
}

const WARNING_LABELS = {
  'Runtime error': 'Lỗi runtime',
  'Ledger/runtime mismatch': 'Ledger lệch runtime',
  'Market sync': 'Đồng bộ thị trường',
  'Data sync blocked': 'Chặn do đồng bộ dữ liệu',
  'Missing position id': 'Thiếu mã vị thế',
  'Missing protection': 'Thiếu SL/TP',
  'Filled entry unbound': 'Lệnh đã khớp chưa gắn vị thế',
  'Stopped with exposure': 'Đã dừng nhưng còn rủi ro',
  'Stale heartbeat': 'Heartbeat cũ',
  'Runtime alert': 'Cảnh báo runtime',
}

function compactId(value) {
  const text = value === null || value === undefined || value === '' ? '-' : String(value)
  if (text === '-') return text
  if (text.length <= 18) return text
  return `${text.slice(0, 8)}...${text.slice(-6)}`
}

function normalizeKey(value) {
  return String(value || '').trim().toUpperCase()
}

function humanizeCode(value) {
  const text = formatValue(value)
  if (text === '-') return text
  if (activeI18n) return activeI18n.label(text)
  if (STATUS_LABELS[text]) return STATUS_LABELS[text]
  const key = normalizeKey(text)
  if (ACTION_LABELS[key]) return ACTION_LABELS[key]
  if (STATUS_LABELS[key]) return STATUS_LABELS[key]
  if (SOURCE_LABELS[text]) return SOURCE_LABELS[text]
  return text
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase())
}

function formatRuntimeValue(value, type) {
  if (type === 'id') return compactId(value)
  if (type === 'money') return activeI18n ? activeI18n.formatCurrency(value) : formatMoneyValue(value)
  if (type === 'status' || type === 'side' || type === 'action') return humanizeCode(value)
  if (type === 'source') return SOURCE_LABELS[value] || humanizeCode(value)
  return formatValue(value)
}

function translateWarningLabel(label) {
  if (activeI18n) return activeI18n.label(label)
  return WARNING_LABELS[label] || humanizeCode(label)
}

function translateWarningDetail(detail) {
  const text = formatValue(detail)
  if (text === '-') return text
  if (activeI18n) return activeI18n.error(text)
  return text
    .replace(/Sl=([0-9.]+)/gi, (_match, value) => `SL=${formatMoneyValue(value)}`)
    .replace(/Tp=([0-9.]+)/gi, (_match, value) => `TP=${formatMoneyValue(value)}`)
    .replace('Insufficient margin', 'Không đủ ký quỹ')
    .replace('active exchange order trong ledger nhưng runtime không có active_order', 'lệnh mở trong ledger nhưng runtime chưa ghi nhận lệnh active')
    .replace('SL missing', 'thiếu SL')
    .replace('TP missing', 'thiếu TP')
}

function formatRuntimeDateTime(value, formatDateTime) {
  if (!value) return '-'
  const text = String(value)
  const localMatch = text.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/)
  if (localMatch) {
    const [, year, month, day, hour, minute, second = '00'] = localMatch
    return `${hour}:${minute}:${second} ${day}/${month}/${year}`
  }
  return formatDateTime ? formatDateTime(value) : formatValue(value)
}

function getRuntime(bot) {
  return bot?.config?.runtime || {}
}

function parseTimestamp(value) {
  if (!value) return null
  const normalized = String(value).includes('T') ? String(value) : String(value).replace(' ', 'T')
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

function getHeartbeatAgeMinutes(bot) {
  const heartbeat = parseTimestamp(bot?.last_heartbeat)
  if (!heartbeat) return null
  return Math.floor((Date.now() - heartbeat.getTime()) / 60000)
}

function getWarningRank(level) {
  if (level === 'danger') return 3
  if (level === 'warn') return 2
  return 1
}

function computeBotWarnings(bot) {
  if (Array.isArray(bot?.operation_alerts) && bot.operation_alerts.length > 0) {
    return bot.operation_alerts.map((alert) => ({
      level: alert.level || 'warn',
      label: alert.label || alert.code || 'Operation alert',
      detail: alert.detail || '-',
      action: alert.action || 'Mở runtime detail để kiểm tra.',
    }))
  }

  const runtime = getRuntime(bot)
  const activeOrder = runtime.active_order || {}
  const position = runtime.position || bot?.position_state || {}
  const protection = runtime.protection_orders || {}
  const activeExchangeOrders = Array.isArray(bot?.active_exchange_orders) ? bot.active_exchange_orders : []
  const warnings = []
  const positionAmt = Number(position.position_amt || 0)
  const hasPosition = Number.isFinite(positionAmt) && Math.abs(positionAmt) > 0
  const hasPositionId = Boolean(position.position_id || activeOrder.position_id)
  const hasStop = Boolean((protection.stop_loss || {}).order_id || activeOrder.sl_order_id)
  const hasTakeProfit = Boolean((protection.take_profit || {}).order_id || activeOrder.tp_order_id)
  const marketStatus = String(runtime.market_sync_status || '').toUpperCase()
  const lastError = runtime.last_error || bot?.last_error
  const lastAction = String(runtime.last_action || bot?.last_action || '').toUpperCase()
  const status = String(bot?.status || '').toUpperCase()
  const orderStatus = String(activeOrder.status || bot?.active_order_status || '').toUpperCase()
  const heartbeatAgeMinutes = getHeartbeatAgeMinutes(bot)

  if (bot?.status === 'ERROR' || lastError) {
    warnings.push({ level: 'danger', label: 'Runtime error', detail: lastError || 'Bot đang ở trạng thái ERROR', action: 'Mở runtime detail và kiểm tra event gần nhất.' })
  }
  if (lastAction.includes('RISK_BLOCKED') || String(lastError || '').includes('DATA_SYNC')) {
    warnings.push({ level: 'warn', label: 'Data sync blocked', detail: lastError || runtime.last_action, action: 'Kiểm tra Data tab trước khi cho bot đặt entry mới.' })
  }
  if (marketStatus && !['SYNCED', 'UNCHANGED'].includes(marketStatus)) {
    warnings.push({ level: 'warn', label: 'Market sync', detail: marketStatus, action: 'Xác nhận market sync state và gap candle.' })
  }
  if (hasPosition && !hasPositionId) {
    warnings.push({ level: 'danger', label: 'Missing position id', detail: 'Không được refresh protection/close nếu thiếu position_id', action: 'Reconcile position operatorship trước khi thao tác stop/cancel.' })
  }
  if (hasPositionId && (!hasStop || !hasTakeProfit)) {
    warnings.push({ level: 'danger', label: 'Missing protection', detail: `SL ${hasStop ? 'OK' : 'missing'} | TP ${hasTakeProfit ? 'OK' : 'missing'}`, action: 'Worker cần restore SL/TP hoặc operator phải kiểm tra sàn.' })
  }
  if (activeOrder.order_id && orderStatus === 'FILLED' && !hasPositionId) {
    warnings.push({ level: 'warn', label: 'Filled entry unbound', detail: 'Entry đã filled nhưng chưa bind position_id', action: 'Chờ reconcile hoặc kiểm tra exchange position id.' })
  }
  if (status === 'STOPPED' && (activeOrder.order_id || hasPosition || activeExchangeOrders.length > 0)) {
    warnings.push({ level: 'danger', label: 'Stopped with exposure', detail: 'Bot đã STOPPED nhưng vẫn còn order/position được ghi nhận', action: 'Không coi bot đã sạch cho đến khi ledger và sàn khớp.' })
  }
  if (['READY', 'RUNNING', 'STOPPING'].includes(status) && heartbeatAgeMinutes !== null && heartbeatAgeMinutes > 10) {
    warnings.push({ level: heartbeatAgeMinutes > 30 ? 'danger' : 'warn', label: 'Stale heartbeat', detail: `${heartbeatAgeMinutes} phút chưa thấy heartbeat`, action: 'Kiểm tra worker process và lock singleton.' })
  }
  if (!activeOrder.order_id && activeExchangeOrders.length > 0) {
    warnings.push({ level: 'warn', label: 'Ledger/runtime mismatch', detail: `${activeExchangeOrders.length} active exchange order trong ledger nhưng runtime không có active_order`, action: 'Mở runtime detail để đối chiếu order operatorship.' })
  }
  return warnings
}

function getHighestWarning(warnings) {
  return [...warnings].sort((a, b) => getWarningRank(b.level) - getWarningRank(a.level))[0] || null
}

function RuntimeItem({ label, value, type }) {
  const displayValue = formatRuntimeValue(value, type)
  return (
    <div className="monitor-bot-runtime-item">
      <span>{label}</span>
      <strong title={formatValue(value)}>{displayValue}</strong>
    </div>
  )
}

function getDisplayQuantity(order) {
  const executedQty = Number(order?.executed_qty)
  if (Number.isFinite(executedQty) && executedQty > 0) return order.executed_qty
  return order?.orig_qty ?? order?.executed_qty
}

function formatPnlValue(value) {
  if (activeI18n) return activeI18n.formatPnl(value)
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  return `${num >= 0 ? '+' : ''}${num.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function pnlTone(value) {
  const num = Number(value)
  if (!Number.isFinite(num) || num === 0) return 'flat'
  return num > 0 ? 'positive' : 'negative'
}

function getHealthTone(state, fallbackStatus) {
  const normalized = String(state || fallbackStatus || '').toUpperCase()
  if (normalized === 'ERROR') return 'danger'
  if (normalized === 'WARNING') return 'warn'
  if (normalized === 'STOPPED') return 'off'
  return 'ok'
}

export default function BotsSection({
  bots,
  accounts,
  performance,
  getStrategyLabel,
  formatNum,
  selectBot,
  stopBot,
  resumeBot,
  archiveBot,
  botActionBusyId = '',
  openCreateBotModal,
  showArchivedBots = false,
  setShowArchivedBots,
  unmanagedOrders = [],
  unmanagedOrderErrors = [],
  unmanagedOrderSource = {},
  unmanagedOrdersLoading = false,
  refreshUnmanagedOrders,
  formatDateTime,
}) {
  const i18n = useI18n()
  // eslint-disable-next-line react-hooks/globals
  activeI18n = i18n
  const { t } = i18n
  const [expandedBotId, setExpandedBotId] = useState('')
  const performanceByBot = useMemo(
    () => new Map((performance?.bots || []).map((item) => [item.bot_id, item])),
    [performance],
  )
  const performanceSummary = performance?.summary || {}
  const healthCounts = performanceSummary.health_counts || {}
  const botWarnings = useMemo(
    () => bots.map((bot) => ({
      bot,
      account: accounts.find((item) => item.account_id === bot.account_id),
      warnings: computeBotWarnings(bot),
    })),
    [accounts, bots],
  )
  const visibleBots = useMemo(
    () => bots.filter((bot) => showArchivedBots || !bot.is_archived),
    [bots, showArchivedBots],
  )
  const operationalAlerts = useMemo(
    () => botWarnings
      .filter(({ bot }) => showArchivedBots || !bot.is_archived)
      .flatMap(({ bot, account, warnings }) => warnings.map((warning, index) => ({
        ...warning,
        bot,
        account,
        key: `${bot.bot_id}-${warning.label}-${index}`,
      })))
      .sort((a, b) => getWarningRank(b.level) - getWarningRank(a.level)),
    [botWarnings, showArchivedBots],
  )
  const runningBots = visibleBots.filter((bot) => ['READY', 'RUNNING', 'STOPPING'].includes(bot.status)).length
  const activeOrders = visibleBots.filter((bot) => bot.active_order_id).length
  const warningCount = operationalAlerts.length
  const expandedBot = useMemo(
    () => bots.find((bot) => bot.bot_id === expandedBotId) || null,
    [bots, expandedBotId],
  )
  const expandedPerformance = expandedBot ? performanceByBot.get(expandedBot.bot_id) : null
  const expandedRuntime = getRuntime(expandedBot)
  const expandedActiveOrder = expandedRuntime.active_order || {}
  const expandedPosition = expandedRuntime.position || expandedBot?.position_state || {}
  const expandedProtection = expandedRuntime.protection_orders || {}
  const expandedWarnings = expandedBot ? computeBotWarnings(expandedBot) : []
  const isBotStopped = (bot) => String(bot?.status || '').toUpperCase() === 'STOPPED'
  const isBotStopping = (bot) => String(bot?.status || '').toUpperCase() === 'STOPPING'
  const isBotActionBusy = (bot) => Boolean(botActionBusyId && botActionBusyId === bot?.bot_id)

  return (
    <div className="monitor-section-stack">
      <section className="monitor-health-grid">
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><Bot /></span>
          <span className="monitor-stat-label">{t('bots.health')}</span>
          <strong>{healthCounts.ok ?? runningBots} OK</strong>
          <small>{healthCounts.warning || 0} warning | {healthCounts.error || 0} error</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><Calendar /></span>
          <span className="monitor-stat-label">{t('bots.weekPnl')}</span>
          <strong className={`monitor-pnl-value ${pnlTone(performanceSummary.week_realized_pnl)}`}>
            {formatPnlValue(performanceSummary.week_realized_pnl)}
          </strong>
          <small>{t('bots.realizedWeek')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><TrendingUp /></span>
          <span className="monitor-stat-label">{t('bots.monthPnl')}</span>
          <strong className={`monitor-pnl-value ${pnlTone(performanceSummary.month_realized_pnl)}`}>
            {formatPnlValue(performanceSummary.month_realized_pnl)}
          </strong>
          <small>{t('bots.realizedMonth')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><DollarSign /></span>
          <span className="monitor-stat-label">{t('bots.openPnl')}</span>
          <strong className={`monitor-pnl-value ${pnlTone(performanceSummary.open_unrealized_pnl)}`}>
            {formatPnlValue(performanceSummary.open_unrealized_pnl)}
          </strong>
          <small>{warningCount} {t('overview.alert')} | {activeOrders} {t('bots.openOrders')}</small>
        </article>
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('bots.operations')}</p>
            <h4>{t('bots.alertsTitle')}</h4>
            <small>{t('bots.alertsHelp')}</small>
          </div>
          <span className={`monitor-pill ${operationalAlerts.some((item) => item.level === 'danger') ? 'danger' : operationalAlerts.length ? 'warn' : 'ok'}`}>
            {operationalAlerts.length ? `${operationalAlerts.length} ALERTS` : 'CLEAR'}
          </span>
        </div>
        {operationalAlerts.length === 0 ? (
          <div className="monitor-inline-note">
            <strong>{t('bots.noAlertsTitle')}</strong>
            <span>{t('bots.noAlertsText')}</span>
          </div>
        ) : (
          <div className="monitor-ops-alert-list">
            {operationalAlerts.slice(0, 8).map((alert) => (
              <button
                type="button"
                className={`monitor-ops-alert-item ${alert.level}`}
                key={alert.key}
                onClick={() => setExpandedBotId(alert.bot.bot_id)}
              >
                <span className="monitor-ops-alert-level">{alert.level === 'danger' ? i18n.status('ERROR') : i18n.status('WARNING')}</span>
                <strong>{alert.label}</strong>
                <span>{alert.bot.bot_name || getStrategyLabel(alert.bot.strategy_key)} | {alert.account?.account_name || alert.bot.account_id}</span>
                <small>{alert.detail || '-'}</small>
                <em>{i18n.error(alert.action || 'Mở runtime detail để kiểm tra.')}</em>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('bots.exchange')}</p>
            <h4>{t('bots.unmanagedTitle')}</h4>
            <small>
              {t('bots.unmanagedHelp')}
              {unmanagedOrderSource?.sourceEndpoint ? ` Source: ${unmanagedOrderSource.sourceEndpoint}` : ''}
            </small>
          </div>
          <div className="monitor-table-actions">
            <span className={`monitor-pill ${unmanagedOrders.length ? 'danger' : unmanagedOrderErrors.length ? 'warn' : 'ok'}`}>
              {unmanagedOrdersLoading ? i18n.status('LOADING') : unmanagedOrders.length ? `${unmanagedOrders.length} ${t('bots.unmanaged')}` : i18n.status('CLEAR')}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={refreshUnmanagedOrders}
              disabled={unmanagedOrdersLoading}
            >
              {t('app.refresh')}
            </button>
          </div>
        </div>
        {unmanagedOrderErrors.length ? (
          <div className="monitor-warning-list">
            {unmanagedOrderErrors.map((item) => (
              <div className="monitor-warning-item" key={`${item.account_id}-${item.error}`}>
                <strong>{item.account_name || item.account_id}</strong>
                <span>{i18n.error(item.error || 'Không đọc được open orders từ exchange')}</span>
              </div>
            ))}
          </div>
        ) : null}
        <div className="monitor-inline-note monitor-inline-note-compact">
          <strong>{unmanagedOrderSource?.source || 'BINGX_OPEN_ORDERS_API'}</strong>
          <span>
            {t('bots.sourceFetched')}: {unmanagedOrderSource?.fetchedAt ? (formatDateTime ? formatDateTime(unmanagedOrderSource.fetchedAt) : unmanagedOrderSource.fetchedAt) : '-'}.
            {t('bots.sourceHelp')}
          </span>
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('bots.account')}</th>
                <th>{t('bots.order')}</th>
                <th>{t('bots.side')}</th>
                <th>{t('bots.status')}</th>
                <th>{t('bots.priceQty')}</th>
                <th>{t('bots.type')}</th>
                <th>{t('bots.updated')}</th>
              </tr>
            </thead>
            <tbody>
              {unmanagedOrdersLoading ? (
                <tr>
                  <td colSpan="7" className="monitor-empty-row">{t('bots.loadingOrders')}</td>
                </tr>
              ) : unmanagedOrders.length === 0 ? (
                <tr>
                  <td colSpan="7" className="monitor-empty-row">{t('bots.noUnmanaged')}</td>
                </tr>
              ) : unmanagedOrders.map((order) => (
                <tr key={`${order.account_id}-${order.order_id}-${order.client_order_id || 'na'}`}>
                  <td>
                    <strong>{order.account_name || order.account_id}</strong>
                    <div className="monitor-cell-subtext">{order.network || '-'}</div>
                  </td>
                  <td>
                    <strong>{order.order_id || '-'}</strong>
                    <div className="monitor-cell-subtext">{order.client_order_id || 'no client id'}</div>
                  </td>
                  <td>{order.side || '-'}</td>
                  <td>
                    <span className="monitor-pill warn">{i18n.status(order.status || 'OPEN')}</span>
                  </td>
                  <td>
                    <strong>{formatNum(order.avg_price ?? order.price, 2)}</strong>
                    <div className="monitor-cell-subtext">{t('bots.qty')} {formatNum(getDisplayQuantity(order), 4)}</div>
                  </td>
                  <td>{order.type || '-'}</td>
                  <td>
                    {formatDateTime ? formatDateTime(order.update_time || order.time) : formatValue(order.update_time || order.time)}
                    <div className="monitor-cell-subtext">{order.source || 'BINGX_OPEN_ORDERS_API'}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('bots.bots')}</p>
            <h4>{t('bots.botList')}</h4>
          </div>
          <div className="monitor-table-actions">
            <label className="monitor-checkbox-inline">
              <input
                type="checkbox"
                checked={showArchivedBots}
                onChange={(event) => setShowArchivedBots?.(event.target.checked)}
              />
              <span>{t('bots.showArchived', {}, 'Hiện bot đã archive')}</span>
            </label>
            <ActionIconButton icon="plus" title={t('bots.addBot')} onClick={() => openCreateBotModal()} tone="success" />
          </div>
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('bots.bots')}</th>
                <th>{t('bots.health')}</th>
                <th>{t('bots.weekPnl')}</th>
                <th>{t('bots.monthPnl')}</th>
                <th>{t('bots.openPnl')}</th>
                <th>{t('bots.lastUpdate')}</th>
                <th>{t('accounts.action')}</th>
              </tr>
            </thead>
            <tbody>
              {visibleBots.length === 0 ? (
                <tr>
                  <td colSpan="7" className="monitor-empty-row">{t('bots.noBots')}</td>
                </tr>
              ) : visibleBots.map((bot) => {
                const account = accounts.find((item) => item.account_id === bot.account_id)
                const warnings = botWarnings.find((item) => item.bot.bot_id === bot.bot_id)?.warnings || []
                const topWarning = getHighestWarning(warnings)
                const botPerformance = performanceByBot.get(bot.bot_id)
                const healthState = botPerformance?.health_state || (topWarning ? 'WARNING' : bot.status)
                const healthLabel = botPerformance?.health_label || (topWarning ? topWarning.label : bot.status)
                return (
                  <tr key={bot.bot_id} className="monitor-clickable-row" onClick={() => setExpandedBotId(bot.bot_id)}>
                    <td>
                      <strong>{bot.bot_name || 'Bot'}</strong>
                      <div className="monitor-cell-subtext">{account?.account_name || bot.account_id}</div>
                      <div className="monitor-cell-subtext">{getStrategyLabel(bot.strategy_key)} | {bot.bot_id.slice(0, 8)}</div>
                    </td>
                    <td>
                      <span className={`monitor-pill ${getHealthTone(healthState, bot.status)}`}>
                        {bot.is_archived ? t('bots.archived', {}, 'Archived') : healthLabel}
                      </span>
                      {warnings.length ? (
                        <span className={`monitor-warning-count ${topWarning?.level || ''}`}>{warnings.length}</span>
                      ) : null}
                      <div className="monitor-cell-subtext">{bot.status}</div>
                    </td>
                    <td>
                      <strong className={`monitor-pnl-value small ${pnlTone(botPerformance?.week_realized_pnl)}`}>
                        {formatPnlValue(botPerformance?.week_realized_pnl)}
                      </strong>
                    </td>
                    <td>
                      <strong className={`monitor-pnl-value small ${pnlTone(botPerformance?.month_realized_pnl)}`}>
                        {formatPnlValue(botPerformance?.month_realized_pnl)}
                      </strong>
                    </td>
                    <td>
                      <strong className={`monitor-pnl-value small ${pnlTone(botPerformance?.open_unrealized_pnl)}`}>
                        {formatPnlValue(botPerformance?.open_unrealized_pnl)}
                      </strong>
                    </td>
                    <td className="monitor-table-wrap-text">
                      <strong>{botPerformance?.last_trade_at ? (formatDateTime ? formatDateTime(botPerformance.last_trade_at) : botPerformance.last_trade_at) : '-'}</strong>
                      <div className="monitor-cell-subtext">
                        {topWarning ? translateWarningLabel(topWarning.label) : (bot.runtime_status || bot.last_action ? i18n.label(bot.runtime_status || bot.last_action) : t('bots.noAlert'))}
                      </div>
                    </td>
                    <td onClick={(event) => event.stopPropagation()}>
                      <div className="monitor-table-actions">
                        <ActionIconButton
                          icon="manage"
                          title={t('bots.manageTitle')}
                          onClick={() => setExpandedBotId(bot.bot_id)}
                        />
                        <ActionIconButton icon="edit" title={t('bots.editTitle')} onClick={() => selectBot(bot)} />
                        <ActionIconButton
                          icon="play"
                          title={isBotActionBusy(bot) ? t('bots.starting') : t('bots.startTitle')}
                          onClick={() => resumeBot(bot)}
                          tone="success"
                          disabled={!isBotStopped(bot) || isBotActionBusy(bot)}
                        />
                        {bot.is_archived ? (
                          <ActionIconButton
                            icon="restore"
                            title={t('bots.restore', {}, 'Restore')}
                            onClick={() => archiveBot(bot, false)}
                            tone="success"
                            disabled={isBotActionBusy(bot)}
                          />
                        ) : (
                          <ActionIconButton
                            icon="archive"
                            title={t('bots.archive', {}, 'Archive')}
                            onClick={() => archiveBot(bot, true)}
                            tone="neutral"
                            disabled={!isBotStopped(bot) || isBotActionBusy(bot)}
                          />
                        )}
                        <ActionIconButton
                          icon="stop"
                          title={t('bots.stopOnlyTitle')}
                          onClick={() => stopBot(bot, 'stop_only')}
                          tone="warning"
                          disabled={isBotStopped(bot) || isBotStopping(bot) || isBotActionBusy(bot)}
                        />
                        <ActionIconButton
                          icon="delete"
                          title={t('bots.stopCancelTitle')}
                          onClick={() => stopBot(bot, 'stop_and_cancel')}
                          tone="warning"
                          disabled={isBotStopped(bot) || isBotStopping(bot) || isBotActionBusy(bot)}
                        />
                        <ActionIconButton
                          icon="stop"
                          title={t('bots.flattenTitle')}
                          onClick={() => stopBot(bot, 'emergency_flatten')}
                          tone="danger"
                          disabled={isBotStopped(bot) || isBotStopping(bot) || isBotActionBusy(bot)}
                        />
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      {expandedBot ? (
        <div className="monitor-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="bot-runtime-title">
          <section className="monitor-modal-card monitor-bot-runtime-modal">
          <div className="monitor-panel-head">
            <div>
              <p className="monitor-panel-kicker">{t('bots.detail')}</p>
              <h4 id="bot-runtime-title">{expandedBot.bot_name || expandedBot.bot_id}</h4>
              <small>{formatRuntimeValue(performance?.source || 'Runtime + exchange performance', 'source')}{performance?.fetched_at ? ` | ${formatDateTime ? formatDateTime(performance.fetched_at) : performance.fetched_at}` : ''}</small>
            </div>
            <div className="monitor-modal-head-actions">
              <span className={`monitor-pill ${getHealthTone(expandedPerformance?.health_state, expandedBot.status)}`}>
                {humanizeCode(expandedPerformance?.health_label || expandedBot.status)}
              </span>
              <button
                type="button"
                className="btn btn-secondary monitor-modal-close-btn"
                onClick={() => setExpandedBotId('')}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
          <div className="monitor-bot-pnl-grid">
            <RuntimeItem label={t('bots.todayPnl')} value={formatPnlValue(expandedPerformance?.today_realized_pnl)} />
            <RuntimeItem label={t('bots.sevenDayPnl')} value={formatPnlValue(expandedPerformance?.seven_day_realized_pnl ?? expandedPerformance?.week_realized_pnl)} />
            <RuntimeItem label={t('bots.thirtyDayPnl')} value={formatPnlValue(expandedPerformance?.thirty_day_realized_pnl ?? expandedPerformance?.month_realized_pnl)} />
            <RuntimeItem label={t('bots.openPnl')} value={formatPnlValue(expandedPerformance?.open_unrealized_pnl)} />
            <RuntimeItem label={t('bots.realized')} value={formatPnlValue(expandedPerformance?.total_realized_pnl)} />
            <RuntimeItem label={t('bots.closedOrders')} value={expandedPerformance?.closed_orders ?? 0} />
            <RuntimeItem label={t('bots.pnlOrders')} value={expandedPerformance?.pnl_orders ?? 0} />
            <RuntimeItem label={t('bots.lastTrade')} value={expandedPerformance?.last_trade_at ? (formatDateTime ? formatDateTime(expandedPerformance.last_trade_at) : expandedPerformance.last_trade_at) : '-'} />
          </div>
          {expandedWarnings.length ? (
            <div className="monitor-warning-list">
              {expandedWarnings.map((warning, index) => (
                <div className={`monitor-warning-item ${warning.level}`} key={`${warning.label}-${index}`}>
                  <strong>{translateWarningLabel(warning.label)}</strong>
                  <span>{translateWarningDetail(warning.detail)}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="monitor-inline-note">
              <strong>{t('bots.runtimeOk')}</strong>
              <span>{t('bots.runtimeOkText')}</span>
            </div>
          )}
          <div className="monitor-stop-action-row">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => resumeBot(expandedBot)}
              disabled={!isBotStopped(expandedBot) || isBotActionBusy(expandedBot)}
            >
              {isBotActionBusy(expandedBot) ? t('bots.starting') : t('bots.start')}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => stopBot(expandedBot, 'stop_only')}
              disabled={isBotStopped(expandedBot) || isBotStopping(expandedBot) || isBotActionBusy(expandedBot)}
            >
              {t('bots.stopOnly')}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => stopBot(expandedBot, 'stop_and_cancel')}
              disabled={isBotStopped(expandedBot) || isBotStopping(expandedBot) || isBotActionBusy(expandedBot)}
            >
              {t('bots.stopCancel')}
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => stopBot(expandedBot, 'emergency_flatten')}
              disabled={isBotStopped(expandedBot) || isBotStopping(expandedBot) || isBotActionBusy(expandedBot)}
            >
              {t('bots.emergencyFlatten')}
            </button>
          </div>
          <div className="monitor-bot-runtime-grid">
            <RuntimeItem label={t('bots.marketSlot')} value={formatRuntimeDateTime(expandedRuntime.market_sync_slot, formatDateTime)} />
            <RuntimeItem label={t('bots.lastAction')} value={translateWarningDetail(expandedRuntime.last_action || expandedBot.last_action)} />
            <RuntimeItem label={t('bots.lastError')} value={translateWarningDetail(expandedRuntime.last_error || expandedBot.last_error)} />
            <RuntimeItem label={t('bots.marketSync')} value={expandedRuntime.market_sync_status} type="status" />
            <RuntimeItem label={t('bots.orderStatus')} value={expandedActiveOrder.status || expandedBot.active_order_status} type="status" />
            <RuntimeItem label={t('bots.side')} value={expandedActiveOrder.side} type="side" />
            <RuntimeItem label={t('bots.positionAmt')} value={expandedPosition.position_amt} />
            <RuntimeItem label={t('bots.unrealizedPnl')} value={expandedPosition.unrealized_profit} type="money" />
            <RuntimeItem label={t('bots.entryOrder')} value={expandedActiveOrder.order_id || expandedBot.active_order_id} type="id" />
            <RuntimeItem label={t('bots.positionId')} value={expandedPosition.position_id || expandedActiveOrder.position_id} type="id" />
            <RuntimeItem label={t('bots.entryPrice')} value={expandedActiveOrder.entry_price || expandedActiveOrder.price} type="money" />
            <RuntimeItem label={t('bots.unrealizedPnl')} value={expandedPosition.unrealized_profit} type="money" />
            <RuntimeItem label={t('bots.tpOrder')} value={(expandedProtection.take_profit || {}).order_id || expandedActiveOrder.tp_order_id} type="id" />
            <RuntimeItem label={t('bots.tpPrice')} value={expandedActiveOrder.take_profit_price} type="money" />
            <RuntimeItem label={t('bots.stlOrder')} value={(expandedProtection.stop_loss || {}).order_id || expandedActiveOrder.sl_order_id} type="id" />
            <RuntimeItem label={t('bots.stlPrice')} value={expandedActiveOrder.stop_price} type="money" />
          </div>
          </section>
        </div>
      ) : null}
    </div>
  )
}
