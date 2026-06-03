import React from 'react'
import ActionIconButton from './ActionIconButton'
import { useI18n } from './i18n'

export default function UsersSection({
  users,
  setUserForm,
  setShowCreateUserModal,
  selectUser,
  deleteUser,
  toggleUser,
  defaultUserForm,
  formatDateTime,
  timezoneLabel,
}) {
  const i18n = useI18n()
  const { t } = i18n
  return (
    <div className="monitor-section-stack">
      <section className="monitor-panel-card">
        <div className="monitor-panel-head">
          <div>
            <p className="monitor-panel-kicker">{t('users.panelKicker')}</p>
            <h4>{t('users.title')}</h4>
            <small>{timezoneLabel}</small>
          </div>
          <ActionIconButton
            icon="plus"
            title={t('users.add')}
            onClick={() => {
              setUserForm(defaultUserForm)
              setShowCreateUserModal(true)
            }}
            tone="success"
          />
        </div>
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>{t('forms.username')}</th>
                <th>{t('forms.fullName')}</th>
                <th>{t('users.role')}</th>
                <th>{t('users.status')}</th>
                <th>{t('users.lastLogin')}</th>
                <th>{t('users.action')}</th>
              </tr>
            </thead>
            <tbody>
              {users.length === 0 ? (
                <tr>
                  <td colSpan="6" className="monitor-empty-row">{t('users.noUsers')}</td>
                </tr>
              ) : users.map((user) => (
                <tr key={user.user_id}>
                  <td>{user.username}</td>
                  <td>{user.full_name}</td>
                  <td>{user.role}</td>
                  <td>
                    <span className={`monitor-pill ${user.is_active ? 'ok' : 'off'}`}>
                      {user.is_active ? t('users.active') : t('users.disabled')}
                    </span>
                  </td>
                  <td>{formatDateTime(user.last_login_at)}</td>
                  <td>
                    <div className="monitor-table-actions">
                      <ActionIconButton icon="edit" title={t('users.edit')} onClick={() => selectUser(user)} />
                      <ActionIconButton icon="delete" title={t('users.delete')} onClick={() => deleteUser(user)} disabled={user.role === 'ADMIN'} tone="danger" />
                      <ActionIconButton icon={user.is_active ? 'lock' : 'unlock'} title={user.is_active ? t('users.disable') : t('users.enable')} onClick={() => toggleUser(user)} disabled={user.role === 'ADMIN'} tone={user.is_active ? 'warning' : 'success'} />
                    </div>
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
