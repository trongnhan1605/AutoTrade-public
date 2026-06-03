import React, { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from '../utils/toastNotification'
import {
  defaultAccountForm,
  defaultAccountEditForm,
  defaultBotForm,
  defaultBotEditForm,
  defaultPasswordForm,
  defaultUserEditForm,
  defaultUserForm,
  getMonitorSections,
} from './monitor/constants'
import {
  fetchWorkerStatus,
  fetchWorkerLogs,
  clearWorkerLogs,
  fetchMonitorAuditLogs,
  fetchMarketDataHealth,
  fetchMonitorJson,
  fetchMonitorTradeHistory,
  fetchMonitorUnmanagedOrders,
  fetchLivePerformance,
  archiveLiveBot,
  backfillMarketDataGap,
  resumeLiveBot,
  startWorker,
  stopWorker,
} from './monitor/api'
import AccountsSection from './monitor/AccountsSection'
import BotsSection from './monitor/BotsSection'
import DataHealthSection from './monitor/DataHealthSection'
import LogsSection from './monitor/LogsSection'
import OverviewSection from './monitor/OverviewSection'
import OrderHistoryPanel from './monitor/OrderHistoryPanel'
import StrategiesSection from './monitor/StrategiesSection'
import UsersSection from './monitor/UsersSection'
import WorkerSection from './monitor/WorkerSection'
import { createI18n, DashboardI18nProvider, LANGUAGES } from './monitor/i18n'
import { STRATEGY_ALIAS_STORAGE_KEY, buildDefaultStrategyLabel, loadStrategyAliases } from './monitor/strategyAliases'
import './MonitorStep.css'

export default function MonitorStep({ apiUrl, currentUser, onLogout, onUnauthorized, onBackHome }) {
  const API_URL = apiUrl || import.meta.env.VITE_API_URL || window.location.origin
  const isAdmin = currentUser?.role === 'ADMIN'
  const [language, setLanguage] = useState(() => window.localStorage.getItem('autotrade.language') || 'vi')
  const i18n = useMemo(() => createI18n(language), [language])
  const { t } = i18n
  const sections = useMemo(() => getMonitorSections(isAdmin, t), [isAdmin, t])

  const [overview, setOverview] = useState(null)
  const [accounts, setAccounts] = useState([])
  const [strategies, setStrategies] = useState([])
  const [bots, setBots] = useState([])
  const [users, setUsers] = useState([])
  const [auditLogs, setAuditLogs] = useState([])
  const [tradeHistory, setTradeHistory] = useState([])
  const [unmanagedOrders, setUnmanagedOrders] = useState([])
  const [unmanagedOrderErrors, setUnmanagedOrderErrors] = useState([])
  const [unmanagedOrderSource, setUnmanagedOrderSource] = useState({ source: '', sourceEndpoint: '', fetchedAt: '' })
  const [performance, setPerformance] = useState(null)
  const [workerStatus, setWorkerStatus] = useState(null)
  const [workerLogs, setWorkerLogs] = useState({ lines: [], count: 0, limit: 120, log_path: '' })
  const [workerLogsLoading, setWorkerLogsLoading] = useState(false)
  const [workerBusy, setWorkerBusy] = useState(false)
  const [dataHealth, setDataHealth] = useState(null)
  const [dataHealthLoading, setDataHealthLoading] = useState(false)
  const [dataHealthFilters, setDataHealthFilters] = useState({ provider: 'bingx', symbol: 'BTCUSDT', interval: '15m' })
  const [historyLoading, setHistoryLoading] = useState(false)
  const [unmanagedOrdersLoading, setUnmanagedOrdersLoading] = useState(false)
  const [botActionBusyId, setBotActionBusyId] = useState('')
  const [showArchivedBots, setShowArchivedBots] = useState(false)
  const [strategyAliases, setStrategyAliases] = useState(loadStrategyAliases)
  const [activeSection, setActiveSection] = useState('overview')
  const [accountForm, setAccountForm] = useState(defaultAccountForm)
  const [accountEditForm, setAccountEditForm] = useState(defaultAccountEditForm)
  const [botForm, setBotForm] = useState(defaultBotForm)
  const [botEditForm, setBotEditForm] = useState(defaultBotEditForm)
  const [userForm, setUserForm] = useState(defaultUserForm)
  const [userEditForm, setUserEditForm] = useState(defaultUserEditForm)
  const [passwordForm, setPasswordForm] = useState(defaultPasswordForm)
  const [selectedAccountId, setSelectedAccountId] = useState('')
  const [selectedBotId, setSelectedBotId] = useState('')
  const [selectedUserId, setSelectedUserId] = useState('')
  const [historyAccountId, setHistoryAccountId] = useState('')
  const [historyBotId, setHistoryBotId] = useState('')
  const [historyStatus, setHistoryStatus] = useState('FILLED')
  const [historySide, setHistorySide] = useState('')
  const [historySymbol, setHistorySymbol] = useState('BTCUSDT')
  const [historySearch, setHistorySearch] = useState('')
  const [showCreateAccountModal, setShowCreateAccountModal] = useState(false)
  const [showEditAccountModal, setShowEditAccountModal] = useState(false)
  const [showCreateBotModal, setShowCreateBotModal] = useState(false)
  const [showEditBotModal, setShowEditBotModal] = useState(false)
  const [showCreateUserModal, setShowCreateUserModal] = useState(false)
  const [showEditUserModal, setShowEditUserModal] = useState(false)
  const [showAccountMenu, setShowAccountMenu] = useState(false)
  const [showProfileModal, setShowProfileModal] = useState(false)
  const [showPasswordModal, setShowPasswordModal] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const latestLoadRef = useRef(0)
  const latestHistoryLoadRef = useRef(0)
  const latestLogsLoadRef = useRef(0)
  const accountMenuRef = useRef(null)

  const formatNum = (value, decimals = 2) => {
    return i18n.formatCompactNumber(value, decimals)
  }

  const changeLanguage = (nextLanguage) => {
    setLanguage(nextLanguage)
    window.localStorage.setItem('autotrade.language', nextLanguage)
  }

  const loadDashboard = async () => {
    const requestId = latestLoadRef.current + 1
    latestLoadRef.current = requestId
    try {
      const [dashboardResult, accountsResult, strategiesResult, botsResult, workerResult] = await Promise.allSettled([
        fetchMonitorJson({ url: `${API_URL}/api/live/dashboard`, onUnauthorized }),
        fetchMonitorJson({ url: `${API_URL}/api/live/accounts?include_inactive=true`, onUnauthorized }),
        fetchMonitorJson({ url: `${API_URL}/api/live/strategies${isAdmin ? '?include_inactive=true' : ''}`, onUnauthorized }),
        fetchMonitorJson({ url: `${API_URL}/api/live/bots?include_archived=true`, onUnauthorized }),
        fetchWorkerStatus({ apiUrl: API_URL, onUnauthorized }),
      ])
      if (latestLoadRef.current !== requestId) {
        return
      }

      const criticalErrors = [dashboardResult, accountsResult, strategiesResult, botsResult]
        .filter((result) => result.status === 'rejected')
        .map((result) => result.reason?.message || 'Unknown error')

      if (criticalErrors.length > 0) {
        throw new Error(criticalErrors[0])
      }

      const dashboardData = dashboardResult.value || {}
      const accountsData = accountsResult.value || {}
      const strategiesData = strategiesResult.value || {}
      const botsData = botsResult.value || {}
      const workerData = workerResult.status === 'fulfilled' ? workerResult.value : null
      const nextAccounts = accountsData.accounts || []
      const nextStrategies = strategiesData.strategies || []
      const nextUsers = users

      setOverview(dashboardData)
      setAccounts(nextAccounts)
      setStrategies(nextStrategies)
      setBots(botsData.bots || [])
      setWorkerStatus(workerData)
      setUsers(nextUsers)

      fetchLivePerformance({ apiUrl: API_URL, onUnauthorized })
        .then((performanceData) => {
          if (latestLoadRef.current !== requestId) return
          setPerformance(performanceData)
        })
        .catch(() => {
          if (latestLoadRef.current !== requestId) return
          setPerformance(null)
        })

      const nextSelectedUser = nextUsers.find((user) => user.user_id === selectedUserId) || null
      if (!nextSelectedUser) {
        setSelectedUserId('')
        if (!showEditUserModal) {
          setUserEditForm(defaultUserEditForm)
        }
      } else {
        setUserEditForm((prev) => {
          if (!showEditUserModal) {
            return {
              username: nextSelectedUser.username || '',
              full_name: nextSelectedUser.full_name || '',
              password: '',
              role: nextSelectedUser.role || 'USER',
              is_active: Boolean(nextSelectedUser.is_active),
            }
          }
          return prev
        })
      }

      const nextSelectedAccount = nextAccounts.find((account) => account.account_id === selectedAccountId) || null
      if (!nextSelectedAccount) {
        setSelectedAccountId('')
        if (!showEditAccountModal) {
          setAccountEditForm(defaultAccountEditForm)
        }
      } else if (!showEditAccountModal) {
        setAccountEditForm({
          account_name: nextSelectedAccount.account_name || '',
          api_key_masked: nextSelectedAccount.api_key_masked || '',
          api_secret_masked: '********',
          api_key: '',
          api_secret: '',
          notes: nextSelectedAccount.notes || '',
          is_active: Boolean(nextSelectedAccount.is_active),
        })
      }

      const nextSelectedBot = (botsData.bots || []).find((bot) => bot.bot_id === selectedBotId) || null
      if (!nextSelectedBot) {
        setSelectedBotId('')
        if (!showEditBotModal) {
          setBotEditForm(defaultBotEditForm)
        }
      } else if (!showEditBotModal) {
        setBotEditForm({
          bot_name: nextSelectedBot.bot_name || '',
          allocated_capital_usd: Number(nextSelectedBot.allocated_capital_usd || 0),
        })
      }

      setBotForm((prev) => ({
        ...prev,
        account_id: prev.account_id || nextAccounts[0]?.account_id || '',
        strategy_key: prev.strategy_key || nextStrategies.find((strategy) => strategy.is_active && strategy.is_live_ready)?.strategy_key || '',
      }))

      if (isAdmin) {
        fetchMonitorJson({ url: `${API_URL}/api/admin/users`, onUnauthorized })
          .then((data) => {
            if (latestLoadRef.current !== requestId) return
            const loadedUsers = data.users || []
            setUsers(loadedUsers)
          })
          .catch((error) => {
            if (latestLoadRef.current !== requestId) return
            toast.error(t('toast.loadUsersFailed', { message: error.message }))
          })
      }
    } catch (error) {
      if (latestLoadRef.current !== requestId) {
        return
      }
      toast.error(t('toast.loadDashboardFailed', { message: error.message }))
    }
  }

  const loadTradeHistory = async () => {
    const requestId = latestHistoryLoadRef.current + 1
    latestHistoryLoadRef.current = requestId
    setHistoryLoading(true)
    try {
      const orders = await fetchMonitorTradeHistory({
        apiUrl: API_URL,
        onUnauthorized,
        accountId: historyAccountId,
        botId: historyBotId,
        symbol: historySymbol || 'BTCUSDT',
      })
      if (latestHistoryLoadRef.current !== requestId) {
        return
      }
      setTradeHistory(orders)
    } catch (error) {
      if (latestHistoryLoadRef.current !== requestId) {
        return
      }
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      if (latestHistoryLoadRef.current === requestId) {
        setHistoryLoading(false)
      }
    }
  }

  const loadUnmanagedOrders = async ({ silent = false } = {}) => {
    if (!silent) {
      setUnmanagedOrdersLoading(true)
    }
    try {
      const result = await fetchMonitorUnmanagedOrders({
        apiUrl: API_URL,
        onUnauthorized,
        accountId: historyAccountId,
        symbol: historySymbol || 'BTCUSDT',
      })
      setUnmanagedOrders(result.orders || [])
      setUnmanagedOrderErrors(result.errors || [])
      setUnmanagedOrderSource({
        source: result.source || '',
        sourceEndpoint: result.sourceEndpoint || '',
        fetchedAt: result.fetchedAt || '',
      })
    } catch (error) {
      if (!silent) {
        toast.error(t('toast.genericFailed', { message: error.message }))
      }
    } finally {
      if (!silent) {
        setUnmanagedOrdersLoading(false)
      }
    }
  }

  const loadAuditLogs = async () => {
    if (!isAdmin) return
    const requestId = latestLogsLoadRef.current + 1
    latestLogsLoadRef.current = requestId
    try {
      const logs = await fetchMonitorAuditLogs({ apiUrl: API_URL, onUnauthorized, limit: 150 })
      if (latestLogsLoadRef.current !== requestId) {
        return
      }
      setAuditLogs(logs)
    } catch (error) {
      if (latestLogsLoadRef.current !== requestId) {
        return
      }
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const loadWorkerLogs = async ({ silent = false } = {}) => {
    if (!isAdmin) {
      setWorkerLogs({ lines: [], count: 0, limit: 120, log_path: '' })
      return
    }
    if (!silent) {
      setWorkerLogsLoading(true)
    }
    try {
      const logs = await fetchWorkerLogs({ apiUrl: API_URL, onUnauthorized, limit: 160 })
      setWorkerLogs(logs)
    } catch (error) {
      if (!silent) {
        toast.error(t('toast.workerLogsFailed', { message: error.message }))
      }
    } finally {
      if (!silent) {
        setWorkerLogsLoading(false)
      }
    }
  }

  const loadDataHealth = async ({ silent = false } = {}) => {
    if (!silent) {
      setDataHealthLoading(true)
    }
    try {
      const health = await fetchMarketDataHealth({
        apiUrl: API_URL,
        onUnauthorized,
        provider: dataHealthFilters.provider,
        symbol: dataHealthFilters.symbol || 'BTCUSDT',
        interval: dataHealthFilters.interval,
      })
      setDataHealth(health)
    } catch (error) {
      if (!silent) {
        toast.error(t('toast.genericFailed', { message: error.message }))
      }
    } finally {
      if (!silent) {
        setDataHealthLoading(false)
      }
    }
  }

  const backfillDataGap = async (gap) => {
    const result = await backfillMarketDataGap({
      apiUrl: API_URL,
      onUnauthorized,
      provider: dataHealthFilters.provider,
      symbol: dataHealthFilters.symbol || 'BTCUSDT',
      interval: dataHealthFilters.interval,
      gap,
    })
    await loadDataHealth({ silent: true })
    return result
  }

  const handleClearWorkerLogs = async () => {
    setWorkerLogsLoading(true)
    try {
      const logs = await clearWorkerLogs({ apiUrl: API_URL, onUnauthorized })
      setWorkerLogs(logs)
      toast.success(t('worker.clearLog'))
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setWorkerLogsLoading(false)
    }
  }

  useEffect(() => {
    loadDashboard()
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const timer = window.setInterval(() => {
      const requests = [
        fetchWorkerStatus({ apiUrl: API_URL, onUnauthorized }),
        isAdmin ? fetchWorkerLogs({ apiUrl: API_URL, onUnauthorized, limit: 160 }) : Promise.resolve(null),
      ]
      Promise.allSettled(requests).then(([statusResult, logsResult]) => {
        if (statusResult.status === 'fulfilled') {
          setWorkerStatus(statusResult.value)
        }
        if (isAdmin && logsResult.status === 'fulfilled' && logsResult.value) {
          setWorkerLogs(logsResult.value)
        }
      }).catch(() => {})
    }, 10000)
    return () => window.clearInterval(timer)
  }, [API_URL, isAdmin, onUnauthorized])

  useEffect(() => {
    if (activeSection === 'worker' && isAdmin) {
      loadWorkerLogs({ silent: false })
    }
    if (activeSection === 'data') {
      loadDataHealth({ silent: false })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection])

  useEffect(() => {
    if (activeSection === 'data') {
      loadDataHealth({ silent: true })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataHealthFilters.provider, dataHealthFilters.symbol, dataHealthFilters.interval])

  useEffect(() => {
    const handlePointerDown = (event) => {
      if (!showAccountMenu) return
      if (accountMenuRef.current && !accountMenuRef.current.contains(event.target)) {
        setShowAccountMenu(false)
      }
    }
    document.addEventListener('mousedown', handlePointerDown)
    return () => document.removeEventListener('mousedown', handlePointerDown)
  }, [showAccountMenu])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const modal = params.get('modal')
    if (modal === 'profile') {
      setShowProfileModal(true)
      window.history.replaceState({}, '', '/dashboard')
    } else if (modal === 'password') {
      setShowPasswordModal(true)
      window.history.replaceState({}, '', '/dashboard')
    }
  }, [])

  const updateAccountForm = (field, value) => {
    setAccountForm((prev) => ({ ...prev, [field]: value }))
  }

  const updateAccountEditForm = (field, value) => {
    setAccountEditForm((prev) => ({ ...prev, [field]: value }))
  }

  const updateBotForm = (field, value) => {
    setBotForm((prev) => ({ ...prev, [field]: value }))
  }

  const updateBotEditForm = (field, value) => {
    setBotEditForm((prev) => ({ ...prev, [field]: value }))
  }

  const updateUserForm = (field, value) => {
    setUserForm((prev) => ({ ...prev, [field]: value }))
  }

  const updateUserEditForm = (field, value) => {
    setUserEditForm((prev) => ({ ...prev, [field]: value }))
  }

  const updatePasswordForm = (field, value) => {
    setPasswordForm((prev) => ({ ...prev, [field]: value }))
  }

  const selectedAccount = accounts.find((account) => account.account_id === selectedAccountId) || null

  const selectAccount = (account) => {
    if (!account?.account_id) {
      setSelectedAccountId('')
      setAccountEditForm(defaultAccountEditForm)
      setShowEditAccountModal(false)
      return
    }

    setSelectedAccountId(account.account_id)
    setAccountEditForm({
      account_name: account.account_name || '',
      api_key_masked: account.api_key_masked || '',
      api_secret_masked: '********',
      api_key: '',
      api_secret: '',
      notes: account.notes || '',
      is_active: Boolean(account.is_active),
    })
    setShowEditAccountModal(true)
  }

  const selectedBot = bots.find((bot) => bot.bot_id === selectedBotId) || null

  const openCreateBotModal = (strategyKey = '') => {
    setBotForm((prev) => ({
      ...defaultBotForm,
      account_id: prev.account_id || accounts.find((account) => account.is_active && String(account.exchange || '').toUpperCase() === 'BINGX')?.account_id || '',
      strategy_key: strategyKey || prev.strategy_key || strategies.find((strategy) => strategy.is_active && strategy.is_live_ready)?.strategy_key || '',
      allocated_capital_usd: prev.allocated_capital_usd || defaultBotForm.allocated_capital_usd,
    }))
    setShowCreateBotModal(true)
  }

  const selectBot = (bot) => {
    if (!bot?.bot_id) {
      setSelectedBotId('')
      setBotEditForm(defaultBotEditForm)
      setShowEditBotModal(false)
      return
    }

    setSelectedBotId(bot.bot_id)
    setBotEditForm({
      bot_name: bot.bot_name || '',
      allocated_capital_usd: Number(bot.allocated_capital_usd || 0),
    })
    setShowEditBotModal(true)
  }

  const submitAccount = async () => {
    if (!accountForm.account_name || !accountForm.api_key || !accountForm.api_secret) {
      toast.error(t('toast.genericFailed', { message: `${t('forms.accountName')} / ${t('forms.apiKey')} / ${t('forms.apiSecret')}` }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/accounts`, onUnauthorized, options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...accountForm, exchange: 'BINGX' }),
      }})
      toast.success(t('toast.accountCreated'))
      setAccountForm(defaultAccountForm)
      setShowCreateAccountModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const submitAccountUpdate = async () => {
    if (!selectedAccount) {
      toast.error(t('toast.genericFailed', { message: t('accounts.account') }))
      return
    }

    const payload = {
      account_name: (accountEditForm.account_name || '').trim(),
      is_active: Boolean(accountEditForm.is_active),
      notes: accountEditForm.notes || '',
    }
    if ((accountEditForm.api_key || '').trim()) {
      payload.api_key = accountEditForm.api_key.trim()
    }
    if ((accountEditForm.api_secret || '').trim()) {
      payload.api_secret = accountEditForm.api_secret.trim()
    }

    if (!payload.account_name) {
      toast.error(t('toast.genericFailed', { message: t('forms.accountName') }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/accounts/${selectedAccount.account_id}`, onUnauthorized, options: {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }})
      toast.success(t('toast.accountUpdated'))
      setSelectedAccountId('')
      setAccountEditForm(defaultAccountEditForm)
      setShowEditAccountModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const toggleAccount = async (account) => {
    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/accounts/${account.account_id}`, onUnauthorized, options: {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: !account.is_active }),
      }})
      toast.success(t('toast.accountUpdated'))
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const deleteAccount = async (account) => {
    if (!account?.account_id) {
      toast.error(t('toast.genericFailed', { message: t('accounts.account') }))
      return
    }
    if (!window.confirm(`${t('accounts.delete', {}, 'Xóa tài khoản')}: ${account.account_name}?`)) {
      return
    }
    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/accounts/${account.account_id}`, onUnauthorized, options: {
        method: 'DELETE',
      }})
      toast.success(t('toast.accountDeleted'))
      if (selectedAccountId === account.account_id) {
        setSelectedAccountId('')
        setAccountEditForm(defaultAccountEditForm)
        setShowEditAccountModal(false)
      }
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const submitBot = async () => {
    if (!botForm.account_id || !botForm.strategy_key) {
      toast.error(t('toast.genericFailed', { message: `${t('accounts.account')} / ${t('forms.strategy')}` }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/bots/start`, onUnauthorized, options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...botForm,
          bot_name: (botForm.bot_name || '').trim(),
          allocated_capital_usd: Number(botForm.allocated_capital_usd),
          mode: 'LIVE',
        }),
      }})
      toast.success(t('toast.botCreated'))
      setBotForm((prev) => ({ ...defaultBotForm, account_id: prev.account_id, strategy_key: prev.strategy_key }))
      setShowCreateBotModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const submitBotUpdate = async () => {
    if (!selectedBot) {
      toast.error(t('toast.genericFailed', { message: t('bots.bots') }))
      return
    }

    const payload = {
      bot_name: (botEditForm.bot_name || '').trim(),
      allocated_capital_usd: Number(botEditForm.allocated_capital_usd),
    }

    if (!payload.bot_name) {
      toast.error(t('toast.genericFailed', { message: t('forms.botName') }))
      return
    }

    if (!Number.isFinite(payload.allocated_capital_usd) || payload.allocated_capital_usd <= 0) {
      toast.error(t('toast.genericFailed', { message: t('forms.allocatedCapital') }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/bots/${selectedBot.bot_id}`, onUnauthorized, options: {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }})
      toast.success(t('toast.botUpdated'))
      setSelectedBotId('')
      setBotEditForm(defaultBotEditForm)
      setShowEditBotModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const stopBot = async (bot, stopAction = 'emergency_flatten') => {
    if (!bot?.bot_id) {
      toast.error(t('toast.genericFailed', { message: t('bots.bots') }))
      return
    }

    const label = bot.bot_name || bot.bot_id.slice(0, 8)
    const actionCopy = {
      stop_only: t('bots.stopOnlyTitle'),
      stop_and_cancel: t('bots.stopCancelTitle'),
      emergency_flatten: t('bots.flattenTitle'),
    }
    const confirmed = window.confirm(`${t('bots.stopCancelTitle')}: ${label}? ${actionCopy[stopAction] || actionCopy.emergency_flatten}.`)
    if (!confirmed) {
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/live/bots/${bot.bot_id}/stop`, onUnauthorized, options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stop_action: stopAction }),
      }})
      toast.success(t('toast.botStopped'))
      await loadDashboard()
      await loadTradeHistory()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const resumeBot = async (bot) => {
    if (!bot?.bot_id) {
      toast.error(t('toast.genericFailed', { message: t('bots.bots') }))
      return
    }
    const label = bot.bot_name || getStrategyLabel(bot.strategy_key)
    if (!window.confirm(`${t('bots.startTitle')}: ${label}?`)) {
      return
    }
    setBotActionBusyId(bot.bot_id)
    try {
      await resumeLiveBot({ apiUrl: API_URL, onUnauthorized, botId: bot.bot_id })
      toast.success(t('toast.botStarted'))
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setBotActionBusyId('')
    }
  }

  const archiveBot = async (bot, archived = true) => {
    if (!bot?.bot_id) {
      toast.error(t('toast.genericFailed', { message: t('bots.bots') }))
      return
    }
    const label = bot.bot_name || getStrategyLabel(bot.strategy_key)
    if (archived && String(bot.status || '').toUpperCase() !== 'STOPPED') {
      toast.error(t('toast.genericFailed', { message: t('bots.archiveStoppedOnly', {}, 'Only stopped bots can be archived') }))
      return
    }
    if (!window.confirm(`${archived ? t('bots.archive', {}, 'Archive') : t('bots.restore', {}, 'Restore')}: ${label}?`)) {
      return
    }
    setBotActionBusyId(bot.bot_id)
    try {
      await archiveLiveBot({ apiUrl: API_URL, onUnauthorized, botId: bot.bot_id, archived })
      toast.success(archived ? t('bots.archived', {}, 'Bot archived') : t('bots.restored', {}, 'Bot restored'))
      if (selectedBotId === bot.bot_id && archived) {
        setSelectedBotId('')
        setShowEditBotModal(false)
      }
      await loadDashboard()
      await loadTradeHistory()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setBotActionBusyId('')
    }
  }

  useEffect(() => {
    if (!sections.find((section) => section.id === activeSection)) {
      setActiveSection('overview')
    }
  }, [activeSection, sections])

  useEffect(() => {
    if (historyAccountId && !accounts.find((account) => account.account_id === historyAccountId)) {
      setHistoryAccountId('')
    }
    if (historyBotId && !bots.find((bot) => bot.bot_id === historyBotId)) {
      setHistoryBotId('')
    }
  }, [accounts, bots, historyAccountId, historyBotId])

  useEffect(() => {
    if (activeSection === 'accounts') {
      loadTradeHistory()
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection, historyAccountId, historyBotId, historySymbol])

  useEffect(() => {
    if (activeSection === 'bots') {
      loadUnmanagedOrders({ silent: false })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection, historyAccountId, historySymbol])

  useEffect(() => {
    if (activeSection === 'logs' && isAdmin) {
      loadAuditLogs()
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection, isAdmin])

  const submitUser = async () => {
    if (!userForm.username || !userForm.full_name || !userForm.password) {
      toast.error(t('toast.genericFailed', { message: `${t('forms.username')} / ${t('forms.fullName')} / ${t('forms.password')}` }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/admin/users`, onUnauthorized, options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(userForm),
      }})
      toast.success(t('users.add'))
      setUserForm(defaultUserForm)
      setSelectedUserId('')
      setShowCreateUserModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const toggleUser = async (user) => {
    try {
      await fetchMonitorJson({ url: `${API_URL}/api/admin/users/${user.user_id}`, onUnauthorized, options: {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: !user.is_active }),
      }})
      toast.success(t('toast.accountUpdated'))
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const selectedUser = users.find((user) => user.user_id === selectedUserId) || null

  const selectUser = (user) => {
    if (!user?.user_id) {
      setSelectedUserId('')
      setUserEditForm(defaultUserEditForm)
      setShowEditUserModal(false)
      return
    }

    setSelectedUserId(user.user_id)
    setUserEditForm({
      username: user.username || '',
      full_name: user.full_name || '',
      password: '',
      role: user.role || 'USER',
      is_active: Boolean(user.is_active),
    })
    setShowEditUserModal(true)
  }

  const submitUserUpdate = async () => {
    if (!selectedUser) {
      toast.error(t('toast.genericFailed', { message: t('users.user') }))
      return
    }

    const payload = {}
    if ((userEditForm.username || '').trim() && userEditForm.username.trim() !== selectedUser.username) {
      payload.username = userEditForm.username.trim()
    }
    if ((userEditForm.full_name || '').trim() && userEditForm.full_name.trim() !== selectedUser.full_name) {
      payload.full_name = userEditForm.full_name.trim()
    }
    if ((userEditForm.role || 'USER') !== selectedUser.role) {
      payload.role = userEditForm.role
    }
    if (Boolean(userEditForm.is_active) !== Boolean(selectedUser.is_active)) {
      payload.is_active = Boolean(userEditForm.is_active)
    }
    if (userEditForm.password) {
      payload.password = userEditForm.password
    }

    if (Object.keys(payload).length === 0) {
      toast.error(t('toast.genericFailed', { message: t('app.save') }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/admin/users/${selectedUser.user_id}`, onUnauthorized, options: {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }})
      toast.success(t('toast.accountUpdated'))
      setSelectedUserId('')
      setUserEditForm(defaultUserEditForm)
      setShowEditUserModal(false)
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const deleteUser = async (user) => {
    if (!user?.user_id) return
    if (!window.confirm(`${t('users.delete')} ${user.username}?`)) {
      return
    }
    try {
      await fetchMonitorJson({ url: `${API_URL}/api/admin/users/${user.user_id}`, onUnauthorized, options: {
        method: 'DELETE',
      }})
      toast.success(t('app.delete'))
      if (selectedUserId === user.user_id) {
        setSelectedUserId('')
        setUserEditForm(defaultUserEditForm)
        setShowEditUserModal(false)
      }
      await loadDashboard()
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const submitPasswordChange = async () => {
    if (!passwordForm.current_password || !passwordForm.new_password || !passwordForm.confirm_password) {
      toast.error(t('toast.genericFailed', { message: t('app.changePassword') }))
      return
    }

    if (passwordForm.new_password !== passwordForm.confirm_password) {
      toast.error(t('toast.genericFailed', { message: t('forms.confirmPassword') }))
      return
    }

    try {
      await fetchMonitorJson({ url: `${API_URL}/api/auth/change-password`, onUnauthorized, options: {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: passwordForm.current_password,
          new_password: passwordForm.new_password,
        }),
      }})
      toast.success(t('app.changePassword'))
      setPasswordForm(defaultPasswordForm)
      setShowPasswordModal(false)
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    }
  }

  const handleStartWorker = async () => {
    if (!isAdmin) return
    setWorkerBusy(true)
    try {
      const data = await startWorker({ apiUrl: API_URL, onUnauthorized })
      setWorkerStatus(data)
      toast.success(t('toast.workerStarted'))
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setWorkerBusy(false)
    }
  }

  const handleStopWorker = async () => {
    if (!isAdmin) return
    if (!window.confirm(t('worker.stop'))) {
      return
    }
    setWorkerBusy(true)
    try {
      const data = await stopWorker({ apiUrl: API_URL, onUnauthorized })
      setWorkerStatus(data)
      toast.success(t('toast.workerStopped'))
    } catch (error) {
      toast.error(t('toast.genericFailed', { message: error.message }))
    } finally {
      setWorkerBusy(false)
    }
  }

  const counts = overview?.counts || {}
  const activeMeta = sections.find((section) => section.id === activeSection) || sections[0]
  const strategyLabelMap = useMemo(
    () => Object.fromEntries(strategies.map((strategy, index) => {
      const alias = String(strategyAliases[strategy.strategy_key] || '').trim()
      return [strategy.strategy_key, alias || buildDefaultStrategyLabel(strategy, index)]
    })),
    [strategies, strategyAliases],
  )
  const getStrategyLabel = (strategyKey) => strategyLabelMap[strategyKey] || 'Preset'
  const updateStrategyAlias = (strategyKey, value) => {
    setStrategyAliases((prev) => {
      const next = { ...prev }
      const alias = String(value || '').trimStart()
      if (alias.trim()) {
        next[strategyKey] = alias
      } else {
        delete next[strategyKey]
      }
      window.localStorage.setItem(STRATEGY_ALIAS_STORAGE_KEY, JSON.stringify(next))
      return next
    })
  }
  const timezoneLabel = i18n.timezoneLabel
  const nonArchivedBots = bots.filter((bot) => !bot.is_archived)
  const managedRuntimeEvents = nonArchivedBots.flatMap((bot) => (bot.recent_events || []).map((event) => ({
    ...event,
    bot_id: bot.bot_id,
    strategy_key: bot.strategy_key,
  }))).sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0))

  const renderOverview = () => (
    <OverviewSection
      isAdmin={isAdmin}
      counts={counts}
      overview={overview}
      accounts={accounts}
      bots={nonArchivedBots}
      users={users}
      workerStatus={workerStatus}
      performance={performance}
      managedRuntimeEvents={managedRuntimeEvents}
      getStrategyLabel={getStrategyLabel}
      formatDateTime={i18n.formatDateTime}
      timezoneLabel={timezoneLabel}
    />
  )

  const renderUsers = () => (
    <UsersSection
      users={users}
      setUserForm={setUserForm}
      setShowCreateUserModal={setShowCreateUserModal}
      selectUser={selectUser}
      deleteUser={deleteUser}
      toggleUser={toggleUser}
      defaultUserForm={defaultUserForm}
      formatDateTime={i18n.formatDateTime}
      timezoneLabel={timezoneLabel}
    />
  )

  const renderAccounts = () => (
    <>
      <AccountsSection
        accounts={accounts}
        formatNum={formatNum}
        selectAccount={selectAccount}
        toggleAccount={toggleAccount}
        deleteAccount={deleteAccount}
        setAccountForm={setAccountForm}
        setShowCreateAccountModal={setShowCreateAccountModal}
        defaultAccountForm={defaultAccountForm}
        formatDateTime={i18n.formatDateTime}
      />
      <OrderHistoryPanel
        accounts={accounts}
        bots={bots}
        filteredTradeHistory={filteredTradeHistory}
        historyLoading={historyLoading}
        historyAccountId={historyAccountId}
        setHistoryAccountId={setHistoryAccountId}
        historyBotId={historyBotId}
        setHistoryBotId={setHistoryBotId}
        historyStatus={historyStatus}
        setHistoryStatus={setHistoryStatus}
        historySide={historySide}
        setHistorySide={setHistorySide}
        historySymbol={historySymbol}
        setHistorySymbol={setHistorySymbol}
        historySearch={historySearch}
        setHistorySearch={setHistorySearch}
        getStrategyLabel={getStrategyLabel}
        formatNum={formatNum}
        formatDateTime={i18n.formatDateTime}
        title={t('worker.history')}
        subtitle={t('worker.historyAccountHelp', {}, 'Lịch sử lệnh được lọc theo account/bot thuộc quyền truy cập của tài khoản đăng nhập.')}
      />
    </>
  )

  const renderBots = () => (
    <BotsSection
      accounts={accounts}
      getStrategyLabel={getStrategyLabel}
      bots={bots}
      performance={performance}
      formatNum={formatNum}
      selectBot={selectBot}
      stopBot={stopBot}
      resumeBot={resumeBot}
      botActionBusyId={botActionBusyId}
      openCreateBotModal={openCreateBotModal}
      archiveBot={archiveBot}
      showArchivedBots={showArchivedBots}
      setShowArchivedBots={setShowArchivedBots}
      unmanagedOrders={unmanagedOrders}
      unmanagedOrderErrors={unmanagedOrderErrors}
      unmanagedOrderSource={unmanagedOrderSource}
      unmanagedOrdersLoading={unmanagedOrdersLoading}
      refreshUnmanagedOrders={() => loadUnmanagedOrders({ silent: false })}
      formatDateTime={i18n.formatDateTime}
    />
  )

  const renderStrategies = () => (
    <StrategiesSection
      strategies={strategies}
      bots={bots}
      formatNum={formatNum}
      getStrategyLabel={getStrategyLabel}
      updateStrategyAlias={updateStrategyAlias}
    />
  )

  const renderDataHealth = () => (
    <DataHealthSection
      dataHealth={dataHealth}
      dataHealthLoading={dataHealthLoading}
      dataHealthFilters={dataHealthFilters}
      setDataHealthFilters={setDataHealthFilters}
      refreshDataHealth={() => loadDataHealth({ silent: false })}
      backfillDataGap={backfillDataGap}
      formatNum={formatNum}
    />
  )

  const filteredTradeHistory = useMemo(() => {
    const search = historySearch.trim().toLowerCase()
    return tradeHistory.filter((order) => {
      if (historyStatus && (order.status || '').toUpperCase() !== historyStatus.toUpperCase()) {
        return false
      }
      if (historySide && (order.side || '').toUpperCase() !== historySide.toUpperCase()) {
        return false
      }
      if (!search) {
        return true
      }
      const haystack = [order.order_id, order.client_order_id, order.account_name, order.bot_id, order.strategy_key]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
      return haystack.includes(search)
    })
  }, [historySearch, historySide, historyStatus, tradeHistory])

  const renderWorker = () => (
    <WorkerSection
      workerStatus={workerStatus}
      workerLogs={workerLogs}
      workerLogsLoading={workerLogsLoading}
      workerBusy={workerBusy}
      isAdmin={isAdmin}
      onStartWorker={handleStartWorker}
      onStopWorker={handleStopWorker}
      onClearWorkerLogs={handleClearWorkerLogs}
      bots={bots}
      accounts={accounts}
      historyAccountId={historyAccountId}
      setHistoryAccountId={setHistoryAccountId}
      historyBotId={historyBotId}
      setHistoryBotId={setHistoryBotId}
      getStrategyLabel={getStrategyLabel}
      formatNum={formatNum}
      formatDateTime={i18n.formatDateTime}
    />
  )

  const renderLogs = () => <LogsSection auditLogs={auditLogs} formatDateTime={i18n.formatDateTime} timezoneLabel={timezoneLabel} />

  const renderContent = () => {
    if (activeSection === 'users') return renderUsers()
    if (activeSection === 'accounts') return renderAccounts()
    if (activeSection === 'strategies') return renderStrategies()
    if (activeSection === 'bots') return renderBots()
    if (activeSection === 'data') return renderDataHealth()
    if (activeSection === 'worker') return renderWorker()
    if (activeSection === 'logs' && isAdmin) return renderLogs()
    return renderOverview()
  }

  return (
    <DashboardI18nProvider value={i18n}>
      <div className="monitor-dashboard-shell">
        <aside className={`monitor-sidebar ${sidebarOpen ? 'open' : ''}`}>
          <div className="monitor-sidebar-brand monitor-sidebar-brand-modern">
            <button
              className="monitor-sidebar-brand-button"
              type="button"
              onClick={() => {
                if (onBackHome) {
                  onBackHome()
                  return
                }
                setActiveSection('overview')
              }}
            >
              <span className="monitor-sidebar-brand-mark" aria-hidden="true">
                <img src="/brand/autotrade-mark.png?v=20260521c" alt="" />
              </span>
              <span className="monitor-sidebar-brand-copy">
                <strong>{t('app.brand')}</strong>
                <small>{isAdmin ? t('app.liveAdmin') : t('nav.overviewCaptionUser')}</small>
              </span>
            </button>
          </div>

          <nav className="monitor-sidebar-nav">
            {sections.map((section) => (
              <button
                key={section.id}
                className={`monitor-nav-item ${activeSection === section.id ? 'active' : ''}`}
                onClick={() => {
                  setActiveSection(section.id)
                  setSidebarOpen(false)
                }}
              >
                <strong>{section.label}</strong>
                <span>{section.caption}</span>
              </button>
            ))}
          </nav>

        </aside>

        <section className="monitor-main-pane">
          <header className="monitor-topbar monitor-topbar-modern">
            <div className="monitor-topbar-heading">
              <h2>{activeMeta.label}</h2>
              <span>{activeMeta.caption}</span>
            </div>
            <div className="monitor-topbar-actions">
              <div className="monitor-language-toggle" aria-label={t('app.language')}>
                {LANGUAGES.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={language === item.id ? 'active' : ''}
                    onClick={() => changeLanguage(item.id)}
                    title={item.name}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <div className="monitor-account-menu" ref={accountMenuRef}>
                <button
                  className="monitor-account-trigger"
                  type="button"
                  onClick={() => setShowAccountMenu((prev) => !prev)}
                >
                  <span className="monitor-account-trigger-icon">
                    {(currentUser?.full_name || currentUser?.username || 'U').slice(0, 1).toUpperCase()}
                  </span>
                  <span className="monitor-account-trigger-copy">
                    <strong>{currentUser?.full_name || currentUser?.username}</strong>
                    <small>{currentUser?.role || 'USER'}</small>
                  </span>
                </button>

                {showAccountMenu ? (
                  <div className="monitor-account-dropdown">
                    <div className="monitor-account-dropdown-head">
                      <strong>{currentUser?.full_name || currentUser?.username}</strong>
                      <span>{currentUser?.username || '-'}</span>
                    </div>

                    <div className="monitor-account-dropdown-actions">
                      <button
                        className="monitor-account-dropdown-item"
                        type="button"
                        onClick={() => {
                          setShowProfileModal(true)
                          setShowAccountMenu(false)
                        }}
                      >
                        {t('app.profile')}
                      </button>
                      <button
                        className="monitor-account-dropdown-item"
                        type="button"
                        onClick={() => {
                          setShowPasswordModal(true)
                          setShowAccountMenu(false)
                        }}
                      >
                        {t('app.changePassword')}
                      </button>
                      <button
                        className="monitor-account-dropdown-item danger"
                        type="button"
                        onClick={onLogout}
                      >
                        {t('app.logout')}
                      </button>
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </header>

          {renderContent()}
        </section>
      </div>

      <button
        className={`monitor-mobile-menu-fab ${sidebarOpen ? 'open' : ''}`}
        onClick={() => setSidebarOpen((prev) => !prev)}
        type="button"
        aria-label={sidebarOpen ? t('app.close') : t('app.menu')}
      >
        <span />
        <span />
        <span />
      </button>

      {sidebarOpen ? <div className="monitor-sidebar-overlay" onClick={() => setSidebarOpen(false)} /> : null}

      {showCreateAccountModal ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.createAccount')}</p>
                <h4>{t('forms.createAccount')}</h4>
              </div>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.accountName')}</span>
                <input type="text" value={accountForm.account_name} onChange={(e) => updateAccountForm('account_name', e.target.value)} placeholder="BingX Main 01" />
              </label>
              <label className="monitor-field">
                <span>{t('forms.apiKey')}</span>
                <input type="text" value={accountForm.api_key} onChange={(e) => updateAccountForm('api_key', e.target.value)} placeholder={t('forms.apiKey')} />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.apiSecret')}</span>
                <input type="password" value={accountForm.api_secret} onChange={(e) => updateAccountForm('api_secret', e.target.value)} placeholder={t('forms.apiSecret')} />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.notes')}</span>
                <input type="text" value={accountForm.notes} onChange={(e) => updateAccountForm('notes', e.target.value)} placeholder={t('forms.notes')} />
              </label>
            </div>
            <div className="monitor-inline-note">
              <strong>{t('accounts.realTrade')}</strong>
              <span>{t('accounts.errorsHelp')}</span>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitAccount}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowCreateAccountModal(false)
                  setAccountForm(defaultAccountForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {showProfileModal ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card monitor-modal-card-compact">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('app.profile')}</p>
                <h4>{t('app.profile')}</h4>
              </div>
            </div>
            <div className="monitor-profile-grid">
              <div className="monitor-profile-item">
                <span>{t('forms.fullName')}</span>
                <strong>{currentUser?.full_name || '-'}</strong>
              </div>
              <div className="monitor-profile-item">
                <span>{t('forms.username')}</span>
                <strong>{currentUser?.username || '-'}</strong>
              </div>
              <div className="monitor-profile-item">
                <span>{t('users.role')}</span>
                <strong>{currentUser?.role || 'USER'}</strong>
              </div>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-secondary" onClick={() => setShowProfileModal(false)}>{t('app.close')}</button>
            </div>
          </div>
        </div>
      ) : null}

      {showPasswordModal ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card monitor-modal-card-compact">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('app.changePassword')}</p>
                <h4>{t('app.changePassword')}</h4>
              </div>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.currentPassword')}</span>
                <input type="password" value={passwordForm.current_password} onChange={(e) => updatePasswordForm('current_password', e.target.value)} placeholder={t('forms.currentPassword')} />
              </label>
              <label className="monitor-field">
                <span>{t('forms.newPassword')}</span>
                <input type="password" value={passwordForm.new_password} onChange={(e) => updatePasswordForm('new_password', e.target.value)} placeholder={t('forms.newPassword')} />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.confirmPassword')}</span>
                <input type="password" value={passwordForm.confirm_password} onChange={(e) => updatePasswordForm('confirm_password', e.target.value)} placeholder={t('forms.confirmPassword')} />
              </label>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitPasswordChange}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowPasswordModal(false)
                  setPasswordForm(defaultPasswordForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {showEditAccountModal && selectedAccount ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.editAccount')}</p>
                <h4>{selectedAccount.account_name}</h4>
              </div>
            </div>
            <div className="monitor-inline-note">
              <strong>{t('forms.apiKey')}</strong>
              <span>{t('accounts.realTrade')}</span>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.accountName')}</span>
                <input type="text" value={accountEditForm.account_name} onChange={(e) => updateAccountEditForm('account_name', e.target.value)} placeholder={t('forms.accountName')} />
              </label>
              <label className="monitor-field">
                <span>{t('forms.apiKey')}</span>
                <input type="text" value={accountEditForm.api_key_masked} disabled />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.apiSecret')}</span>
                <input type="password" value={accountEditForm.api_secret_masked} disabled />
              </label>
              <label className="monitor-field">
                <span>{t('forms.apiKey')} mới</span>
                <input type="text" value={accountEditForm.api_key} onChange={(e) => updateAccountEditForm('api_key', e.target.value)} placeholder={t('forms.apiKey')} />
              </label>
              <label className="monitor-field">
                <span>{t('forms.apiSecret')} mới</span>
                <input type="password" value={accountEditForm.api_secret} onChange={(e) => updateAccountEditForm('api_secret', e.target.value)} placeholder={t('forms.apiSecret')} />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.notes')}</span>
                <input type="text" value={accountEditForm.notes} onChange={(e) => updateAccountEditForm('notes', e.target.value)} placeholder={t('forms.notes')} />
              </label>
              <label className="monitor-check">
                <input type="checkbox" checked={accountEditForm.is_active} onChange={(e) => updateAccountEditForm('is_active', e.target.checked)} />
                <span>{t('forms.active')}</span>
              </label>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitAccountUpdate}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowEditAccountModal(false)
                  setSelectedAccountId('')
                  setAccountEditForm(defaultAccountEditForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {isAdmin && showCreateUserModal ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.createUser')}</p>
                <h4>{t('forms.createUser')}</h4>
              </div>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.username')}</span>
                <input type="text" value={userForm.username} onChange={(e) => updateUserForm('username', e.target.value)} placeholder="operator01" />
              </label>
              <label className="monitor-field">
                <span>{t('forms.fullName')}</span>
                <input type="text" value={userForm.full_name} onChange={(e) => updateUserForm('full_name', e.target.value)} placeholder="Nguyen Van A" />
              </label>
              <label className="monitor-field">
                <span>{t('forms.role')}</span>
                <select value={userForm.role} onChange={(e) => updateUserForm('role', e.target.value)}>
                  <option value="USER">USER</option>
                  <option value="ADMIN">ADMIN</option>
                </select>
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.password')}</span>
                <input type="password" value={userForm.password} onChange={(e) => updateUserForm('password', e.target.value)} placeholder={t('forms.password')} />
              </label>
              <label className="monitor-check">
                <input type="checkbox" checked={userForm.is_active} onChange={(e) => updateUserForm('is_active', e.target.checked)} />
                <span>{t('forms.active')}</span>
              </label>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitUser}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowCreateUserModal(false)
                  setUserForm(defaultUserForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {isAdmin && showEditUserModal && selectedUser ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.editUser')}</p>
                <h4>{selectedUser.username}</h4>
              </div>
            </div>
            <div className="monitor-inline-note">
              <strong>{selectedUser.role === 'ADMIN' ? 'Admin mặc định' : 'User thường'}</strong>
              <span>{selectedUser.role === 'ADMIN' ? 'Admin mặc định chỉ được đổi tên và mật khẩu, không được xóa hoặc khóa.' : 'User thường có thể đổi tên, reset mật khẩu hoặc khóa/mở từ danh sách.'}</span>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.username')}</span>
                <input
                  type="text"
                  value={userEditForm.username}
                  onChange={(e) => updateUserEditForm('username', e.target.value)}
                  placeholder={t('forms.username')}
                  disabled={selectedUser.role === 'ADMIN'}
                />
              </label>
              <label className="monitor-field">
                <span>{t('forms.fullName')}</span>
                <input type="text" value={userEditForm.full_name} onChange={(e) => updateUserEditForm('full_name', e.target.value)} placeholder={t('forms.fullName')} />
              </label>
              <label className="monitor-field">
                <span>{t('forms.role')}</span>
                <select value={userEditForm.role} onChange={(e) => updateUserEditForm('role', e.target.value)} disabled={selectedUser.role === 'ADMIN'}>
                  <option value="USER">USER</option>
                  <option value="ADMIN">ADMIN</option>
                </select>
              </label>
              <label className="monitor-field">
                <span>{t('forms.newPassword')}</span>
                <input type="password" value={userEditForm.password} onChange={(e) => updateUserEditForm('password', e.target.value)} placeholder={t('forms.newPassword')} />
              </label>
              <label className="monitor-check">
                <input type="checkbox" checked={userEditForm.is_active} onChange={(e) => updateUserEditForm('is_active', e.target.checked)} disabled={selectedUser.role === 'ADMIN'} />
                <span>{t('forms.active')}</span>
              </label>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitUserUpdate}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowEditUserModal(false)
                  setSelectedUserId('')
                  setUserEditForm(defaultUserEditForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {showCreateBotModal ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.createBot')}</p>
                <h4>{t('forms.createBot')}</h4>
              </div>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.botName')}</span>
                <input type="text" value={botForm.bot_name} onChange={(e) => updateBotForm('bot_name', e.target.value)} placeholder="Momentum Worker 01" />
              </label>
              <label className="monitor-field">
                <span>{t('accounts.account')}</span>
                <select value={botForm.account_id} onChange={(e) => updateBotForm('account_id', e.target.value)}>
                  <option value="">{t('worker.allAccounts')}</option>
                  {accounts.filter((account) => account.is_active && String(account.exchange || '').toUpperCase() === 'BINGX').map((account) => (
                    <option key={account.account_id} value={account.account_id}>{account.account_name}</option>
                  ))}
                </select>
              </label>
              <label className="monitor-field">
                <span>{t('forms.strategy')}</span>
                <select value={botForm.strategy_key} onChange={(e) => updateBotForm('strategy_key', e.target.value)}>
                  <option value="">{t('forms.strategy')}</option>
                  {strategies.filter((strategy) => strategy.is_active && strategy.is_live_ready).map((strategy) => (
                    <option key={strategy.strategy_key} value={strategy.strategy_key}>{getStrategyLabel(strategy.strategy_key)}</option>
                  ))}
                </select>
              </label>
              <label className="monitor-field">
                <span>{t('forms.allocatedCapital')} (USDT)</span>
                <input type="number" min="1" step="1" value={botForm.allocated_capital_usd} onChange={(e) => updateBotForm('allocated_capital_usd', e.target.value)} placeholder="1000" />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.notes')}</span>
                <input type="text" value={botForm.notes} onChange={(e) => updateBotForm('notes', e.target.value)} placeholder={t('forms.notes')} />
              </label>
            </div>
            <div className="monitor-inline-note">
              <strong>{t('accounts.realTrade')}</strong>
              <span>{t('bots.stopCancelTitle')}</span>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitBot}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowCreateBotModal(false)
                  setBotForm(defaultBotForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {showEditBotModal && selectedBot ? (
        <div className="monitor-modal-backdrop">
          <div className="monitor-modal-card">
            <div className="monitor-panel-head">
              <div>
                <p className="monitor-panel-kicker">{t('forms.editBot')}</p>
                <h4>{selectedBot.bot_name || selectedBot.bot_id}</h4>
              </div>
            </div>
            <div className="monitor-form-grid">
              <label className="monitor-field">
                <span>{t('forms.botName')}</span>
                <input type="text" value={botEditForm.bot_name} onChange={(e) => updateBotEditForm('bot_name', e.target.value)} placeholder={t('forms.botName')} />
              </label>
              <label className="monitor-field">
                <span>{t('forms.allocatedCapital')} (USDT)</span>
                <input type="number" min="1" step="1" value={botEditForm.allocated_capital_usd} onChange={(e) => updateBotEditForm('allocated_capital_usd', e.target.value)} placeholder="1000" />
              </label>
              <label className="monitor-field">
                <span>{t('accounts.account')}</span>
                <input type="text" value={accounts.find((account) => account.account_id === selectedBot.account_id)?.account_name || selectedBot.account_id} disabled />
              </label>
              <label className="monitor-field monitor-field-full">
                <span>{t('forms.strategy')}</span>
                <input type="text" value={getStrategyLabel(selectedBot.strategy_key)} disabled />
              </label>
            </div>
            <div className="monitor-inline-actions">
              <button className="btn btn-primary" onClick={submitBotUpdate}>{t('app.save')}</button>
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setShowEditBotModal(false)
                  setSelectedBotId('')
                  setBotEditForm(defaultBotEditForm)
                }}
              >
                {t('app.close')}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </DashboardI18nProvider>
  )
}

