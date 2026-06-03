import React from 'react'
import { useI18n } from './i18n'

export default function LogsSection({ auditLogs, formatDateTime, timezoneLabel }) {
  const { t } = useI18n()
  return (
    <div className="monitor-section-stack">
      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('logs.panelKicker')}</p>
            <h4>{t('logs.title')}</h4>
            <small>{timezoneLabel}</small>
          </div>
        </div>
        <div className="monitor-inline-note">
          <strong>{t('app.admin')}</strong>
          <span>{t('logs.help')}</span>
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('logs.time')}</th>
                <th>{t('logs.user')}</th>
                <th>{t('users.role')}</th>
                <th>{t('logs.action')}</th>
                <th>{t('logs.target')}</th>
                <th>{t('logs.message')}</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              {auditLogs.length === 0 ? (
                <tr>
                  <td colSpan="7" className="monitor-empty-row">{t('logs.noLogs')}</td>
                </tr>
              ) : auditLogs.map((log) => (
                <tr key={log.log_id}>
                  <td>{formatDateTime(log.created_at)}</td>
                  <td>{log.actor_username || '-'}</td>
                  <td>{log.actor_role || '-'}</td>
                  <td>{log.action_type || log.action || '-'}</td>
                  <td>{log.resource_type || '-'} {log.resource_id ? `| ${log.resource_id}` : ''}</td>
                  <td>{log.message || '-'}</td>
                  <td>{log.ip_address || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
