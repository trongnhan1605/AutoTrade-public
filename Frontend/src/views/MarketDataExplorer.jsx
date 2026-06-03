import { useCallback, useEffect, useMemo, useState } from 'react'

const PROVIDERS = ['binance', 'bingx', 'bitget']
const SYMBOLS = ['BTCUSDT', 'XAUUSDT']
const INTERVALS = ['all', '5m', '15m', '1h', '4h', '1d', '1w', '1M']

function formatNumber(value) {
  return new Intl.NumberFormat('en-US').format(Number(value || 0))
}

function formatDateTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleString('sv-SE', { hour12: false })
}

function candleTime(candle) {
  return candle?.timestamp || candle?.open_time || candle?.Open_time || null
}

export default function MarketDataExplorer({ apiUrl, provider, symbol, onUnauthorized }) {
  const [selectedProvider, setSelectedProvider] = useState(provider || 'bitget')
  const [selectedSymbol, setSelectedSymbol] = useState(symbol || 'BTCUSDT')
  const [selectedInterval, setSelectedInterval] = useState('all')
  const [overview, setOverview] = useState([])
  const [candles, setCandles] = useState([])
  const [sampleInterval, setSampleInterval] = useState('1h')
  const [isLoadingOverview, setIsLoadingOverview] = useState(false)
  const [isLoadingCandles, setIsLoadingCandles] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (provider) setSelectedProvider(provider)
  }, [provider])

  useEffect(() => {
    if (symbol) setSelectedSymbol(symbol)
  }, [symbol])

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
      throw new Error('Login required')
    }
    return res
  }, [onUnauthorized])

  const loadOverview = useCallback(async () => {
    setIsLoadingOverview(true)
    setError('')
    try {
      const url = new URL(`${apiUrl}/api/market-data/overview`)
      if (selectedProvider !== 'all') url.searchParams.set('provider', selectedProvider)
      if (selectedSymbol !== 'all') url.searchParams.set('symbol', selectedSymbol)
      if (selectedInterval !== 'all') url.searchParams.set('interval', selectedInterval)
      const res = await apiFetch(url.toString())
      const body = await res.json()
      if (!res.ok || body.status === 'error') {
        throw new Error(body.error || `HTTP ${res.status}`)
      }
      setOverview(Array.isArray(body.data) ? body.data : [])
    } catch (err) {
      setError(err.message)
      setOverview([])
    } finally {
      setIsLoadingOverview(false)
    }
  }, [apiFetch, apiUrl, selectedProvider, selectedSymbol, selectedInterval])

  const loadCandles = useCallback(async (interval = sampleInterval) => {
    setIsLoadingCandles(true)
    setError('')
    try {
      const url = new URL(`${apiUrl}/api/chart-data`)
      url.searchParams.set('provider', selectedProvider === 'all' ? 'bitget' : selectedProvider)
      url.searchParams.set('symbol', selectedSymbol === 'all' ? 'BTCUSDT' : selectedSymbol)
      url.searchParams.set('interval', interval)
      url.searchParams.set('limit', '100')
      const res = await apiFetch(url.toString())
      const body = await res.json()
      if (!res.ok || body.status === 'error') {
        throw new Error(body.error || `HTTP ${res.status}`)
      }
      setSampleInterval(interval)
      setCandles(Array.isArray(body.data) ? body.data : [])
    } catch (err) {
      setError(err.message)
      setCandles([])
    } finally {
      setIsLoadingCandles(false)
    }
  }, [apiFetch, apiUrl, selectedProvider, selectedSymbol, sampleInterval])

  useEffect(() => {
    loadOverview()
  }, [loadOverview])

  useEffect(() => {
    const interval = selectedInterval === 'all' ? sampleInterval : selectedInterval
    loadCandles(interval)
  }, [loadCandles, selectedInterval, sampleInterval])

  const totals = useMemo(() => {
    return overview.reduce((acc, row) => {
      acc.candles += Number(row.candle_count || 0)
      acc.gaps += Number(row.gap_count || 0)
      return acc
    }, { candles: 0, gaps: 0 })
  }, [overview])

  const hasGap = totals.gaps > 0

  return (
    <section className="market-data-explorer">
      <div className="market-data-explorer-head">
        <div>
          <span className="workspace-kicker">DB Market Data</span>
          <h3>Market candle inspector</h3>
          <p>Read-only view from MARKET_CANDLES for checking downloaded candles before strategy work.</p>
        </div>
        <div className={`market-data-status ${hasGap ? 'warn' : 'ok'}`}>
          <span />
          <strong>{hasGap ? `${formatNumber(totals.gaps)} gap groups` : 'No gaps in current view'}</strong>
          <small>{formatNumber(totals.candles)} candles</small>
        </div>
      </div>

      <div className="market-data-toolbar">
        <label>
          <span>Provider</span>
          <select value={selectedProvider} onChange={(event) => setSelectedProvider(event.target.value)}>
            {PROVIDERS.map((item) => <option key={item} value={item}>{item.toUpperCase()}</option>)}
          </select>
        </label>
        <label>
          <span>Symbol</span>
          <select value={selectedSymbol} onChange={(event) => setSelectedSymbol(event.target.value)}>
            {SYMBOLS.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <label>
          <span>Timeframe</span>
          <select value={selectedInterval} onChange={(event) => setSelectedInterval(event.target.value)}>
            {INTERVALS.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <button className="btn btn-secondary" type="button" onClick={loadOverview} disabled={isLoadingOverview}>
          {isLoadingOverview ? 'Loading...' : 'Refresh overview'}
        </button>
        <button
          className="btn btn-secondary"
          type="button"
          onClick={() => loadCandles(selectedInterval === 'all' ? sampleInterval : selectedInterval)}
          disabled={isLoadingCandles}
        >
          {isLoadingCandles ? 'Loading...' : 'Reload sample'}
        </button>
      </div>

      {error ? <div className="market-data-error">{error}</div> : null}

      <div className="market-data-table-wrap">
        <table className="market-data-table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Symbol</th>
              <th>Market</th>
              <th>TF</th>
              <th>Candles</th>
              <th>First candle</th>
              <th>Last candle</th>
              <th>Gaps</th>
            </tr>
          </thead>
          <tbody>
            {overview.map((row) => (
              <tr key={`${row.provider}-${row.symbol}-${row.market_type}-${row.interval}`}>
                <td>{String(row.provider).toUpperCase()}</td>
                <td>{row.symbol}</td>
                <td>{row.market_type}</td>
                <td>{row.interval}</td>
                <td>{formatNumber(row.candle_count)}</td>
                <td>{formatDateTime(row.first_open_time)}</td>
                <td>{formatDateTime(row.last_open_time)}</td>
                <td className={Number(row.gap_count || 0) > 0 ? 'market-data-gap' : ''}>{formatNumber(row.gap_count)}</td>
              </tr>
            ))}
            {!overview.length && !isLoadingOverview ? (
              <tr>
                <td colSpan="8" className="market-data-empty">No rows found.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      <div className="market-data-sample-head">
        <div>
          <h4>Latest 100 candles</h4>
          <small>{selectedProvider.toUpperCase()} {selectedSymbol} {sampleInterval}</small>
        </div>
        <div className="market-data-sample-tabs">
          {INTERVALS.filter((item) => item !== 'all').map((item) => (
            <button
              key={item}
              className={sampleInterval === item ? 'active' : ''}
              type="button"
              onClick={() => loadCandles(item)}
              disabled={isLoadingCandles}
            >
              {item}
            </button>
          ))}
        </div>
      </div>

      <div className="market-data-table-wrap compact">
        <table className="market-data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Open</th>
              <th>High</th>
              <th>Low</th>
              <th>Close</th>
              <th>Volume</th>
            </tr>
          </thead>
          <tbody>
            {candles.map((candle, index) => (
              <tr key={`${candleTime(candle)}-${index}`}>
                <td>{formatDateTime(candleTime(candle))}</td>
                <td>{Number(candle.Open_price).toFixed(2)}</td>
                <td>{Number(candle.High_price).toFixed(2)}</td>
                <td>{Number(candle.Low_price).toFixed(2)}</td>
                <td>{Number(candle.Close_price).toFixed(2)}</td>
                <td>{Number(candle.Volume || 0).toFixed(4)}</td>
              </tr>
            ))}
            {!candles.length && !isLoadingCandles ? (
              <tr>
                <td colSpan="6" className="market-data-empty">No candle sample found.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </section>
  )
}
