import React from 'react'
import { AlertTriangle, BarChart3, Copy, Database } from 'lucide-react'
import { toast } from '../../utils/toastNotification'
import { useI18n } from './i18n'

const PROVIDERS = ['bingx', 'binance', 'bitget']
const INTERVALS = ['5m', '15m', '1h', '4h', '1d', '1w']

export default function DataHealthSection({
  dataHealth,
  dataHealthLoading,
  dataHealthFilters,
  setDataHealthFilters,
  refreshDataHealth,
  backfillDataGap,
  formatNum,
}) {
  const i18n = useI18n()
  const { t } = i18n
  const [backfillingGapKey, setBackfillingGapKey] = React.useState('')
  const health = dataHealth || {}
  const syncState = health.sync_state || null
  const statusTone = health.status === 'OK' ? 'ok' : health.status === 'GAP' ? 'warn' : 'off'
  const canBackfillGaps = (
    String(dataHealthFilters.provider || health.provider || '').toLowerCase() === 'binance'
    && ['5m', '15m'].includes(String(dataHealthFilters.interval || health.interval || ''))
  )

  const updateFilter = (field, value) => {
    setDataHealthFilters((prev) => ({ ...prev, [field]: value }))
  }

  const getGapKey = (gap, index) => `${gap.after || 'na'}-${gap.before || 'na'}-${index}`

  const handleBackfillGap = async (gap, index) => {
    if (!backfillDataGap || !canBackfillGaps) return
    const key = getGapKey(gap, index)
    setBackfillingGapKey(key)
    try {
      const result = await backfillDataGap(gap)
      toast.success(t('toast.gapBackfilled', { rows: result.rows_saved ?? 0 }))
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setBackfillingGapKey('')
    }
  }

  return (
    <div className="monitor-section-stack">
      <section className="monitor-health-grid">
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><Database /></span>
          <span className="monitor-stat-label">{t('data.status')}</span>
          <strong className="monitor-stat-value-sm">{dataHealthLoading ? i18n.status('LOADING') : i18n.status(health.status || '-')}</strong>
          <small>{health.provider || dataHealthFilters.provider} / {health.interval || dataHealthFilters.interval}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><BarChart3 /></span>
          <span className="monitor-stat-label">{t('data.candles')}</span>
          <strong>{formatNum(health.count, 0)}</strong>
          <small>{t('data.actualRows')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><AlertTriangle /></span>
          <span className="monitor-stat-label">{t('data.missing')}</span>
          <strong>{formatNum(health.missing_count, 0)}</strong>
          <small>{t('data.expected')} {formatNum(health.expected_count, 0)}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true"><Copy /></span>
          <span className="monitor-stat-label">{t('data.duplicates')}</span>
          <strong>{formatNum(health.duplicate_count, 0)}</strong>
          <small>{t('data.duplicateHelp')}</small>
        </article>
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('data.marketData')}</p>
            <h4>{t('data.health')}</h4>
          </div>
          <span className={`monitor-pill ${statusTone}`}>{i18n.status(health.status || 'UNKNOWN')}</span>
        </div>

        <div className="monitor-data-toolbar">
          <label className="monitor-field">
            <span>{t('data.provider')}</span>
            <select value={dataHealthFilters.provider} onChange={(event) => updateFilter('provider', event.target.value)}>
              {PROVIDERS.map((provider) => <option key={provider} value={provider}>{provider}</option>)}
            </select>
          </label>
          <label className="monitor-field">
            <span>{t('data.interval')}</span>
            <select value={dataHealthFilters.interval} onChange={(event) => updateFilter('interval', event.target.value)}>
              {INTERVALS.map((interval) => <option key={interval} value={interval}>{interval}</option>)}
            </select>
          </label>
          <label className="monitor-field">
            <span>{t('data.symbol')}</span>
            <input type="text" value={dataHealthFilters.symbol} onChange={(event) => updateFilter('symbol', event.target.value.toUpperCase())} />
          </label>
          <button className="btn btn-secondary" type="button" onClick={() => refreshDataHealth()} disabled={dataHealthLoading}>
            {dataHealthLoading ? t('app.loading') : t('app.refresh')}
          </button>
        </div>

        <div className="monitor-data-range">
          <div>
            <span>{t('data.firstCandle')}</span>
            <strong>{health.min_time || '-'}</strong>
          </div>
          <div>
            <span>{t('data.lastCandle')}</span>
            <strong>{health.max_time || '-'}</strong>
          </div>
        </div>

        <div className="monitor-data-sync-state">
          <div>
            <span>{t('data.syncState')}</span>
            <strong>{syncState?.last_status || '-'}</strong>
            <small>{syncState?.last_finished_at || syncState?.updated_at || health.sync_state_error || '-'}</small>
          </div>
          <div>
            <span>Slot</span>
            <strong>{syncState?.last_slot || '-'}</strong>
            <small>Rows {formatNum(syncState?.last_rows, 0)}</small>
          </div>
          <div>
            <span>{t('bots.lastError')}</span>
            <strong>{syncState?.last_error || health.sync_state_error || '-'}</strong>
            <small>{t('data.syncState')}</small>
          </div>
        </div>

        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('data.after')}</th>
                <th>{t('data.before')}</th>
                <th>{t('data.missing')}</th>
                <th>{t('overview.action')}</th>
              </tr>
            </thead>
            <tbody>
              {dataHealthLoading ? (
                <tr><td colSpan="4" className="monitor-empty-row">{t('app.loading')}</td></tr>
              ) : (health.gaps || []).length === 0 ? (
                <tr><td colSpan="4" className="monitor-empty-row">{t('data.noData')}</td></tr>
              ) : health.gaps.map((gap, index) => (
                <tr key={`${gap.after}-${gap.before}-${index}`}>
                  <td>{gap.after}</td>
                  <td>{gap.before}</td>
                  <td>{formatNum(gap.missing_count, 0)}</td>
                  <td>
                    <button
                      className="btn btn-secondary"
                      type="button"
                      onClick={() => handleBackfillGap(gap, index)}
                      disabled={!canBackfillGaps || Boolean(backfillingGapKey)}
                      title={canBackfillGaps ? t('data.backfillGap') : t('data.backfillUnsupported')}
                    >
                      {backfillingGapKey === getGapKey(gap, index) ? t('data.backfilling') : t('data.backfillGap')}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
