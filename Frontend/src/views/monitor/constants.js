export const defaultAccountForm = {
  account_name: '',
  exchange: 'BINGX',
  api_key: '',
  api_secret: '',
  notes: '',
}

export const defaultAccountEditForm = {
  account_name: '',
  api_key_masked: '',
  api_secret_masked: '********',
  api_key: '',
  api_secret: '',
  notes: '',
  is_active: true,
}

export const defaultBotForm = {
  bot_name: '',
  account_id: '',
  strategy_key: '',
  symbol: 'BTCUSDT',
  allocated_capital_usd: 1000,
  notes: '',
}

export const defaultBotEditForm = {
  bot_name: '',
  allocated_capital_usd: 1000,
}

export const defaultUserForm = {
  username: '',
  full_name: '',
  password: '',
  role: 'USER',
  is_active: true,
}

export const defaultUserEditForm = {
  username: '',
  full_name: '',
  password: '',
  role: 'USER',
  is_active: true,
}

export const defaultPasswordForm = {
  current_password: '',
  new_password: '',
  confirm_password: '',
}

export function getMonitorSections(isAdmin, t = (key, _params, fallback) => fallback || key) {
  if (!isAdmin) {
    return []
  }

  return [
    { id: 'overview', label: t('nav.overview'), caption: t('nav.overviewCaption') },
    { id: 'users', label: t('nav.users'), caption: t('nav.usersCaption') },
    { id: 'accounts', label: t('nav.accounts'), caption: t('nav.accountsCaption') },
    { id: 'strategies', label: t('strategies.title'), caption: t('strategies.panelKicker') },
    { id: 'bots', label: t('nav.bots'), caption: t('nav.botsCaption') },
    { id: 'data', label: t('nav.data'), caption: t('nav.dataCaption') },
    { id: 'worker', label: t('nav.worker'), caption: t('nav.workerCaption') },
    { id: 'logs', label: t('nav.logs'), caption: t('nav.logsCaption') },
  ]
}
