import React from 'react'
import { useI18n } from './i18n'

const ACTIVE_BOT_LABELS = new Set([
  'WAITING_NEXT_4H_CLOSE',
  'PLACE_ORDER_REQUEST',
  'OPEN_POSITION_MANAGEMENT',
  'KEEP_EXISTING_ORDER',
  'ORDER_MATCHES_SIGNAL',
  'STRATEGY_EVALUATED',
])

function tryParseJson(value) {
  if (!value || typeof value !== 'string') return null
  try {
    return JSON.parse(value)
  } catch {
    return null
  }
}

function splitKeyValueSegments(raw) {
  return String(raw || '')
    .split(' | ')
    .map((item) => item.trim())
    .filter(Boolean)
    .reduce((acc, item) => {
      const idx = item.indexOf('=')
      if (idx <= 0) return acc
      const key = item.slice(0, idx).trim()
      const value = item.slice(idx + 1).trim()
      acc[key] = value
      return acc
    }, {})
}

function formatPrice(value) {
  const num = Number(value)
  if (!Number.isFinite(num) || num <= 0) return '-'
  return num.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function formatPnl(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '-'
  const formatted = Math.abs(num).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${num >= 0 ? '+' : '-'}${formatted}`
}

function getRuntimeState(botRecord) {
  const runtime = botRecord?.config?.runtime || {}
  return {
    activeOrder: runtime.active_order || {},
    positionState: botRecord?.position_state || runtime.position || {},
  }
}

function buildSetupSummary(liveState, pendingOrder) {
  const side = pendingOrder?.side || liveState?.armed_side || liveState?.trend_side || '-'
  const profile = pendingOrder?.order_type || liveState?.strategy_profile || '-'
  const signalTime = pendingOrder?.created_time || liveState?.last_completed_1h_time || '-'
  return `label ${profile} | side ${side} | signal_slot ${signalTime}`
}

function buildDetailedOrderSummary({
  entryPrice,
  markPrice,
  stopPrice,
  takeProfitPrice,
  unrealizedProfit,
  status,
}) {
  const segments = [
    `Entry ${formatPrice(entryPrice)}`,
    `Mark ${formatPrice(markPrice)}`,
    `SL ${formatPrice(stopPrice)}`,
    `TP ${formatPrice(takeProfitPrice)}`,
    `PnL ${formatPnl(unrealizedProfit)}`,
  ]
  if (status) {
    segments.push(`status ${status}`)
  }
  return segments.join(' | ')
}

function formatBotEntry({ timestamp, botLabel, label, details, botRecord, i18n }) {
  const liveState = tryParseJson(details.live_state)
  const pendingOrder = tryParseJson(details.pending_order)
  const foreignPositions = tryParseJson(details.positions)
  const { activeOrder, positionState } = getRuntimeState(botRecord)
  const title = i18n.label(label)

  let orderSummary = '-'
  let setupSummary = '-'
  let extra = null

  if (pendingOrder) {
    orderSummary = buildDetailedOrderSummary({
      entryPrice: pendingOrder.entry_price || pendingOrder.setup_entry_price,
      markPrice: details.mark_price || positionState.mark_price,
      stopPrice: pendingOrder.stop_price,
      takeProfitPrice: pendingOrder.take_profit_price,
      unrealizedProfit: positionState.unrealized_profit,
      status: pendingOrder.status,
    })
    setupSummary = buildSetupSummary(liveState, pendingOrder)
  } else if (label === 'OPEN_POSITION_MANAGEMENT') {
    orderSummary = buildDetailedOrderSummary({
      entryPrice: activeOrder.entry_price || activeOrder.price || activeOrder.setup_entry_price,
      markPrice: details.mark_price || positionState.mark_price,
      stopPrice: activeOrder.stop_price || details.stop_price,
      takeProfitPrice: activeOrder.take_profit_price || details.take_profit_price,
      unrealizedProfit: positionState.unrealized_profit,
      status: activeOrder.status,
    })
    setupSummary = `signal_slot ${details.signal_slot || '-'} | da_dong ${details.closed || 'no'} | da_cap_nhat_bao_ve ${details.protections_changed || 'no'}`
    extra = `position_id ${details.position_id || positionState.position_id || '-'}`
  } else if (label === 'KEEP_EXISTING_ORDER' || label === 'ORDER_MATCHES_SIGNAL') {
    orderSummary = buildDetailedOrderSummary({
      entryPrice: activeOrder.entry_price || activeOrder.price || activeOrder.setup_entry_price,
      markPrice: positionState.mark_price,
      stopPrice: activeOrder.stop_price,
      takeProfitPrice: activeOrder.take_profit_price,
      unrealizedProfit: positionState.unrealized_profit,
      status: details.order_status || activeOrder.status || 'PENDING',
    })
    setupSummary = `signal_slot ${details.signal_slot || '-'}`
    extra = `order_id ${details.order_id || activeOrder.order_id || '-'}`
  } else if (label === 'ENTRY_EMBEDDED_PROTECTION') {
    const embeddedOk = String(details.embedded_active || '').toLowerCase() === 'yes'
    const orderStatus = details.order_status || activeOrder.status || '-'
    orderSummary = `order_id ${details.order_id || activeOrder.order_id || '-'} | ${i18n.t('bots.status')} ${i18n.status(orderStatus)} | embedded SL/TP ${embeddedOk ? i18n.t('app.yes', {}, 'Yes') : i18n.t('app.no', {}, 'No')}`
    setupSummary = `signal_slot ${details.signal_slot || '-'}`
  } else if (label === 'WAITING_NEXT_4H_CLOSE') {
    setupSummary = `signal_slot ${details.signal_slot || '-'} | last_eval_slot ${details.last_eval_slot || '-'}`
  } else if (label === 'FOREIGN_POSITION_IGNORED') {
    const firstPosition = Array.isArray(foreignPositions) ? foreignPositions[0] : null
    orderSummary = i18n.t('worker.noBotOrder', {}, 'No order for this bot')
    setupSummary = firstPosition
      ? `position_ngoai_bot ${firstPosition.position_side || '-'} | qty ${firstPosition.position_amt || '-'} | entry ${formatPrice(firstPosition.entry_price)}`
      : i18n.t('worker.foreignPositionHelp', {}, 'Another position exists on the account but does not belong to this bot')
    extra = details.symbol ? `Symbol: ${details.symbol}` : null
  } else {
    orderSummary = details.order_id ? `order_id ${details.order_id}` : '-'
    setupSummary = `signal_slot ${details.signal_slot || details.last_eval_slot || '-'}`
  }

  return {
    kind: 'bot',
    label,
    timestamp,
    title: `[BOT ${botLabel}] ${title}`,
    status: title,
    orderSummary,
    setupSummary,
    extra,
  }
}

function formatLegacySnapshot({ timestamp, payload, botNameById, botById, i18n }) {
  const botId = payload.bot_id || ''
  const botLabel = botNameById.get(botId) || botId.slice(0, 8) || 'Bot'
  const label = payload.label || 'SNAPSHOT'
  return formatBotEntry({
    timestamp,
    botLabel,
    botRecord: botById.get(botId),
    label,
    i18n,
    details: Object.fromEntries(
      Object.entries(payload || {}).map(([key, value]) => [
        key,
        typeof value === 'object' && value !== null ? JSON.stringify(value) : value,
      ]),
    ),
  })
}

function parseWorkerLine(line, botNameByShortId, botNameById, botByShortId, botById, i18n) {
  const raw = String(line || '').trim()
  if (!raw) return null

  const logMatch = raw.match(/^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+)\s+\w+\s+(.*)$/)
  const timestamp = logMatch ? logMatch[1] : ''
  const message = logMatch ? logMatch[2] : raw

  const botMatch = message.match(/^\[BOT ([^\]]+)\] \[([^\]]+)\] \[([^\]]+)\] (.*)$/)
  if (botMatch) {
    const shortBotId = botMatch[1]
    const label = botMatch[3]
    const details = splitKeyValueSegments(botMatch[4])
    const botLabel = botNameByShortId.get(shortBotId) || botMatch[2]
    return formatBotEntry({ timestamp, botLabel, label, details, botRecord: botByShortId.get(shortBotId), i18n })
  }

  const legacyMatch = message.match(/^Live bot snapshot:\s+(\{.*\})$/)
  if (legacyMatch) {
    const payload = tryParseJson(legacyMatch[1])
    if (payload) {
      return formatLegacySnapshot({ timestamp, payload, botNameById, botById, i18n })
    }
  }

  const marketMatch = message.match(/^Market sync (completed|skipped): symbol=([^ ]+) provider=([^ ]+) interval=([^ ]+) slot=([^ ]+)(?: rows=([^ ]+))?$/)
  if (marketMatch) {
    const action = marketMatch[1] === 'completed' ? i18n.label('MARKET_SYNC') : i18n.status('SYNCED')
    const rowsText = marketMatch[6] ? ` | ${marketMatch[6]} ${i18n.t('data.candles')}` : ''
    return {
      kind: 'system',
      label: 'MARKET_SYNC',
      timestamp,
      title: `${i18n.t('data.marketData')} ${marketMatch[2]} ${marketMatch[4]}: ${action}`,
      status: action,
      orderSummary: '-',
      setupSummary: `Slot: ${marketMatch[5]}${rowsText}`,
      extra: `Provider: ${marketMatch[3]}`,
    }
  }

  const startupMatch = message.match(/^Starting live bot runtime for ([a-f0-9-]+)$/i)
  if (startupMatch) {
    const botId = startupMatch[1]
    const botLabel = botNameById.get(botId) || botId.slice(0, 8)
    return {
      kind: 'system',
      label: 'RUNTIME_STARTED',
      timestamp,
      title: `${botLabel}: ${i18n.label('RUNTIME_STARTED')}`,
      status: i18n.label('RUNTIME_STARTED'),
      orderSummary: '-',
      setupSummary: `${i18n.t('worker.botId')}: ${botId}`,
      extra: null,
    }
  }

  const dbMatch = message.match(/^\[DB\]\s+Saved via SP\s+([^:]+):\s+(\d+)\s+rows$/)
  if (dbMatch) {
    return {
      kind: 'system',
      label: 'DB_WRITE',
      timestamp,
      title: `${i18n.t('data.marketData')} - ${i18n.label('DB_WRITE')}`,
      status: i18n.label('DB_WRITE'),
      orderSummary: '-',
      setupSummary: `${dbMatch[2]} rows`,
      extra: `SP ${dbMatch[1]}`,
    }
  }

  return {
    kind: 'system',
    label: 'SYSTEM',
    timestamp,
    title: i18n.label(message),
    status: i18n.label('SYSTEM'),
    orderSummary: '-',
    setupSummary: '-',
    extra: null,
  }
}

function toDisplayBlock(parsed, i18n) {
  if (!parsed) return null
  const lines = []
  const head = []
  if (parsed.timestamp) {
    head.push(parsed.timestamp)
  }
  head.push(parsed.title)
  lines.push(head.join(' '))

  if (parsed.setupSummary && parsed.setupSummary !== '-') {
    lines.push(`- ${i18n.t('worker.logSetup')}: ${parsed.setupSummary}`)
  }
  if (parsed.orderSummary && parsed.orderSummary !== '-') {
    lines.push(`- ${i18n.t('worker.logOrder')}: ${parsed.orderSummary}`)
  }
  if (parsed.extra) {
    lines.push(`- ${i18n.t('worker.note')}: ${parsed.extra}`)
  }
  return {
    lines,
  }
}

export default function WorkerSection({
  workerStatus,
  workerLogs,
  workerLogsLoading,
  workerBusy,
  isAdmin,
  onStartWorker,
  onStopWorker,
  onClearWorkerLogs,
  bots,
  accounts,
  historyAccountId,
  setHistoryAccountId,
  historyBotId,
  setHistoryBotId,
  getStrategyLabel,
  formatNum,
  formatDateTime,
}) {
  const i18n = useI18n()
  const { t } = i18n
  const runningBots = bots.filter((bot) => (bot.status || '').toUpperCase() === 'RUNNING')
  const botsWithActiveOrders = bots.filter((bot) => Boolean(bot.active_order_id))
  const visibleBots = bots.filter((bot) => {
    if (historyAccountId && bot.account_id !== historyAccountId) {
      return false
    }
    if (historyBotId && bot.bot_id !== historyBotId) {
      return false
    }
    return true
  })
  const selectedBot = bots.find((bot) => bot.bot_id === historyBotId) || null
  const selectedAccount = accounts.find((account) => account.account_id === historyAccountId) || null
  const consoleRef = React.useRef(null)
  const activeLoadingBots = React.useMemo(
    () => bots
      .filter((bot) => ACTIVE_BOT_LABELS.has(String(bot.runtime_status || bot.last_action || '').toUpperCase()))
      .map((bot) => bot.bot_name || getStrategyLabel(bot.strategy_key)),
    [bots, getStrategyLabel],
  )
  const workerAlerts = React.useMemo(
    () => Array.isArray(workerStatus?.operation_alerts) ? workerStatus.operation_alerts : [],
    [workerStatus],
  )
  const workerProcessControlEnabled = workerStatus?.process_control_enabled !== false

  const getOrderState = (bot) => {
    if (bot.active_order_id) {
      return `${bot.active_order_id} | ${bot.active_order_status || '-'}`
    }
    return t('app.none')
  }

  const getNoOrderReason = (bot) => {
    if (bot.active_order_id) {
      return t('worker.activeOrder')
    }
    if ((bot.status || '').toUpperCase() === 'STOPPED') {
      return i18n.status('STOPPED')
    }
    if ((bot.status || '').toUpperCase() === 'ERROR') {
      return i18n.error(bot.last_error || i18n.status('ERROR'))
    }
    if (bot.last_error) {
      return bot.last_error
    }

    const runtimeText = `${bot.runtime_status || ''} ${bot.last_action || ''}`.toUpperCase()
    if (runtimeText.includes('WAITING_NEXT_4H_CLOSE')) {
      return i18n.label('WAITING_NEXT_4H_CLOSE')
    }
    if (runtimeText.includes('NO_PENDING_SIGNAL')) {
      return i18n.label('NO_SIGNAL')
    }
    if (runtimeText.includes('ORDER_POSITION_SYNC')) {
      return i18n.label('ORDER_POSITION_SYNC')
    }
    if (runtimeText.includes('ACCOUNT_SYNC')) {
      return i18n.label('ACCOUNT_SYNC')
    }
    if (runtimeText.includes('WAITING')) {
      return i18n.label(bot.runtime_status || bot.last_action || 'WAIT_SIGNAL')
    }
    return i18n.label(bot.runtime_status || bot.last_action || '-')
  }

  const runtimeEvents = bots
    .flatMap((bot) => (bot.recent_events || []).map((event, index) => ({
      ...event,
      bot_id: bot.bot_id,
      bot_name: bot.bot_name || getStrategyLabel(bot.strategy_key),
      key: `${bot.bot_id}-${event.created_at || index}-${index}`,
    })))
    .sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0))
    .slice(0, 24)
  const workerLogLines = React.useMemo(
    () => (Array.isArray(workerLogs?.lines) ? workerLogs.lines : []),
    [workerLogs],
  )
  const botNameByShortId = React.useMemo(() => new Map(
    bots.map((bot) => [String(bot.bot_id || '').slice(0, 8), bot.bot_name || getStrategyLabel(bot.strategy_key)]),
  ), [bots, getStrategyLabel])
  const botNameById = React.useMemo(() => new Map(
    bots.map((bot) => [bot.bot_id, bot.bot_name || getStrategyLabel(bot.strategy_key)]),
  ), [bots, getStrategyLabel])
  const botByShortId = React.useMemo(() => new Map(
    bots.map((bot) => [String(bot.bot_id || '').slice(0, 8), bot]),
  ), [bots])
  const botById = React.useMemo(() => new Map(
    bots.map((bot) => [bot.bot_id, bot]),
  ), [bots])
  const parsedWorkerLogs = React.useMemo(
    () => workerLogLines.map((line, index) => ({
      key: `${index}-${line.slice(0, 48)}`,
      raw: line,
      parsed: parseWorkerLine(line, botNameByShortId, botNameById, botByShortId, botById, i18n),
    })),
    [workerLogLines, botNameByShortId, botNameById, botByShortId, botById, i18n],
  )
  const formattedWorkerLogBlocks = React.useMemo(
    () => parsedWorkerLogs
      .map((entry) => ({
        key: entry.key,
        block: toDisplayBlock(entry.parsed, i18n),
      }))
      .filter((entry) => entry.block && entry.block.lines.length > 0),
    [parsedWorkerLogs, i18n],
  )

  React.useEffect(() => {
    const node = consoleRef.current
    if (!node) return
    node.scrollTop = node.scrollHeight
  }, [formattedWorkerLogBlocks, workerLogsLoading])

  return (
    <div className="monitor-section-stack">
      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <h4>{t('worker.status')}</h4>
          </div>
        </div>
        <div className="monitor-health-grid monitor-health-grid-compact">
          <article className="monitor-stat-card monitor-stat-card-compact">
            <span className="monitor-stat-label">{t('worker.status')}</span>
            <strong>
              <span className={`monitor-pill ${workerStatus?.is_online ? 'ok' : 'off'}`}>
                {workerStatus?.is_online ? i18n.status('ONLINE') : i18n.status('OFFLINE')}
              </span>
            </strong>
            <small className="monitor-worker-status-note">
              {t('worker.heartbeat')}: {formatDateTime(workerStatus?.last_seen_at)}
            </small>
            {!workerProcessControlEnabled ? (
              <small className="monitor-worker-status-note">
                Docker Compose: docker compose restart worker
              </small>
            ) : null}
          </article>
          <article className="monitor-stat-card monitor-stat-card-compact">
            <span className="monitor-stat-label">{t('overview.runningBots')}</span>
            <strong>{runningBots.length} / {bots.length}</strong>
          </article>
          <article className="monitor-stat-card monitor-stat-card-compact">
            <span className="monitor-stat-label">{t('worker.activeOrder')}</span>
            <strong>{botsWithActiveOrders.length}</strong>
          </article>
          <article className="monitor-stat-card monitor-stat-card-compact">
            <span className="monitor-stat-label">{t('worker.noOrderReason')}</span>
            <strong>{Math.max(bots.length - botsWithActiveOrders.length, 0)}</strong>
          </article>
        </div>
        {isAdmin ? (
          <>
            <div className="monitor-worker-health-strip">
              <div>
                <span>{t('worker.pidHeartbeat')}</span>
                <strong>{workerStatus?.pid || '-'}</strong>
              </div>
              <div>
                <span>{t('worker.process')}</span>
                <strong>{workerStatus?.process_count ?? '-'}</strong>
                <small>{Array.isArray(workerStatus?.process_pids) && workerStatus.process_pids.length ? workerStatus.process_pids.join(', ') : 'worker_main.py -'}</small>
              </div>
              <div>
                <span>{t('worker.heartbeat')}</span>
                <strong>{workerStatus?.age_seconds == null ? '-' : `${Math.round(workerStatus.age_seconds)}s`}</strong>
              </div>
            </div>
            {workerAlerts.length ? (
              <div className="monitor-warning-list monitor-worker-alert-list">
                {workerAlerts.map((alert) => (
                  <div className={`monitor-warning-item ${alert.level}`} key={alert.code || alert.label}>
                    <strong>{i18n.label(alert.label || alert.code)}</strong>
                    <span>{i18n.error(alert.detail || '-')}</span>
                    <small>{i18n.error(alert.action || '-')}</small>
                  </div>
                ))}
              </div>
            ) : (
              <div className="monitor-inline-note">
                <strong>OK</strong>
                <span>{t('bots.noAlertsText')}</span>
              </div>
            )}
          </>
        ) : (
          <div className="monitor-inline-note">
            <strong>{workerStatus?.is_online ? i18n.status('ONLINE') : i18n.status('OFFLINE')}</strong>
            <span>{t('worker.userStatusHelp', {}, 'User chỉ xem trạng thái vận hành chung. Log/process control chỉ dành cho Admin.')}</span>
          </div>
        )}
      </section>

      {isAdmin ? (
      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('worker.log')}</p>
            <h4>{t('worker.log')}</h4>
            <small>{i18n.error(workerStatus?.note || '-')}</small>
          </div>
          <div className="monitor-log-meta">
            <strong>{workerLogsLoading ? t('app.loading') : `${workerLogs?.count || 0}`}</strong>
            <small>{workerLogs?.log_path || workerStatus?.log_path || '-'}</small>
            <div className="monitor-log-actions">
              {isAdmin ? (
                <>
                  <div className="monitor-worker-inline-status">
                    <span className={`monitor-worker-dot ${workerStatus?.is_online ? 'on' : 'off'}`} />
                    <strong>{workerStatus?.is_online ? i18n.status('ONLINE') : i18n.status('OFFLINE')}</strong>
                  </div>
                  <button
                    className="btn btn-secondary"
                    type="button"
                    onClick={workerStatus?.is_online ? onStopWorker : onStartWorker}
                    disabled={!workerProcessControlEnabled || workerBusy || workerStatus?.status === 'starting'}
                    title={!workerProcessControlEnabled ? 'Worker is managed by Docker Compose. Use docker compose restart worker.' : undefined}
                  >
                    {workerStatus?.is_online ? t('worker.stop') : workerStatus?.status === 'starting' ? i18n.status('STARTING') : t('worker.start')}
                  </button>
                </>
              ) : null}
              <button
                className="btn btn-secondary monitor-log-clear-btn"
                type="button"
                onClick={onClearWorkerLogs}
                disabled={workerLogsLoading}
              >
                {t('worker.clearLog')}
              </button>
            </div>
          </div>
        </div>
        <div className="monitor-console-card">
          {parsedWorkerLogs.length === 0 ? (
            <div className="monitor-console-empty">
              {workerLogsLoading ? t('app.loading') : t('app.none')}
            </div>
          ) : (
            <div ref={consoleRef} className="monitor-console-content monitor-console-stream">
              {formattedWorkerLogBlocks.map(({ key, block }) => (
                <div key={key} className="monitor-console-block">
                  <div className="monitor-console-line">{block.lines[0]}</div>
                  {block.lines.slice(1).map((line) => (
                    <div key={`${key}-${line}`} className="monitor-console-line">{line}</div>
                  ))}
                </div>
              ))}
              {activeLoadingBots.length > 0 ? (
                <div className="monitor-console-loading">
                  {t('worker.observingBots')}: {activeLoadingBots.join(' | ')}
                </div>
              ) : null}
            </div>
          )}
        </div>
      </section>
      ) : null}

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <h4>{t('worker.runtime')}</h4>
          </div>
        </div>
        <div className="monitor-form-grid monitor-form-grid-wide">
          <label className="monitor-field">
            <span>{t('accounts.account')}</span>
            <select value={historyAccountId} onChange={(e) => setHistoryAccountId(e.target.value)}>
              <option value="">{t('worker.allAccounts')}</option>
              {accounts.map((account) => (
                <option key={account.account_id} value={account.account_id}>
                  {account.account_name}
                </option>
              ))}
            </select>
          </label>
          <label className="monitor-field">
            <span>{t('bots.bots')}</span>
            <select value={historyBotId} onChange={(e) => setHistoryBotId(e.target.value)}>
              <option value="">{t('worker.allBots')}</option>
              {bots.filter((bot) => !historyAccountId || bot.account_id === historyAccountId).map((bot) => (
                <option key={bot.bot_id} value={bot.bot_id}>
                  {(bot.bot_name || getStrategyLabel(bot.strategy_key))} | {bot.bot_id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('bots.bots')}</th>
                <th>{t('worker.status')}</th>
                <th>{t('worker.runtime')}</th>
                <th>{t('worker.activeOrder')}</th>
                <th className="monitor-table-wrap-text">{t('worker.noOrderReason')}</th>
                <th>{t('worker.heartbeat')}</th>
              </tr>
            </thead>
            <tbody>
              {visibleBots.length === 0 ? (
                <tr>
                  <td colSpan="6" className="monitor-empty-row">{t('worker.noBotsFilter')}</td>
                </tr>
              ) : visibleBots.map((bot) => (
                <tr key={`${bot.bot_id}-runtime`}>
                  <td>
                    <strong>{bot.bot_name || getStrategyLabel(bot.strategy_key)}</strong>
                    <div className="monitor-cell-subtext">{bot.bot_id}</div>
                  </td>
                  <td>
                    <span className={`monitor-pill ${bot.status === 'STOPPED' ? 'off' : bot.status === 'ERROR' ? 'warn' : 'ok'}`}>{i18n.status(bot.status)}</span>
                  </td>
                  <td>{i18n.label(bot.runtime_status || bot.last_action || '-')}</td>
                  <td>{getOrderState(bot)}</td>
                  <td className="monitor-table-wrap-text">{getNoOrderReason(bot)}</td>
                  <td>{formatDateTime(bot.last_heartbeat)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {selectedBot ? (
        <section className="monitor-panel-card">
          <div className="monitor-panel-head">
            <div>
              <h4>{t('worker.selectedBotDetail')}</h4>
            </div>
          </div>
          <div className="monitor-table-wrap">
            <table className="monitor-table monitor-kv-table">
              <tbody>
                <tr>
                  <td>{t('bots.bots')}</td>
                  <td>{selectedBot.bot_name || getStrategyLabel(selectedBot.strategy_key)}</td>
                </tr>
                <tr>
                  <td>{t('worker.botId')}</td>
                  <td className="monitor-table-wrap-text">{selectedBot.bot_id}</td>
                </tr>
                <tr>
                  <td>{t('accounts.account')}</td>
                  <td>{selectedAccount?.account_name || accounts.find((account) => account.account_id === selectedBot.account_id)?.account_name || selectedBot.account_id}</td>
                </tr>
                <tr>
                  <td>{t('forms.strategy')}</td>
                  <td>{getStrategyLabel(selectedBot.strategy_key)}</td>
                </tr>
                <tr>
                  <td>{t('worker.capital')}</td>
                  <td>{formatNum(selectedBot.allocated_capital_usd, 2)} USDT</td>
                </tr>
                <tr>
                  <td>{t('worker.runtime')}</td>
                  <td>{i18n.label(selectedBot.runtime_status || selectedBot.last_action || '-')}</td>
                </tr>
                <tr>
                  <td>{t('worker.heartbeat')}</td>
                  <td>{formatDateTime(selectedBot.last_heartbeat)}</td>
                </tr>
                <tr>
                  <td>{t('worker.balance')}</td>
                  <td>{formatNum(selectedBot.account_state?.balance, 2)}</td>
                </tr>
                <tr>
                  <td>{t('worker.available')}</td>
                  <td>{formatNum(selectedBot.account_state?.available_balance, 2)}</td>
                </tr>
                <tr>
                  <td>{t('worker.activeOrder')}</td>
                  <td>{getOrderState(selectedBot)}</td>
                </tr>
                <tr>
                  <td>{t('worker.noOrderReason')}</td>
                  <td className="monitor-table-wrap-text">{getNoOrderReason(selectedBot)}</td>
                </tr>
                <tr>
                  <td>{t('bots.lastError')}</td>
                  <td className="monitor-table-wrap-text">{i18n.error(selectedBot.last_error || '-')}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <h4>{t('worker.feed')}</h4>
          </div>
        </div>
        <div className="monitor-table-wrap">
          {runtimeEvents.length === 0 ? (
            <div className="monitor-empty-card">{t('worker.noEvents')}</div>
          ) : (
            <table className="monitor-table">
              <thead>
                <tr>
                  <th>{t('bots.bots')}</th>
                  <th>{t('worker.event')}</th>
                  <th className="monitor-table-wrap-text">{t('logs.message')}</th>
                  <th>{t('worker.time')}</th>
                </tr>
              </thead>
              <tbody>
                {runtimeEvents.map((event) => (
                  <tr key={event.key}>
                    <td>{event.bot_name}</td>
                    <td>{i18n.label(event.event_type || 'EVENT')}</td>
                    <td className="monitor-table-wrap-text">{i18n.error(event.message || '-')}</td>
                    <td>{formatDateTime(event.created_at)} | {event.bot_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  )
}
