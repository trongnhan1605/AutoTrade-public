import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from '../utils/toastNotification'
import FetchStep from '../views/FetchStep'
import MarketDataExplorer from '../views/MarketDataExplorer'

export default function HomeWorkspace({
  apiUrl,
  onOpenDashboard,
  onOpenDashboardProfile,
  onOpenDashboardPassword,
  onLogout,
  onUnauthorized,
  currentUser,
}) {
  const FETCH_INTERVAL_OPTIONS = [
    { value: 'all', label: 'Tất cả' },
    { value: '5m', label: '5m' },
    { value: '15m', label: '15m' },
    { value: '1h', label: '1h' },
    { value: '4h', label: '4h' },
    { value: '1d', label: '1d' },
    { value: '1w', label: '1w' },
    { value: '1M', label: '1M' },
  ]
  const PROVIDER_OPTIONS = [
    { value: 'binance', label: 'Binance' },
    { value: 'bingx', label: 'BingX' },
    { value: 'bitget', label: 'Bitget' },
  ]
  const MARKET_OPTIONS = [
    { value: 'BTCUSDT', label: 'BTCUSDT' },
    { value: 'XAUUSDT', label: 'GOLD(XAU)-USDT' },
  ]
  const [isFetching, setIsFetching] = useState(false)
  const [progress, setProgress] = useState(0)
  const [consoleOutput, setConsoleOutput] = useState([])
  const [provider, setProvider] = useState('binance')
  const [selectedSymbol, setSelectedSymbol] = useState('BTCUSDT')
  const [fetchInterval, setFetchInterval] = useState('all')
  const [startDate, setStartDate] = useState('')
  const [latestDbTimestamp, setLatestDbTimestamp] = useState('')
  const [chartReloadToken, setChartReloadToken] = useState(0)
  const [menuOpen, setMenuOpen] = useState(false)
  const accountMenuRef = useRef(null)

  const apiFetch = useCallback(async (url, options = {}) => {
    const res = await fetch(url, {
      ...options,
      credentials: 'include',
      headers: {
        ...(options.headers || {}),
      },
    })
    if (res.status === 401) {
      onUnauthorized?.()
      throw new Error('Vui long dang nhap lai')
    }
    return res
  }, [onUnauthorized])

  useEffect(() => {
    async function loadLatestDbDate() {
      try {
        const res = await apiFetch(`${apiUrl}/api/latest-db-date?provider=${provider}&symbol=${encodeURIComponent(selectedSymbol)}`)
        const body = await res.json()
        const latestDate = body?.last_date || body?.data?.latest_date
        if (latestDate) {
          setLatestDbTimestamp(latestDate)
          setStartDate(latestDate.split('T')[0])
          return
        }
      } catch (err) {
        console.warn('Failed to load latest DB date:', err)
      }

      setLatestDbTimestamp('')
      const fallbackDate = new Date()
      fallbackDate.setDate(fallbackDate.getDate() - 1)
      setStartDate(fallbackDate.toISOString().slice(0, 10))
    }

    loadLatestDbDate()
  }, [apiFetch, apiUrl, provider, selectedSymbol])

  useEffect(() => {
    const handlePointerDown = (event) => {
      if (!menuOpen) return
      if (accountMenuRef.current && !accountMenuRef.current.contains(event.target)) {
        setMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handlePointerDown)
    return () => document.removeEventListener('mousedown', handlePointerDown)
  }, [menuOpen])

  const addConsoleLog = (message) => {
    setConsoleOutput((prev) => [...prev, message])
  }

  const runFetch = async (nextStartDate, onComplete, overrides = {}) => {
    setIsFetching(true)
    setProgress(0)
    setConsoleOutput([])
    const requestProvider = overrides.provider || provider
    const requestSymbol = overrides.symbol || selectedSymbol
    const requestInterval = overrides.interval || fetchInterval
    addConsoleLog(`Bắt đầu fetch dữ liệu ${requestProvider} ${requestSymbol} (${requestInterval})...`)

    let pollInterval = null

    try {
      const res = await apiFetch(`${apiUrl}/api/fetch-market-data`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          provider: requestProvider,
          symbol: requestSymbol,
          interval: requestInterval,
          start_date: nextStartDate,
        }),
      })
      const body = await res.json()

      if (!res.ok) {
        addConsoleLog(`Lỗi: ${body.error || 'Không rõ nguyên nhân'}`)
        toast.error(`Fetch thất bại: ${body.error || 'Không rõ nguyên nhân'}`)
        setIsFetching(false)
        return
      }

      addConsoleLog(body.message || 'Đã tạo fetch job')

      pollInterval = window.setInterval(async () => {
        try {
          const statusRes = await apiFetch(`${apiUrl}/api/fetch-status`)
          const status = await statusRes.json()

          if (status.logs?.length) {
            setConsoleOutput(status.logs)
          }

          setProgress(status.progress || 0)

          if (!status.is_running) {
            window.clearInterval(pollInterval)
            setIsFetching(false)
            setProgress(100)
            addConsoleLog('Fetch hoàn tất')
            toast.success('Fetch hoàn tất')
            onComplete?.()
          }
        } catch (err) {
          console.error('Status poll error:', err)
          if (err.message === 'Vui long dang nhap lai') {
            window.clearInterval(pollInterval)
            setIsFetching(false)
          }
        }
      }, 1000)
    } catch (err) {
      if (pollInterval) {
        window.clearInterval(pollInterval)
      }
      addConsoleLog(`Lỗi: ${err.message}`)
      toast.error(`Lỗi fetch: ${err.message}`)
      setIsFetching(false)
    }
  }

  const handleGetData = async () => {
    const nextStartDate = (startDate || '').trim() || latestDbTimestamp || null
    runFetch(nextStartDate, () => setChartReloadToken((prev) => prev + 1))
  }

  const handleFetchAllMarkets = async () => {
    const nextStartDate = (startDate || '').trim() || null
    runFetch(
      nextStartDate,
      () => setChartReloadToken((prev) => prev + 1),
      { provider: 'all', symbol: 'ALL', interval: fetchInterval },
    )
  }

  const handleSymbolChange = (nextSymbol) => {
    setSelectedSymbol(nextSymbol)
  }

  const dashboardActionLabel = currentUser
    ? (currentUser.full_name || currentUser.username || 'Dashboard')
    : 'Đăng nhập'
  const dashboardActionMeta = currentUser ? 'Dashboard' : 'Admin'
  const dashboardActionInitial = currentUser
    ? (currentUser.full_name || currentUser.username || 'D').slice(0, 1).toUpperCase()
    : 'D'
  const dropdownDisplayName = currentUser
    ? (currentUser.full_name || currentUser.username || 'Dashboard user')
    : 'Khach dashboard'
  const dropdownUsername = currentUser ? `@${currentUser.username || 'user'}` : '@guest'

  return (
    <div className="workspace-dashboard-shell workspace-dashboard-shell-home">
      <main className="workspace-main-pane">
        <header className="workspace-topbar workspace-topbar-home">
          <div className="workspace-header-brand">
            <img
              className="workspace-home-logo workspace-home-logo-mark"
              src="/brand/autotrade-mark.png?v=20260521c"
              alt="AutoTrade"
            />
            <div className="workspace-header-brand-copy">
              <strong>AutoTrade</strong>
              <small>Trang chủ hệ thống</small>
            </div>
          </div>

          <div className="workspace-topbar-actions">
            <div className="workspace-account-menu" ref={accountMenuRef}>
              <button className="workspace-dashboard-entry" type="button" onClick={() => setMenuOpen((prev) => !prev)}>
                <span className="workspace-dashboard-entry-icon">{dashboardActionInitial}</span>
                <span className="workspace-dashboard-entry-copy">
                  <strong>{dashboardActionLabel}</strong>
                  <small>{dashboardActionMeta}</small>
                </span>
              </button>

              {menuOpen ? (
                <div className="workspace-account-dropdown">
                  <div className="workspace-account-dropdown-head">
                    <strong>{dropdownDisplayName}</strong>
                    <span>{dropdownUsername}</span>
                  </div>
                  <button
                    className="workspace-account-dropdown-item"
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      onOpenDashboard()
                    }}
                  >
                    Dashboard
                  </button>
                  <button
                    className="workspace-account-dropdown-item"
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      onOpenDashboardProfile()
                    }}
                    disabled={!currentUser}
                  >
                    Thông tin cá nhân
                  </button>
                  <button
                    className="workspace-account-dropdown-item"
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      onOpenDashboardPassword()
                    }}
                    disabled={!currentUser}
                  >
                    Đổi mật khẩu
                  </button>
                  <button
                    className="workspace-account-dropdown-item danger"
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      if (currentUser) {
                        onLogout()
                      } else {
                        onOpenDashboard()
                      }
                    }}
                  >
                    {currentUser ? 'Đăng xuất' : 'Đăng nhập'}
                  </button>
                </div>
              ) : null}
            </div>
          </div>
        </header>

        <div className="workspace-stack">
          <section className="workspace-panel workspace-chart-panel">
            <div className="workspace-panel-head">
              <div>
                <span className="workspace-kicker">Chart</span>
                <h3>Biểu đồ thị trường</h3>
                <p>Kiểm tra dữ liệu đã đồng bộ và các lớp hiển thị ngay trong trang chủ.</p>
              </div>
              <label className="workspace-provider-select">
                <span>Sàn dữ liệu</span>
                <select value={provider} onChange={(e) => setProvider(e.target.value)} disabled={isFetching}>
                  {PROVIDER_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="workspace-provider-select">
                <span>Market</span>
                <select value={selectedSymbol} onChange={(e) => handleSymbolChange(e.target.value)} disabled={isFetching}>
                  {MARKET_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <FetchStep
              apiUrl={apiUrl}
              provider={provider}
              symbol={selectedSymbol}
              chartReloadToken={chartReloadToken}
              onUnauthorized={onUnauthorized}
            />
          </section>

          <section className="workspace-panel workspace-panel-soft">
            <div className="workspace-panel-head">
              <div>
                <span className="workspace-kicker">Đồng bộ</span>
                <h3>Fetch dữ liệu thị trường</h3>
                <p>Chọn nguồn dữ liệu, chạy fetch job và theo dõi log ngay tại đây.</p>
              </div>
            </div>

            <div className="workspace-fetch-grid workspace-fetch-grid-single">
              <div className="workspace-form-card">
                <label className="workspace-field">
                  <span>Nguồn dữ liệu</span>
                  <select value={provider} onChange={(e) => setProvider(e.target.value)} disabled={isFetching}>
                    {PROVIDER_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="workspace-field">
                  <span>Ngày bắt đầu (HCM)</span>
                  <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} disabled={isFetching} />
                </label>

                <label className="workspace-field">
                  <span>Interval fetch</span>
                  <select value={fetchInterval} onChange={(e) => setFetchInterval(e.target.value)} disabled={isFetching}>
                    {FETCH_INTERVAL_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="workspace-inline-note">
                  <strong>Cây nến DB gần nhất</strong>
                  <small>{latestDbTimestamp || 'chưa có dữ liệu'}</small>
                </div>

                <button className="btn btn-primary workspace-primary-action" onClick={handleGetData} disabled={isFetching}>
                  {isFetching ? 'Đang fetch dữ liệu...' : 'Chạy Fetch Job'}
                </button>
                <button className="btn btn-secondary workspace-primary-action" onClick={handleFetchAllMarkets} disabled={isFetching}>
                  Fetch tất cả sàn và mã
                </button>

                <div className="workspace-status-strip">
                  <span className={`workspace-status-dot ${isFetching ? 'running' : 'idle'}`} />
                  <strong>{isFetching ? 'Fetch job đang chạy' : 'Sẵn sàng chạy fetch'}</strong>
                  <small>{provider.toUpperCase()} • {fetchInterval.toUpperCase()}</small>
                </div>

                <div className="workspace-progress-card">
                  <div className="workspace-progress-meta">
                    <span>Tiến trình</span>
                    <strong>{progress}%</strong>
                  </div>
                  <div className="progress-bar-container">
                    <div className="progress-bar-fill" style={{ width: `${progress}%` }} />
                  </div>
                </div>
              </div>

              <div className="workspace-console-card">
                <div className="workspace-console-head">
                  <div>
                    <span className="workspace-kicker">Nhật ký</span>
                    <h4>Log fetch</h4>
                  </div>
                  <small>{consoleOutput.length} dòng</small>
                </div>
                <div className="workspace-console-body">
                  {consoleOutput.length === 0 ? (
                    <p className="workspace-console-empty">Nhấn Chạy Fetch Job để bắt đầu.</p>
                  ) : (
                    consoleOutput.map((line, index) => (
                      <p key={`${index}-${line}`} style={{ margin: '0 0 6px' }}>
                        {line}
                      </p>
                    ))
                  )}
                </div>
              </div>
            </div>
          </section>

          <MarketDataExplorer
            apiUrl={apiUrl}
            provider={provider}
            symbol={selectedSymbol}
            onUnauthorized={onUnauthorized}
          />
        </div>
      </main>
    </div>
  )
}
