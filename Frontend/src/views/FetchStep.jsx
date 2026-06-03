import React, { useCallback, useEffect, useState, useRef } from 'react'
import { toast } from '../utils/toastNotification'
import { TradingViewLikeChart as AdvancedChart } from './TradingViewLikeChart'

function extractChartCandles(responseBody) {
  if (Array.isArray(responseBody?.data)) {
    return responseBody.data
  }
  if (Array.isArray(responseBody?.data?.candles)) {
    return responseBody.data.candles
  }
  if (Array.isArray(responseBody?.candles)) {
    return responseBody.candles
  }
  return []
}

function extractChartExtrema(responseBody) {
  return responseBody?.extrema || responseBody?.data?.extrema || null
}

function extractChartIndicators(responseBody) {
  return responseBody?.indicators || responseBody?.data?.indicators || []
}

export default function FetchStep(props) {
  const {
    apiUrl,
    provider,
    symbol = 'BTCUSDT',
    chartReloadToken,
    onUnauthorized
  } = props

  const [selectedTimeframe, setSelectedTimeframe] = useState('1h')
  const [chartStartDate, setChartStartDate] = useState('')
  const [chartEndDate, setChartEndDate] = useState('')
  const [chartLimit, setChartLimit] = useState(null)
  const [priceMin] = useState('')
  const [priceMax] = useState('')
  const [isUpdatingExtrema, setIsUpdatingExtrema] = useState(false)
  const [isDetectingFVG, setIsDetectingFVG] = useState(false)
  const [isDetectingTriangles, setIsDetectingTriangles] = useState(false)
  const [isDetectingStreamingTriangles, setIsDetectingStreamingTriangles] = useState(false)
  const [isLoadingTradeOverlay, setIsLoadingTradeOverlay] = useState(false)
  const [loadingChart, setLoadingChart] = useState(false)
  const [strategyReportFile, setStrategyReportFile] = useState('')
  const [tradeOverlay, setTradeOverlay] = useState(null)
  const [triangleOverlay, setTriangleOverlay] = useState(null)
  const [tradeTrianglePatterns, setTradeTrianglePatterns] = useState([])
  const [tradeTrendlinePatterns, setTradeTrendlinePatterns] = useState([])
  const [triangleMaxPatterns, setTriangleMaxPatterns] = useState(10)
  const [triangleAllowOverlap, setTriangleAllowOverlap] = useState(false)
  const [triangleTypeFilter, setTriangleTypeFilter] = useState('all')
  const [triangleBreakoutFilter, setTriangleBreakoutFilter] = useState('all')
  const [extremaMethod, setExtremaMethod] = useState('peak_bottom')
  const [fractalLookback, setFractalLookback] = useState(2)
  const [zigzagThresholdType, setZigzagThresholdType] = useState('atr')
  const [zigzagAtrMultiplier, setZigzagAtrMultiplier] = useState(0.8)
  const [zigzagPercent, setZigzagPercent] = useState(0.5)
  const [streamingTriangleExtrema, setStreamingTriangleExtrema] = useState(null)
  const [indicatorOverlay, setIndicatorOverlay] = useState([])
  const [showRSIPanel, setShowRSIPanel] = useState(true)
  const [showMACDPanel, setShowMACDPanel] = useState(true)
  const chartContainerRef = useRef(null)
  const canvasRef = useRef(null)
  const chartInstanceRef = useRef(null)
  const drawingSaveTimerRef = useRef(null)
  const chartCandlesRef = useRef([])
  const chartDbRefreshTimerRef = useRef(null)
  
  // API URL - use environment variable or default
  const API_URL = apiUrl || import.meta.env.VITE_API_URL || window.location.origin
  const selectedSymbol = symbol || 'BTCUSDT'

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

  const saveChartDrawings = useCallback((drawings, timeframe = selectedTimeframe, providerOverride = provider) => {
    if (drawingSaveTimerRef.current) {
      window.clearTimeout(drawingSaveTimerRef.current)
    }
    drawingSaveTimerRef.current = window.setTimeout(async () => {
      try {
        await apiFetch(`${API_URL}/api/chart-drawings`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            provider: providerOverride,
            symbol: selectedSymbol,
            interval: timeframe,
            drawings,
          }),
        })
      } catch (err) {
        console.error('Failed to save chart drawings:', err)
      }
    }, 450)
  }, [API_URL, apiFetch, provider, selectedSymbol, selectedTimeframe])

  const loadChartDrawings = useCallback(async (timeframe = selectedTimeframe, providerOverride = provider) => {
    try {
      const url = new URL(`${API_URL}/api/chart-drawings`)
      url.searchParams.append('provider', providerOverride)
      url.searchParams.append('symbol', selectedSymbol)
      url.searchParams.append('interval', timeframe)
      const res = await apiFetch(url.toString())
      const body = await res.json()
      if (!res.ok || body.status === 'error') {
        throw new Error(body.error || `HTTP ${res.status}`)
      }
      chartInstanceRef.current?.setDrawings(body?.data?.drawings || [])
    } catch (err) {
      console.error('Failed to load chart drawings:', err)
    }
  }, [API_URL, apiFetch, provider, selectedSymbol, selectedTimeframe])

  const emptyExtrema = { peaks: [], bottoms: [], sh: [], sl: [] }
  const toolGroupStyle = {
    border: '1px solid rgba(0, 194, 255, 0.16)',
    borderRadius: '18px',
    padding: '0.85rem',
    background: 'rgba(5, 8, 22, 0.58)',
    display: 'flex',
    gap: '0.75rem',
    flexWrap: 'wrap',
    alignItems: 'center',
  }
  const toolGroupTitleStyle = {
    width: '100%',
    fontSize: '12px',
    fontWeight: 700,
    color: 'var(--color-cyan-glow)',
    textTransform: 'uppercase',
    letterSpacing: '0.04em',
  }

  const getFilteredTrianglePatterns = useCallback((overlay, typeFilter = triangleTypeFilter, breakoutFilter = triangleBreakoutFilter) => {
    if (!overlay || !Array.isArray(overlay.patterns)) {
      return []
    }

    return overlay.patterns.filter((pattern) => {
      const patternType = String(pattern?.triangle_type || 'symmetrical').toLowerCase()
      const breakoutDirection = String(pattern?.breakout?.direction || 'none').toLowerCase()
      const typeMatch = typeFilter === 'all' || patternType === typeFilter
      const breakoutMatch = breakoutFilter === 'all' || breakoutDirection === breakoutFilter
      return typeMatch && breakoutMatch
    })
  }, [triangleTypeFilter, triangleBreakoutFilter])

  const getCombinedTrianglePatterns = useCallback((manualOverlay = triangleOverlay, tradePatterns = tradeTrianglePatterns) => {
    const manualPatterns = getFilteredTrianglePatterns(manualOverlay)
    return [...manualPatterns, ...(Array.isArray(tradePatterns) ? tradePatterns : [])]
  }, [getFilteredTrianglePatterns, triangleOverlay, tradeTrianglePatterns])

  const buildTradeTrendlinePatterns = (trades) => {
    if (!Array.isArray(trades)) {
      return []
    }

    const intervalMs = 4 * 60 * 60 * 1000
    const toTime = (line, idx, anchorKey) => {
      if (line?.[anchorKey]) {
        return line[anchorKey]
      }
      const baseTime = line?.base_time ? new Date(line.base_time) : null
      if (!baseTime || Number.isNaN(baseTime.getTime()) || !Number.isFinite(Number(idx))) {
        return null
      }
      return new Date(baseTime.getTime() + Number(idx) * intervalMs).toISOString()
    }
    const lineValueAt = (line, idx) => Number(line.slope) * Number(idx) + Number(line.intercept)
    const normalizeLine = (line, trade, role) => {
      if (!line || !Number.isFinite(Number(line.anchor_a_idx)) || !Number.isFinite(Number(line.anchor_b_idx))) {
        return null
      }
      const startIdx = Number(line.display_start_idx ?? line.anchor_a_idx)
      const anchorEndIdx = Math.max(Number(line.anchor_b_idx), Number(line.anchor_a_idx) + 1)
      const entryTime = trade?.entry_time ? new Date(trade.entry_time) : null
      const projectedEntryIdx = entryTime && !Number.isNaN(entryTime.getTime()) && line.base_time
        ? Math.ceil((entryTime.getTime() - new Date(line.base_time).getTime()) / intervalMs)
        : anchorEndIdx
      const projectedEndIdx = line.project_to_entry ? Math.max(anchorEndIdx, projectedEntryIdx) : anchorEndIdx
      const startTime = line.display_start_time || toTime(line, startIdx, startIdx === Number(line.anchor_b_idx) ? 'anchor_b_time' : 'anchor_a_time')
      const endTime = line.project_to_entry
        ? (trade?.entry_time || toTime(line, projectedEndIdx, 'anchor_b_time'))
        : toTime(line, projectedEndIdx, 'anchor_b_time')
      if (!startTime || !endTime) return null
      return {
        ...line,
        role,
        start_idx: startIdx,
        end_idx: projectedEndIdx,
        start_time: startTime,
        end_time: endTime,
        start_price: lineValueAt(line, startIdx),
        end_price: Number.isFinite(Number(line.display_end_price))
          ? Number(line.display_end_price)
          : lineValueAt(line, projectedEndIdx),
        show_anchor_labels: false,
        show_label: false,
      }
    }

    const seen = new Set()
    return trades
      .map((trade) => {
        const signalLine = normalizeLine(trade?.meta?.signal_line, trade, 'signal')
        const targetLine = normalizeLine(trade?.meta?.target_line, trade, 'target')
        if (!signalLine && !targetLine) return null
        const key = `${signalLine?.kind || '-'}-${signalLine?.anchor_a_idx || '-'}-${signalLine?.anchor_b_idx || '-'}-${targetLine?.kind || '-'}-${targetLine?.anchor_a_idx || '-'}-${targetLine?.anchor_b_idx || '-'}`
        if (seen.has(key)) return null
        seen.add(key)
        return {
          source: 'shsl_trade_report',
          signal_line: signalLine,
          target_line: targetLine,
          linked_trade: {
            entry_time: trade?.entry_time,
            exit_time: trade?.exit_time,
            order_type: trade?.order_type,
            side: trade?.side,
          },
        }
      })
      .filter(Boolean)
  }

  const buildBarrierTrendlinePatterns = (barrierLines) => {
    if (!Array.isArray(barrierLines)) {
      return []
    }

    const intervalMs = 4 * 60 * 60 * 1000
    const toTime = (line, idx, anchorKey) => {
      if (line?.[anchorKey]) {
        return line[anchorKey]
      }
      const baseTime = line?.base_time ? new Date(line.base_time) : null
      if (!baseTime || Number.isNaN(baseTime.getTime()) || !Number.isFinite(Number(idx))) {
        return null
      }
      return new Date(baseTime.getTime() + Number(idx) * intervalMs).toISOString()
    }
    const lineValueAt = (line, idx) => Number(line.slope) * Number(idx) + Number(line.intercept)
    const normalizeBarrierLine = (record) => {
      const line = record?.line || record
      if (!line || !Number.isFinite(Number(line.anchor_a_idx)) || !Number.isFinite(Number(line.anchor_b_idx))) {
        return null
      }
      const startIdx = Number(line.display_start_idx ?? line.anchor_a_idx)
      const endIdx = Number(line.display_end_idx ?? record?.quote_idx ?? line.anchor_b_idx)
      const startTime = line.display_start_time || toTime(line, startIdx, startIdx === Number(line.anchor_b_idx) ? 'anchor_b_time' : 'anchor_a_time')
      const endTime = line.display_end_time || record?.quote_time || toTime(line, endIdx, 'anchor_b_time')
      if (!startTime || !endTime) return null
      return {
        ...line,
        role: 'barrier',
        start_idx: startIdx,
        end_idx: endIdx,
        start_time: startTime,
        end_time: endTime,
        start_price: lineValueAt(line, startIdx),
        end_price: Number.isFinite(Number(line.display_end_price))
          ? Number(line.display_end_price)
          : lineValueAt(line, endIdx),
        show_anchor_labels: false,
        show_label: false,
        width: record?.selected_for_order ? 1.5 : 1,
        dash: record?.selected_for_order ? [7, 5] : [4, 5],
        color: line.kind === 'upper'
          ? (record?.selected_for_order ? 'rgba(124, 58, 237, 0.45)' : 'rgba(124, 58, 237, 0.22)')
          : (record?.selected_for_order ? 'rgba(8, 145, 178, 0.45)' : 'rgba(8, 145, 178, 0.22)'),
      }
    }

    const seen = new Set()
    return barrierLines
      .map((record) => {
        const signalLine = normalizeBarrierLine(record)
        if (!signalLine) return null
        const key = `${record?.decision_idx}-${signalLine.kind}-${signalLine.anchor_a_idx}-${signalLine.anchor_b_idx}-${signalLine.end_idx}`
        if (seen.has(key)) return null
        seen.add(key)
        return {
          source: 'shsl_barrier_report',
          signal_line: signalLine,
          barrier: {
            kind: record?.barrier_kind,
            eligible_side: record?.eligible_side,
            decision_time: record?.decision_time,
            can_place_limit: record?.can_place_limit,
            selected_for_order: record?.selected_for_order,
          },
        }
      })
      .filter(Boolean)
  }

  const toDateInputValue = (value) => {
    if (!value) return null
    if (typeof value === 'string') {
      const match = value.match(/^(\d{4}-\d{2}-\d{2})/)
      if (match) {
        return match[1]
      }
    }
    const parsed = new Date(value)
    if (Number.isNaN(parsed.getTime())) {
      return null
    }
    return parsed.toISOString().slice(0, 10)
  }

  const extractReportYearRange = (fileName) => {
    const match = String(fileName || '').match(/(?:^|_)(20\d{2})(?:_|\.|$)/)
    if (!match) {
      return null
    }

    const year = match[1]
    return {
      startDate: `${year}-01-01`,
      endDate: `${year}-12-31`,
      label: year,
    }
  }

  const normalizeReportTimeframe = (interval) => {
    const normalized = String(interval || '').trim().toLowerCase()
    const supported = new Set(['5m', '15m', '1h', '4h', '1d', '1w', '1m'])
    if (!supported.has(normalized)) {
      return null
    }
    return normalized === '1m' ? '1M' : normalized
  }

  const firstNormalizedReportTimeframe = (...values) => {
    for (const value of values) {
      const timeframe = normalizeReportTimeframe(value)
      if (timeframe) {
        return timeframe
      }
    }
    return null
  }

  const reportActualKey = (timeframe, boundary) => {
    const normalized = normalizeReportTimeframe(timeframe)
    if (!normalized) {
      return null
    }
    return `actual_${normalized}_${boundary}`
  }

  const getReportRangeBoundary = (meta, preferredTimeframe, boundary) => {
    const safeMeta = meta || {}
    const dateKey = boundary === 'start' ? 'start_date' : 'end_date'
    const candidates = [
      reportActualKey(preferredTimeframe, boundary),
      `requested_${dateKey}`,
      dateKey,
      ...Object.keys(safeMeta).filter((key) => key.startsWith('actual_') && key.endsWith(`_${boundary}`)),
    ].filter(Boolean)

    for (const key of [...new Set(candidates)]) {
      if (safeMeta[key]) {
        return safeMeta[key]
      }
    }
    return null
  }

  const deriveTradeOverlayConfig = (report, fileName) => {
    const trades = Array.isArray(report?.trades) ? report.trades : []
    const candidateTimes = trades
      .flatMap((trade) => [trade?.entry_time, trade?.exit_time])
      .filter(Boolean)
      .map((value) => ({
        raw: value,
        date: new Date(value),
      }))
      .filter((value) => !Number.isNaN(value.date.getTime()))
      .sort((left, right) => left.date.getTime() - right.date.getTime())

    const reportSignalTimeframe = firstNormalizedReportTimeframe(
      report?.summary?.signal_interval,
      report?.signal_interval,
      report?.meta?.signal_interval
    )
    const reportExecutionTimeframe = firstNormalizedReportTimeframe(
      report?.summary?.intrabar_interval,
      report?.intrabar_interval,
      report?.execution_interval,
      report?.summary?.execution_interval,
      report?.meta?.intrabar_interval,
      report?.meta?.execution_interval
    )
    const chartTimeframe = normalizeReportTimeframe(selectedTimeframe) || selectedTimeframe
    const metaStart = getReportRangeBoundary(report?.meta, chartTimeframe, 'start')
    const metaEnd = getReportRangeBoundary(report?.meta, chartTimeframe, 'end')

    const strategyRange = (metaStart || metaEnd)
      ? {
          startDate: toDateInputValue(metaStart),
          endDate: toDateInputValue(metaEnd),
          label: [toDateInputValue(metaStart), toDateInputValue(metaEnd)].filter(Boolean).join(' -> '),
        }
      : (
          candidateTimes.length > 0
            ? {
                startDate: toDateInputValue(candidateTimes[0].raw),
                endDate: toDateInputValue(candidateTimes[candidateTimes.length - 1].raw),
                label: `${toDateInputValue(candidateTimes[0].raw)} -> ${toDateInputValue(candidateTimes[candidateTimes.length - 1].raw)}`,
              }
            : extractReportYearRange(fileName)
        )

    return {
      provider: String(report?.meta?.provider || provider || 'binance').toLowerCase(),
      timeframe: chartTimeframe,
      reportTimeframe: chartTimeframe,
      signalTimeframe: reportSignalTimeframe,
      executionTimeframe: reportExecutionTimeframe,
      range: strategyRange || {
        startDate: chartStartDate,
        endDate: chartEndDate,
        label: [chartStartDate, chartEndDate].filter(Boolean).join(' -> ') || 'current range',
      },
    }
  }

  const applyDefaultRange = (timeframe) => {
    setChartStartDate('')
    setChartEndDate('')
    setChartLimit(null)
    fetchChartData(timeframe, { startDate: '', endDate: '' }, null)
  }

  // Auto-load chart on mount and when the market-data provider changes.
  useEffect(() => {
    applyDefaultRange(selectedTimeframe)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider, selectedSymbol])

  const loadAllTimeRange = async () => {
    console.log('[FETCHSTEP] loadAllTimeRange called')
    try {
      // Fetch earliest and latest dates from database
      console.log(`[FETCHSTEP] Fetching from ${API_URL}`)
      const [earliestRes, latestRes] = await Promise.all([
        apiFetch(`${API_URL}/api/earliest-db-date?provider=${provider}&symbol=${encodeURIComponent(selectedSymbol)}`),
        apiFetch(`${API_URL}/api/latest-db-date?provider=${provider}&symbol=${encodeURIComponent(selectedSymbol)}`)
      ])

      console.log(`[FETCHSTEP] Responses - earliest: ${earliestRes.status}, latest: ${latestRes.status}`)

      if (!earliestRes.ok || !latestRes.ok) {
        console.error(`[FETCHSTEP] Fetch error: earliest=${earliestRes.status}, latest=${latestRes.status}`)
        toast.error(`API error: earliest=${earliestRes.status}, latest=${latestRes.status}`)
        return
      }

      const earliestData = await earliestRes.json()
      const latestData = await latestRes.json()

      console.log('[FETCHSTEP] Earliest data:', earliestData)
      console.log('[FETCHSTEP] Latest data:', latestData)

      const earliestValue = earliestData.first_date || earliestData?.data?.earliest_date
      const latestValue = latestData.last_date || latestData?.data?.latest_date

      if (earliestValue && latestValue) {
        // Parse ISO dates and format as YYYY-MM-DD
        const firstDate = earliestValue.split('T')[0]
        const lastDate = latestValue.split('T')[0]
        
        console.log(`[FETCHSTEP] Setting dates: ${firstDate} to ${lastDate}`)
        setChartStartDate(firstDate)
        setChartEndDate(lastDate)
        setChartLimit(null)
        
        // Fetch chart data with the full range
        fetchChartData(selectedTimeframe, { startDate: firstDate, endDate: lastDate }, null)
      } else {
        console.warn('[FETCHSTEP] Missing first_date or last_date in response:', { earliestData, latestData })
        toast.error('Error: Could not get date range from database')
      }
    } catch (err) {
      console.error('[FETCHSTEP] Error loading all-time range:', err)
      toast.error('Error loading all-time range: ' + err.message)
    }
  }

  useEffect(() => {
    if (chartReloadToken) {
      fetchChartData(selectedTimeframe)
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chartReloadToken])

  // Fetch chart data from database
  const fetchChartData = async (timeframe, rangeOverride, limitOverride, providerOverride = provider, options = {}) => {
    if (!options.silent) setLoadingChart(true)
    try {
      const rangeStart = rangeOverride?.startDate ?? chartStartDate
      const rangeEnd = rangeOverride?.endDate ?? chartEndDate
      const limitValue = limitOverride ?? chartLimit
      
      // Build URL with date range
      const url = new URL(`${API_URL}/api/chart-data`)
      url.searchParams.append('symbol', selectedSymbol)
      url.searchParams.append('provider', providerOverride)
      url.searchParams.append('interval', timeframe)
      if (rangeStart) {
        url.searchParams.append('start_date', rangeStart)
      }
      if (rangeEnd) {
        url.searchParams.append('end_date', rangeEnd)
      }
      if (limitValue) {
        url.searchParams.append('limit', limitValue)
      }
      
      const res = await apiFetch(url.toString())
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        const message = data?.error || data?.message || `Chart API HTTP ${res.status}`
        console.error('Chart API failed:', message, data)
        toast.error(message)
        return null
      }
      const candles = extractChartCandles(data)
      if (candles.length > 0) {
        chartCandlesRef.current = candles
        const extrema = extractChartExtrema(data)
        const indicators = extractChartIndicators(data)
        setIndicatorOverlay(indicators)
        console.log(`Loaded ${candles.length} candles for ${timeframe}`)
        setTriangleOverlay(null)
        setStreamingTriangleExtrema(null)
        chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(null, tradeTrianglePatterns))
        chartInstanceRef.current?.setTrendlinePatterns(tradeTrendlinePatterns)
        renderChart(candles, extrema, {
          ignoreStreamingExtrema: true,
          indicators,
          timeframe,
          provider: providerOverride,
        })
        return candles

        // Don't auto-detect FVG - user must click "Detect FVG" button manually
        // This reduces CPU usage on initial load
        // await detectAndApplyFVG(timeframe, rangeStart, rangeEnd, limitValue)
      }
      toast.error('Chart API did not return candle data')
      return null
    } catch (err) {
      console.log('Failed to fetch chart data:', err)
      return null
    } finally {
      if (!options.silent) setLoadingChart(false)
    }
  }

  useEffect(() => {
    const scheduleNextDbRefresh = () => {
      const now = new Date()
      const next = new Date(now)
      next.setSeconds(0, 0)
      next.setMinutes(Math.floor(now.getMinutes() / 5) * 5 + 6)
      if (next <= now) {
        next.setMinutes(next.getMinutes() + 5)
      }
      chartDbRefreshTimerRef.current = window.setTimeout(async () => {
        await fetchChartData(selectedTimeframe, { startDate: '', endDate: '' }, null, provider, { silent: true })
        scheduleNextDbRefresh()
      }, Math.max(1000, next.getTime() - now.getTime()))
    }
    scheduleNextDbRefresh()
    return () => {
      if (chartDbRefreshTimerRef.current) window.clearTimeout(chartDbRefreshTimerRef.current)
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [API_URL, provider, selectedSymbol, selectedTimeframe])

  // Render advanced interactive chart
  const renderChart = (data, extrema, options = {}) => {
    if (!chartContainerRef.current || !data || data.length === 0) {
      console.warn('Chart render skipped: no data')
      return
    }

    try {
      // Create canvas if not exists
      if (!canvasRef.current) {
        const canvas = document.createElement('canvas')
        canvasRef.current = canvas
        chartContainerRef.current.innerHTML = ''
        chartContainerRef.current.appendChild(canvas)
      }

      const canvas = canvasRef.current
      const container = chartContainerRef.current
      
      // Set full width and fixed height
      canvas.width = Math.max(container.clientWidth || container.offsetWidth || 0, 960)
      canvas.height = Math.max(container.clientHeight || container.offsetHeight || 0, 560)
      
      // Create or update chart instance
      if (!chartInstanceRef.current) {
        chartInstanceRef.current = new AdvancedChart(canvas, [], { deferInitialRender: true })
      }
      const drawingTimeframe = options.timeframe || selectedTimeframe
      const drawingProvider = options.provider || provider
      chartInstanceRef.current.setDrawingsChangeHandler?.((drawings) => {
        saveChartDrawings(drawings, drawingTimeframe, drawingProvider)
      })
      const effectiveExtrema = options.ignoreStreamingExtrema ? extrema : (streamingTriangleExtrema || extrema)
      const effectiveIndicators = options.indicators || indicatorOverlay
      chartInstanceRef.current.batchUpdate(() => {
        chartInstanceRef.current.setData(data)
        chartInstanceRef.current.setIndicatorData?.(effectiveIndicators)
        chartInstanceRef.current.setIndicatorVisibility({
          showRSI: showRSIPanel,
          showMACD: showMACDPanel,
        })
        chartInstanceRef.current.setExtremaData(effectiveExtrema)
        chartInstanceRef.current.setTradeMarkers(tradeOverlay?.trades || [])
        chartInstanceRef.current.setSignalMarkers(tradeOverlay?.signalMarkers || [])
        chartInstanceRef.current.setTrianglePatterns(getCombinedTrianglePatterns(triangleOverlay, tradeTrianglePatterns))
        chartInstanceRef.current.setTrendlinePatterns(tradeTrendlinePatterns)

        if (priceMin && priceMax) {
          chartInstanceRef.current.setPriceRange(priceMin, priceMax)
        }
      })
      loadChartDrawings(drawingTimeframe, drawingProvider)

      console.log(`Advanced chart rendered with ${data.length} candles`)
    } catch (err) {
      console.error('Error rendering chart:', err)
    }
  }

  const handleTimeframeChange = (timeframe) => {
    setSelectedTimeframe(timeframe)
    applyDefaultRange(timeframe)
  }

  const handleUpdateExtrema = async () => {
    setIsUpdatingExtrema(true)
    try {
      const res = await apiFetch(`${API_URL}/api/update-extrema`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          provider,
          symbol: selectedSymbol,
          interval: selectedTimeframe,
          start_date: chartStartDate || undefined,
          end_date: chartEndDate || undefined,
          extrema_method: extremaMethod,
          fractal_lookback: fractalLookback,
          zigzag_threshold_type: zigzagThresholdType,
          zigzag_atr_multiplier: zigzagAtrMultiplier,
          zigzag_percent: zigzagPercent
        })
      })
      const body = await res.json()
      if (!res.ok) {
        console.error('Update extrema failed:', body)
        toast.error(body.error || 'Update extrema failed')
        return
      }
      console.log('Update extrema done:', body)
      if (body?.counts) {
        toast.success(`Updated ${body.extrema_method || extremaMethod}: peaks ${body.counts.peaks}, bottoms ${body.counts.bottoms}, SH ${body.counts.sh}, SL ${body.counts.sl}`)
      } else {
        toast.success('Update extremas completed')
      }
      setStreamingTriangleExtrema(null)
      await fetchChartData(selectedTimeframe, null, null, provider)
    } catch (err) {
      console.error('Update extrema error:', err)
      toast.error('Update extrema error: ' + err.message)
    } finally {
      setIsUpdatingExtrema(false)
    }
  }

  const detectAndApplyFVG = async (timeframe, startDate, endDate, limitValue) => {
    setIsDetectingFVG(true)
    try {
      const res = await apiFetch(`${API_URL}/api/detect-fvg`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          provider,
          symbol: selectedSymbol,
          interval: timeframe,
          start_date: startDate || undefined,
          end_date: endDate || undefined,
          limit: limitValue || undefined,
          lookback_bars: 5
        })
      })
      const body = await res.json()
      if (!res.ok) {
        console.error('Detect FVG failed:', body)
        return
      }
      console.log('Detect FVG done:', body)
      if (chartInstanceRef.current) {
        chartInstanceRef.current.setFVGData({
          bullish: body.bullish_fvg || [],
          bearish: body.bearish_fvg || []
        })
      }
    } catch (err) {
      console.error('Detect FVG error:', err)
    } finally {
      setIsDetectingFVG(false)
    }
  }

  const handleDetectFVG = async () => {
    await detectAndApplyFVG(selectedTimeframe, chartStartDate, chartEndDate, chartLimit)
  }

  const handleDetectTriangles = async () => {
    setIsDetectingTriangles(true)
    try {
      const url = new URL(`${API_URL}/api/detect-triangles`)
      url.searchParams.append('provider', provider)
      url.searchParams.append('symbol', selectedSymbol)
      url.searchParams.append('interval', selectedTimeframe)
      if (chartStartDate) {
        url.searchParams.append('start_date', chartStartDate)
      }
      if (chartEndDate) {
        url.searchParams.append('end_date', chartEndDate)
      }
      if (chartLimit) {
        url.searchParams.append('limit', chartLimit)
      }
      url.searchParams.append('max_patterns', String(triangleMaxPatterns || 10))
      url.searchParams.append('allow_overlap', triangleAllowOverlap ? 'true' : 'false')

      const res = await apiFetch(url.toString())

      const body = await res.json()
      if (!res.ok) {
        toast.error(body.error || 'Triangle detection failed')
        return
      }

      const patterns = Array.isArray(body.patterns) ? body.patterns : []
      if (patterns.length === 0) {
        setTriangleOverlay(null)
        chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(null, tradeTrianglePatterns))
        toast.success(`No triangle found on ${selectedTimeframe} in current range`)
        return
      }

      const nextOverlay = {
        interval: body.interval,
        range: body.range,
        settings: body.settings,
        summary: body.summary,
        patterns,
      }
      setTriangleOverlay(nextOverlay)
      chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(nextOverlay, tradeTrianglePatterns))
      toast.success(`Detected ${patterns.length} triangle pattern(s) on ${body.interval}`)
    } catch (err) {
      console.error('Triangle detection error:', err)
      toast.error('Triangle detection error: ' + err.message)
    } finally {
      setIsDetectingTriangles(false)
    }
  }

  const handleDetectStreamingTriangles = async () => {
    setIsDetectingStreamingTriangles(true)
    setStreamingTriangleExtrema(emptyExtrema)
    chartInstanceRef.current?.setExtremaData(emptyExtrema)
    try {
      const url = new URL(`${API_URL}/api/detect-streaming-triangles`)
      url.searchParams.append('provider', provider)
      url.searchParams.append('symbol', selectedSymbol)
      url.searchParams.append('interval', selectedTimeframe)
      if (chartStartDate) {
        url.searchParams.append('start_date', chartStartDate)
      }
      if (chartEndDate) {
        url.searchParams.append('end_date', chartEndDate)
      }
      if (chartLimit) {
        url.searchParams.append('limit', chartLimit)
      }

      const res = await apiFetch(url.toString())
      const body = await res.json()
      if (!res.ok) {
        toast.error(body.error || 'Streaming triangle detection failed')
        return
      }

      const patterns = Array.isArray(body.patterns) ? body.patterns : []
      const nextExtrema = {
        peaks: Array.isArray(body.extrema?.peaks) ? body.extrema.peaks : [],
        bottoms: Array.isArray(body.extrema?.bottoms) ? body.extrema.bottoms : [],
        sh: Array.isArray(body.extrema?.sh) ? body.extrema.sh : [],
        sl: Array.isArray(body.extrema?.sl) ? body.extrema.sl : [],
      }
      setStreamingTriangleExtrema(nextExtrema)
      chartInstanceRef.current?.setExtremaData(nextExtrema)

      if (patterns.length === 0) {
        setTriangleOverlay(null)
        chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(null, tradeTrianglePatterns))
        toast.success(`No streaming triangle found on ${selectedTimeframe}, but extrema were refreshed from filtered detection`)
        return
      }

      const nextOverlay = {
        interval: body.interval,
        range: body.range,
        settings: body.settings,
        summary: body.summary,
        patterns,
      }
      setTriangleOverlay(nextOverlay)
      chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(nextOverlay, tradeTrianglePatterns))
      toast.success(`Detected ${patterns.length} streaming triangle(s) on ${body.interval} and refreshed Peak/Bottom/SH/SL markers`)
    } catch (err) {
      console.error('Streaming triangle detection error:', err)
      toast.error('Streaming triangle detection error: ' + err.message)
    } finally {
      setIsDetectingStreamingTriangles(false)
    }
  }

  const handleClearTriangleOverlay = () => {
    setTriangleOverlay(null)
    setStreamingTriangleExtrema(null)
    chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(null, tradeTrianglePatterns))
    chartInstanceRef.current?.setExtremaData(emptyExtrema)
  }

  useEffect(() => {
    chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(triangleOverlay, tradeTrianglePatterns))
  }, [getCombinedTrianglePatterns, triangleOverlay, tradeTrianglePatterns])

  useEffect(() => {
    chartInstanceRef.current?.setIndicatorVisibility({
      showRSI: showRSIPanel,
      showMACD: showMACDPanel,
    })
  }, [showRSIPanel, showMACDPanel])

  const handleLoadTradeOverlay = async () => {
    const rawReportFile = strategyReportFile.trim()
    const reportFile = rawReportFile.toLowerCase().endsWith('.json')
      ? rawReportFile
      : `${rawReportFile}.json`
    if (!reportFile) {
      toast.error('Please enter a strategy report JSON file name')
      return
    }

    setIsLoadingTradeOverlay(true)
    try {
      const reportUrl = new URL(`${API_URL}/api/strategy-report`)
      reportUrl.searchParams.append('file', reportFile)
      const res = await apiFetch(reportUrl.toString())
      const contentType = res.headers.get('content-type') || ''
      if (!contentType.includes('application/json')) {
        const rawText = await res.text()
        const snippet = rawText.slice(0, 120).replace(/\s+/g, ' ').trim()
        throw new Error(`Strategy report API did not return JSON. Response starts with: ${snippet}`)
      }

      const body = await res.json()
      if (!res.ok) {
        toast.error(body.error || 'Failed to load strategy report')
        return
      }

      const report = body.report || {}
      const trades = Array.isArray(report?.trades) ? report.trades : []
      const reportSignalMarkers = Array.isArray(report?.signal_markers) ? report.signal_markers : []
      const signalReviewMarkers = Array.isArray(report?.signal_review_markers) ? report.signal_review_markers : []
      const extremaConfirmationMarkers = Array.isArray(report?.extrema_confirmation_markers) ? report.extrema_confirmation_markers : []
      const signalMarkers = [
        ...reportSignalMarkers,
        ...signalReviewMarkers,
        ...extremaConfirmationMarkers,
      ]
      const trianglePatterns = []
      const tradeTrendlines = buildTradeTrendlinePatterns(trades)
      const barrierTrendlines = buildBarrierTrendlinePatterns(report?.unique_barrier_lines || report?.barrier_lines)
      const signalConfirmationLines = Array.isArray(report?.signal_confirmation_lines) ? report.signal_confirmation_lines : []
      const trendlinePatterns = [...tradeTrendlines, ...barrierTrendlines, ...signalConfirmationLines]
      const overlayConfig = deriveTradeOverlayConfig(report, body.file)
      const strategyRange = overlayConfig.range
      const chartTimeframe = overlayConfig.timeframe
      const chartProvider = overlayConfig.provider || provider

      setChartStartDate(strategyRange.startDate || '')
      setChartEndDate(strategyRange.endDate || '')
      setChartLimit(null)
      setSelectedTimeframe(chartTimeframe)

      await fetchChartData(chartTimeframe, strategyRange, null, chartProvider)

      const nextOverlay = {
        file: body.file,
        strategyName: report?.strategy_name || report?.strategy || body.file,
        trades,
        signalMarkers,
        trianglePatterns,
        trendlinePatterns,
        provider: chartProvider,
        timeframe: chartTimeframe,
        reportTimeframe: overlayConfig.reportTimeframe,
        signalTimeframe: overlayConfig.signalTimeframe,
        executionTimeframe: overlayConfig.executionTimeframe,
        rangeLabel: strategyRange?.label || 'current range',
      }

      setStrategyReportFile(body.file)
      setTradeOverlay(nextOverlay)
      setTradeTrianglePatterns(trianglePatterns)
      setTradeTrendlinePatterns(trendlinePatterns)
      chartInstanceRef.current?.setTradeMarkers(trades)
      chartInstanceRef.current?.setSignalMarkers(signalMarkers)
      chartInstanceRef.current?.setTrianglePatterns([])
      chartInstanceRef.current?.setTrendlinePatterns(trendlinePatterns)
      toast.success(`Loaded ${trades.length} trades, ${signalMarkers.length} signal/confirm markers, ${tradeTrendlines.length} trade trendlines, ${barrierTrendlines.length} barrier trendlines and ${signalConfirmationLines.length} confirm lines from ${body.file} on ${chartProvider.toUpperCase()} ${chartTimeframe}`)
    } catch (err) {
      console.error('Trade overlay error:', err)
      toast.error('Trade overlay error: ' + err.message)
    } finally {
      setIsLoadingTradeOverlay(false)
    }
  }

  const handleClearTradeOverlay = () => {
    setTradeOverlay(null)
    setTradeTrianglePatterns([])
    setTradeTrendlinePatterns([])
    chartInstanceRef.current?.setTradeMarkers([])
    chartInstanceRef.current?.setSignalMarkers([])
    chartInstanceRef.current?.setTrianglePatterns(getCombinedTrianglePatterns(triangleOverlay, []))
    chartInstanceRef.current?.setTrendlinePatterns([])
  }

  // No cleanup needed for canvas-based chart
  useEffect(() => {
    return () => {
      if (drawingSaveTimerRef.current) {
        window.clearTimeout(drawingSaveTimerRef.current)
      }
      chartInstanceRef.current?.destroy?.()
      chartInstanceRef.current = null
      canvasRef.current = null
    }
  }, [])

  return (
    <div className="fetch-step-container chart-workspace">
      {/* Chart Section - TOP */}
      <div className="chart-section" style={{ width: '100%', marginBottom: '1.5rem' }}>
        <div 
          ref={chartContainerRef}
          style={{
            width: '100%',
            height: '100vh',
            minHeight: '560px',
            border: '1px solid rgba(0, 194, 255, 0.16)',
            borderRadius: '18px',
            background: '#050816',
            position: 'relative'
          }}
        />
      </div>

      {/* Title & Tabs Section */}
      <div style={{ marginBottom: '2rem' }}>
        <div style={{ 
          display: 'flex', 
          justifyContent: 'space-between', 
          alignItems: 'center', 
          marginBottom: '1.5rem',
          flexWrap: 'wrap',
          gap: '1rem'
        }}>
          <h3 className="chart-workspace-title" style={{ margin: 0 }}>{selectedSymbol} Candlestick Chart</h3>
          
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            {['5m', '15m', '1h', '4h', '1d', '1w', '1M'].map(tf => (
              <button
                key={tf}
                onClick={() => handleTimeframeChange(tf)}
                className={`timeframe-btn ${selectedTimeframe === tf ? 'active' : ''}`}
                disabled={loadingChart}
                style={{
                  padding: '0.5rem 1rem',
                  border: selectedTimeframe === tf ? '1px solid rgba(0, 194, 255, 0.8)' : '1px solid rgba(148, 163, 184, 0.16)',
                  background: selectedTimeframe === tf ? 'rgba(0, 194, 255, 0.16)' : 'rgba(17, 24, 39, 0.72)',
                  color: selectedTimeframe === tf ? '#ffffff' : 'var(--color-text-secondary)',
                  borderRadius: '6px',
                  cursor: 'pointer',
                  fontWeight: selectedTimeframe === tf ? '600' : '400',
                  transition: 'all 0.3s ease'
                }}
              >
                {tf}
              </button>
            ))}
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem', marginBottom: '1rem' }}>
          <div className="chart-tool-group" style={toolGroupStyle}>
            <div style={toolGroupTitleStyle}>Chart Range & Panels</div>
          <label>From:</label>
          <input
            type="date"
            value={chartStartDate}
            onChange={(e) => setChartStartDate(e.target.value)}
          />
          <label>To:</label>
          <input
            type="date"
            value={chartEndDate}
            onChange={(e) => setChartEndDate(e.target.value)}
          />
          <button
            className="btn btn-secondary"
            onClick={() => {
              setChartLimit(null)
              fetchChartData(selectedTimeframe, null, null)
            }}
            disabled={loadingChart}
          >
            Apply
          </button>
          <button
            className="btn btn-secondary"
            onClick={loadAllTimeRange}
            disabled={loadingChart}
          >
            All Time
          </button>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <input
              type="checkbox"
              checked={showRSIPanel}
              onChange={(e) => setShowRSIPanel(e.target.checked)}
            />
            Show RSI
          </label>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <input
              type="checkbox"
              checked={showMACDPanel}
              onChange={(e) => setShowMACDPanel(e.target.checked)}
            />
            Show MACD
          </label>
        </div>

        <div className="chart-tool-group" style={toolGroupStyle}>
          <div style={toolGroupTitleStyle}>Backtest Result JSON</div>
          <label>Backtest JSON:</label>
          <input
            type="text"
            value={strategyReportFile}
            onChange={(e) => setStrategyReportFile(e.target.value)}
            style={{ minWidth: '320px', flex: '1 1 320px' }}
            placeholder="ema_pullback_4h...trade_overlay.json"
          />
          <button
            onClick={handleLoadTradeOverlay}
            disabled={loadingChart || isLoadingTradeOverlay}
            className="btn btn-secondary chart-action-success"
          >
            {isLoadingTradeOverlay ? 'Loading Trades...' : 'Show Backtest Trades'}
          </button>
          <button
            className="btn btn-secondary"
            onClick={handleClearTradeOverlay}
            disabled={loadingChart || isLoadingTradeOverlay || !tradeOverlay}
          >
            Clear Trade Overlay
          </button>
          {tradeOverlay && (
            <span style={{ fontSize: '12px', color: '#666' }}>
              {tradeOverlay.strategyName} | {tradeOverlay.trades.length} trades | signals hidden | {String(tradeOverlay.provider || provider).toUpperCase()} chart {tradeOverlay.timeframe || selectedTimeframe} | range {tradeOverlay.rangeLabel || 'current range'}
              {tradeOverlay.signalTimeframe ? ` | signal ${tradeOverlay.signalTimeframe}` : ''}
              {tradeOverlay.executionTimeframe ? ` | execution ${tradeOverlay.executionTimeframe}` : ''}
            </span>
          )}
        </div>

        <div className="chart-tool-group" style={toolGroupStyle}>
          <div style={toolGroupTitleStyle}>Triangle & Structure Tools</div>
          <label>Extreme method:</label>
          <select
            value={extremaMethod}
            onChange={(e) => setExtremaMethod(e.target.value)}
            disabled={loadingChart || isUpdatingExtrema}
          >
            <option value="peak_bottom">Peak/Bottom current</option>
            <option value="fractal">Fractal</option>
            <option value="zigzag">Zigzag</option>
          </select>
          {extremaMethod === 'fractal' && (
            <>
              <label>Fractal N:</label>
              <input
                type="number"
                min="1"
                max="20"
                value={fractalLookback}
                onChange={(e) => setFractalLookback(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                disabled={loadingChart || isUpdatingExtrema}
                style={{ width: '76px' }}
              />
            </>
          )}
          {extremaMethod === 'zigzag' && (
            <>
              <label>Zigzag:</label>
              <select
                value={zigzagThresholdType}
                onChange={(e) => setZigzagThresholdType(e.target.value)}
                disabled={loadingChart || isUpdatingExtrema}
              >
                <option value="atr">ATR</option>
                <option value="percent">Percent</option>
              </select>
              {zigzagThresholdType === 'atr' ? (
                <>
                  <label>ATR x:</label>
                  <input
                    type="number"
                    min="0.01"
                    max="20"
                    step="0.1"
                    value={zigzagAtrMultiplier}
                    onChange={(e) => setZigzagAtrMultiplier(Math.max(0.01, Math.min(20, Number(e.target.value) || 0.01)))}
                    disabled={loadingChart || isUpdatingExtrema}
                    style={{ width: '84px' }}
                  />
                </>
              ) : (
                <>
                  <label>Percent:</label>
                  <input
                    type="number"
                    min="0.01"
                    max="20"
                    step="0.1"
                    value={zigzagPercent}
                    onChange={(e) => setZigzagPercent(Math.max(0.01, Math.min(20, Number(e.target.value) || 0.01)))}
                    disabled={loadingChart || isUpdatingExtrema}
                    style={{ width: '84px' }}
                  />
                </>
              )}
            </>
          )}
          <button
            className="btn btn-secondary"
            onClick={handleUpdateExtrema}
            disabled={loadingChart || isUpdatingExtrema}
          >
            {isUpdatingExtrema ? 'Updating...' : 'Update Extremas'}
          </button>
          <button
            onClick={handleDetectTriangles}
            disabled={loadingChart || isDetectingTriangles}
            className="btn btn-secondary chart-action-warn"
          >
            {isDetectingTriangles ? 'Detecting Triangle...' : '△ Detect Triangle'}
          </button>
          <button
            onClick={handleDetectStreamingTriangles}
            disabled={loadingChart || isDetectingStreamingTriangles}
            className="btn btn-secondary chart-action-cyan"
          >
            {isDetectingStreamingTriangles ? 'Streaming Triangles...' : '△ Detect & Show Filtered Stream Triangles'}
          </button>
          <button
            className="btn btn-secondary"
            onClick={handleClearTriangleOverlay}
            disabled={loadingChart || isDetectingTriangles || isDetectingStreamingTriangles || (!triangleOverlay && !streamingTriangleExtrema)}
          >
            Clear Triangle
          </button>
          <label>Max Triangles:</label>
          <input
            type="number"
            min="1"
            max="50"
            value={triangleMaxPatterns}
            onChange={(e) => setTriangleMaxPatterns(Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
            style={{ width: '84px' }}
          />
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <input
              type="checkbox"
              checked={triangleAllowOverlap}
              onChange={(e) => setTriangleAllowOverlap(e.target.checked)}
            />
            Include overlap
          </label>
          <label>Type:</label>
          <select value={triangleTypeFilter} onChange={(e) => setTriangleTypeFilter(e.target.value)}>
            <option value="all">All</option>
            <option value="symmetrical">Symmetrical</option>
            <option value="ascending">Ascending</option>
            <option value="descending">Descending</option>
          </select>
          <label>Breakout:</label>
          <select value={triangleBreakoutFilter} onChange={(e) => setTriangleBreakoutFilter(e.target.value)}>
            <option value="all">All</option>
            <option value="up">Break Up</option>
            <option value="down">Break Down</option>
            <option value="none">No Break</option>
          </select>
          <button
            onClick={handleDetectFVG}
            disabled={loadingChart || isDetectingFVG}
            className="btn btn-secondary chart-action-gold"
          >
            {isDetectingFVG ? 'Detecting FVG...' : 'Detect FVG'}
          </button>
          {triangleOverlay && (
            <span style={{ fontSize: '12px', color: '#666' }}>
              Triangle overlay: showing {getFilteredTrianglePatterns(triangleOverlay).length} / {triangleOverlay.summary?.triangles || triangleOverlay.patterns.length} | mode {triangleOverlay.settings?.mode || 'static'}{triangleOverlay.settings?.max_patterns ? ` | max ${triangleOverlay.settings.max_patterns}` : ''}{typeof triangleOverlay.settings?.allow_overlap === 'boolean' ? ` | overlap ${triangleOverlay.settings.allow_overlap ? 'on' : 'off'}` : ''}
            </span>
          )}
          {triangleOverlay?.summary?.type_counts && (
            <span style={{ fontSize: '12px', color: '#666' }}>
              Symmetrical {triangleOverlay.summary.type_counts.symmetrical || 0} | Ascending {triangleOverlay.summary.type_counts.ascending || 0} | Descending {triangleOverlay.summary.type_counts.descending || 0}
            </span>
          )}
          {triangleOverlay?.summary?.status_counts && (
            <span style={{ fontSize: '12px', color: '#666' }}>
              Replaced {triangleOverlay.summary.status_counts.replaced_by_newer_triangle || 0} | Expired {triangleOverlay.summary.status_counts.expired_at_apex || 0} | Final {triangleOverlay.summary.status_counts.final_triangle_unexpired || 0}
            </span>
          )}
          {triangleOverlay?.summary?.breakout_counts && (
            <span style={{ fontSize: '12px', color: '#666' }}>
              Break Up {triangleOverlay.summary.breakout_counts.up || 0} | Break Down {triangleOverlay.summary.breakout_counts.down || 0} | No Break {triangleOverlay.summary.breakout_counts.none || 0}
            </span>
          )}
          <span style={{ fontSize: '12px', color: '#666' }}>
            RSI panel: 1H RSI24 plotted at completed 1H candle close time
          </span>
          <span style={{ fontSize: '12px', color: '#666' }}>
            MACD panel: DIF, DEA, histogram using (89, 200, 51) on selected timeframe
          </span>
        </div>

        </div>


        {loadingChart && (
          <div style={{ textAlign: 'center', padding: '1rem', color: '#999' }}>
            Loading chart data...
          </div>
        )}
      </div>

    </div>
  )
}
