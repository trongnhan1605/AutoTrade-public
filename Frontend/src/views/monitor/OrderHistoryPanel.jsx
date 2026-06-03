import React from 'react'
import { useI18n } from './i18n'

function getDisplayQuantity(order) {
  const executedQty = Number(order?.executed_qty)
  if (Number.isFinite(executedQty) && executedQty > 0) return order.executed_qty
  return order?.orig_qty ?? order?.executed_qty
}

export default function OrderHistoryPanel({
  accounts,
  bots,
  filteredTradeHistory,
  historyLoading,
  historyAccountId,
  setHistoryAccountId,
  historyBotId,
  setHistoryBotId,
  historyStatus,
  setHistoryStatus,
  historySide,
  setHistorySide,
  historySymbol,
  setHistorySymbol,
  historySearch,
  setHistorySearch,
  getStrategyLabel,
  formatNum,
  formatDateTime,
  title,
  subtitle,
}) {
  const i18n = useI18n()
  const { t } = i18n

  return (
    <section className="monitor-panel-card">
      <div className="monitor-panel-head">
        <div>
          <p className="monitor-panel-kicker">{t('accounts.account')}</p>
          <h4>{title || t('worker.history')}</h4>
          {subtitle ? <small>{subtitle}</small> : null}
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
        <label className="monitor-field">
          <span>{t('worker.status')}</span>
          <select value={historyStatus} onChange={(e) => setHistoryStatus(e.target.value)}>
            <option value="">{t('worker.allStatus')}</option>
            <option value="NEW">{i18n.status('NEW')}</option>
            <option value="PARTIALLY_FILLED">{i18n.status('PARTIALLY_FILLED')}</option>
            <option value="FILLED">{i18n.status('FILLED')}</option>
            <option value="CANCELED">{i18n.status('CANCELED')}</option>
            <option value="CANCELLED">{i18n.status('CANCELLED')}</option>
            <option value="EXPIRED">{i18n.status('EXPIRED')}</option>
            <option value="REJECTED">{i18n.status('REJECTED')}</option>
          </select>
        </label>
        <label className="monitor-field">
          <span>{t('bots.side')}</span>
          <select value={historySide} onChange={(e) => setHistorySide(e.target.value)}>
            <option value="">{t('worker.allSide')}</option>
            <option value="BUY">{i18n.status('BUY')}</option>
            <option value="SELL">{i18n.status('SELL')}</option>
          </select>
        </label>
        <label className="monitor-field">
          <span>{t('data.symbol')}</span>
          <input type="text" value={historySymbol} onChange={(e) => setHistorySymbol(e.target.value.toUpperCase())} placeholder="BTCUSDT" />
        </label>
        <label className="monitor-field monitor-field-full">
          <span>{t('worker.search')}</span>
          <input type="text" value={historySearch} onChange={(e) => setHistorySearch(e.target.value)} placeholder={t('worker.orderIdSearchPlaceholder')} />
        </label>
      </div>
      <div className="monitor-table-wrap">
        <table className="monitor-table">
          <thead>
            <tr>
              <th>{t('bots.bots')}</th>
              <th>{t('accounts.account')}</th>
              <th>{t('bots.order')}</th>
              <th>{t('bots.side')}</th>
              <th>{t('worker.status')}</th>
              <th>{t('bots.priceQty')}</th>
              <th>{t('bots.type')}</th>
              <th>{t('bots.updated')}</th>
            </tr>
          </thead>
          <tbody>
            {historyLoading ? (
              <tr>
                <td colSpan="8" className="monitor-empty-row">{t('worker.loadingHistory')}</td>
              </tr>
            ) : filteredTradeHistory.length === 0 ? (
              <tr>
                <td colSpan="8" className="monitor-empty-row">{t('worker.noOrdersFilter')}</td>
              </tr>
            ) : filteredTradeHistory.map((order) => (
              <tr key={`${order.account_id}-${order.order_id}-${order.client_order_id || 'na'}`}>
                <td>
                  <strong>{order.strategy_key ? getStrategyLabel(order.strategy_key) : order.bot_id?.slice(0, 8) || '-'}</strong>
                  <div className="monitor-cell-subtext">{order.bot_id || '-'}</div>
                </td>
                <td>{order.account_name || order.account_id}</td>
                <td>
                  <strong>{order.order_id}</strong>
                  <div className="monitor-cell-subtext">{order.client_order_id || '-'}</div>
                </td>
                <td>{i18n.status(order.side || '-')}</td>
                <td>
                  <span className={`monitor-pill ${order.status === 'FILLED' ? 'ok' : ['CANCELED', 'CANCELLED', 'EXPIRED', 'REJECTED'].includes(order.status) ? 'off' : 'warn'}`}>
                    {i18n.status(order.status || '-')}
                  </span>
                </td>
                <td>
                  <strong>{formatNum(order.avg_price ?? order.price, 2)}</strong>
                  <div className="monitor-cell-subtext">{t('bots.qty')} {formatNum(getDisplayQuantity(order), 4)}</div>
                </td>
                <td>{order.type || '-'}</td>
                <td>{formatDateTime(order.update_time)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
