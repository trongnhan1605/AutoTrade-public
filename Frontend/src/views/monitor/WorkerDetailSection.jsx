import React from 'react'
import { useI18n } from './i18n'

export default function WorkerDetailSection({
  workerStatus,
  bots,
  accounts,
  tradeHistory,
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
  timezoneLabel,
}) {
  const i18n = useI18n()
  const { t } = i18n
  const getDisplayQuantity = (order) => {
    const executedQty = Number(order?.executed_qty)
    if (Number.isFinite(executedQty) && executedQty > 0) return order.executed_qty
    return order?.orig_qty ?? order?.executed_qty
  }
  const selectedBot = bots.find((bot) => bot.bot_id === historyBotId) || null
  const selectedAccount = accounts.find((account) => account.account_id === historyAccountId) || null

  return (
    <div className="monitor-section-stack">
      <section className="monitor-health-grid">
        <article className="monitor-stat-card">
          <span className="monitor-stat-label">{t('overview.worker')}</span>
          <strong>{workerStatus?.is_online ? i18n.status('ONLINE') : i18n.status('OFFLINE')}</strong>
          <small>{i18n.status(workerStatus?.status || 'UNKNOWN')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-label">{t('worker.orders')}</span>
          <strong>{filteredTradeHistory.length}</strong>
          <small>{t('worker.filterResultHelp')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-label">{t('bots.bots')}</span>
          <strong>{selectedBot ? 1 : bots.length}</strong>
          <small>{selectedBot ? t('worker.viewingSelectedBot') : t('worker.totalBotsExisting')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-label">{t('accounts.account')}</span>
          <strong>{selectedAccount ? selectedAccount.account_name : t('app.all')}</strong>
          <small>{timezoneLabel}</small>
        </article>
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('overview.worker')}</p>
            <h4>{t('worker.runtimeDetail')}</h4>
            <small>{timezoneLabel}</small>
          </div>
        </div>

        {selectedBot ? (
          <div className="monitor-runtime-grid">
            <article className="monitor-runtime-card">
              <div className="monitor-runtime-head">
                <div>
                  <p className="monitor-panel-kicker">{t('worker.selectedBot')}</p>
                  <h4>{selectedBot.bot_name || getStrategyLabel(selectedBot.strategy_key)}</h4>
                </div>
                <span className={`monitor-pill ${selectedBot.status === 'STOPPED' ? 'off' : selectedBot.status === 'ERROR' ? 'warn' : 'ok'}`}>
                  {i18n.status(selectedBot.status)}
                </span>
              </div>
              <div className="monitor-runtime-id">{selectedBot.bot_id}</div>
              <div className="monitor-runtime-kv">
                <span>{t('forms.strategy')}</span>
                <strong>{getStrategyLabel(selectedBot.strategy_key)}</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.capital')}</span>
                <strong>{formatNum(selectedBot.allocated_capital_usd, 2)} USDT</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.runtime')}</span>
                <strong>{i18n.label(selectedBot.runtime_status || selectedBot.last_action || '-')}</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.heartbeat')}</span>
                <strong>{formatDateTime(selectedBot.last_heartbeat)}</strong>
              </div>
            </article>

            <article className="monitor-runtime-card">
              <div className="monitor-runtime-head">
                <div>
                  <p className="monitor-panel-kicker">{t('worker.accountState')}</p>
                  <h4>{accounts.find((account) => account.account_id === selectedBot.account_id)?.account_name || selectedBot.account_id}</h4>
                </div>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.balance')}</span>
                <strong>{formatNum(selectedBot.account_state?.balance, 2)}</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.available')}</span>
                <strong>{formatNum(selectedBot.account_state?.available_balance, 2)}</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('worker.activeOrder')}</span>
                <strong>{selectedBot.active_order_id ? `${selectedBot.active_order_id} | ${selectedBot.active_order_status || '-'}` : '-'}</strong>
              </div>
              <div className="monitor-runtime-kv">
                <span>{t('bots.lastError')}</span>
                <strong>{i18n.error(selectedBot.last_error || '-')}</strong>
              </div>
            </article>
          </div>
        ) : (
          <div className="monitor-inline-note">
            <strong>{t('worker.noSelectedBotTitle')}</strong>
            <span>{t('worker.noSelectedBotHelp')}</span>
          </div>
        )}
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('worker.history')}</p>
            <h4>{t('worker.orderHistory')}</h4>
            <small>{timezoneLabel}</small>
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
            <span>Bot</span>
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

          <label className="monitor-field">
            <span>{t('worker.search')}</span>
            <input type="text" value={historySearch} onChange={(e) => setHistorySearch(e.target.value)} placeholder={t('worker.orderIdSearchPlaceholder')} />
          </label>
        </div>

        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('bots.bots')}</th>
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
                  <td colSpan="7" className="monitor-empty-row">{t('worker.loadingHistory')}</td>
                </tr>
              ) : filteredTradeHistory.length === 0 ? (
                <tr>
                  <td colSpan="7" className="monitor-empty-row">{t('worker.noOrdersFilter')}</td>
                </tr>
              ) : filteredTradeHistory.map((order) => (
                <tr key={`${order.account_id}-${order.order_id}-${order.client_order_id || 'na'}`}>
                  <td>
                    <strong>{order.strategy_key ? getStrategyLabel(order.strategy_key) : order.bot_id?.slice(0, 8) || '-'}</strong>
                    <div className="monitor-cell-subtext">{order.account_name}</div>
                  </td>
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

        {!historyLoading && tradeHistory.length > 0 && filteredTradeHistory.length !== tradeHistory.length ? (
          <div className="monitor-inline-note">
            <strong>{t('worker.filteredResults')}</strong>
            <span>{t('worker.filteredResultsShown', { shown: filteredTradeHistory.length, total: tradeHistory.length })}</span>
          </div>
        ) : null}
      </section>
    </div>
  )
}
