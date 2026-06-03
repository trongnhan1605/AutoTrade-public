import React from 'react'
import { Activity, AlertTriangle, CheckCircle, Wallet } from 'lucide-react'
import ActionIconButton from './ActionIconButton'
import { useI18n } from './i18n'

export default function AccountsSection({
  accounts,
  formatNum,
  formatDateTime,
  selectAccount,
  toggleAccount,
  deleteAccount,
  setAccountForm,
  setShowCreateAccountModal,
  defaultAccountForm,
}) {
  const i18n = useI18n()
  const { t } = i18n
  const activeAccounts = accounts.filter((account) => account.is_active).length
  const syncErrors = accounts.filter((account) => account.balance_error).length
  const syncedAccounts = accounts.filter((account) => account.is_active && !account.balance_error).length

  return (
    <div className="monitor-section-stack">
      <section className="monitor-health-grid">
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Wallet />
          </span>
          <span className="monitor-stat-label">{t('accounts.total')}</span>
          <strong>{accounts.length}</strong>
          <small>{t('accounts.totalHelp')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <Activity />
          </span>
          <span className="monitor-stat-label">{t('accounts.active')}</span>
          <strong>{activeAccounts}</strong>
          <small>{t('accounts.activeHelp')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <CheckCircle />
          </span>
          <span className="monitor-stat-label">{t('accounts.synced')}</span>
          <strong>{syncedAccounts}</strong>
          <small>{t('accounts.syncedHelp')}</small>
        </article>
        <article className="monitor-stat-card">
          <span className="monitor-stat-icon" aria-hidden="true">
            <AlertTriangle />
          </span>
          <span className="monitor-stat-label">{t('accounts.errors')}</span>
          <strong>{syncErrors}</strong>
          <small>{t('accounts.errorsHelp')}</small>
        </article>
      </section>

      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('accounts.panelKicker')}</p>
            <h4>{t('accounts.managed')}</h4>
          </div>
          <ActionIconButton
            icon="plus"
            title={t('accounts.add')}
            onClick={() => {
              setAccountForm(defaultAccountForm)
              setShowCreateAccountModal(true)
            }}
            tone="success"
          />
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table monitor-accounts-table">
            <thead>
              <tr>
                <th className="monitor-account-col">{t('accounts.account')}</th>
                <th>{t('accounts.balance')}</th>
                <th>{t('accounts.status')}</th>
                <th>{t('accounts.sync')}</th>
                <th>{t('accounts.action')}</th>
              </tr>
            </thead>
            <tbody>
              {accounts.length === 0 ? (
                <tr>
                  <td colSpan="5" className="monitor-empty-row">{t('accounts.noAccounts')}</td>
                </tr>
              ) : accounts.map((account) => (
                <tr key={account.account_id}>
                  <td className="monitor-account-col">
                    <strong>{account.account_name}</strong>
                    <div className="monitor-cell-subtext">{String(account.exchange || 'BINGX').toUpperCase()} · {t('accounts.realTrade')}</div>
                  </td>
                  <td>
                    <strong>{formatNum(account.balance_total, 2)}</strong>
                    <div className="monitor-cell-subtext">{t('accounts.available')} {formatNum(account.balance_available, 2)}</div>
                  </td>
                  <td>
                    <span className={`monitor-pill ${account.is_active ? 'ok' : 'off'}`}>
                      {account.is_active ? t('accounts.activeStatus') : t('accounts.disabledStatus')}
                    </span>
                  </td>
                  <td>
                    {account.balance_error ? (
                      <>
                        <span className="monitor-pill warn">{t('accounts.syncError')}</span>
                        <div className="monitor-cell-subtext">{i18n.error(account.balance_error)}</div>
                      </>
                    ) : (
                      <>
                        <strong>{formatDateTime(account.balance_updated_at)}</strong>
                        <div className="monitor-cell-subtext">{t('accounts.equityUpdated')}</div>
                      </>
                    )}
                  </td>
                  <td>
                    <div className="monitor-table-actions">
                      <ActionIconButton
                        icon="edit"
                        title={t('accounts.edit')}
                        onClick={() => selectAccount(account)}
                      />
                      <ActionIconButton
                        icon={account.is_active ? 'lock' : 'unlock'}
                        title={account.is_active ? t('accounts.disable') : t('accounts.enable')}
                        onClick={() => toggleAccount(account)}
                        tone={account.is_active ? 'warning' : 'success'}
                      />
                      <ActionIconButton
                        icon="delete"
                        title={t('accounts.delete', {}, 'Xóa tài khoản')}
                        onClick={() => deleteAccount(account)}
                        tone="danger"
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {syncErrors > 0 ? (
          <div className="monitor-inline-note monitor-inline-note-warning">
            <strong>{t('accounts.hasSyncError')}</strong>
            <span>
              {accounts.filter((account) => account.balance_error).map((account) => `${account.account_name}: ${i18n.error(account.balance_error)}`).join(' | ')}
            </span>
          </div>
        ) : null}
      </section>
    </div>
  )
}
