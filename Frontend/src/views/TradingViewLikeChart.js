import {
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  createChart,
  createSeriesMarkers,
} from 'lightweight-charts'

const UP_COLOR = '#22ab94'
const DOWN_COLOR = '#f23645'
const GRID_COLOR = 'rgba(42, 46, 57, 0.55)'
const TEXT_COLOR = '#d1d4dc'
const DEFAULT_FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]

function toUnixTime(value) {
  if (!value) return null
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null
    return value > 1_000_000_000_000 ? Math.floor(value / 1000) : Math.floor(value)
  }
  const date = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return Math.floor(date.getTime() / 1000)
}

function toPrice(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function formatPrice(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '-'
  return number.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function formatLevel(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return ''
  return Number.isInteger(number * 1000) ? String(number) : number.toFixed(3)
}

function parseFibLevels(value) {
  const source = Array.isArray(value) ? value : String(value || '').split(',')
  const levels = source
    .map((item) => Number(item))
    .filter((item) => Number.isFinite(item))
    .sort((left, right) => left - right)
  return levels.length > 0 ? levels : DEFAULT_FIB_LEVELS
}

function makeLineData(a, b) {
  if (!a || !b || a.time == null || b.time == null || a.price == null || b.price == null) return []
  return [
    { time: a.time, value: a.price },
    { time: b.time, value: b.price },
  ].sort((left, right) => Number(left.time) - Number(right.time))
}

export class TradingViewLikeChart {
  constructor(canvas, data, options = {}) {
    this.canvas = canvas
    this.container = canvas.parentElement
    this.data = []
    this.timeToIndex = new Map()
    this.indexToTime = []
    this.emaValues = { 51: new Map(), 89: new Map(), 200: new Map() }
    this.rsiValues = new Map()
    this.macdValues = new Map()
    this.drawings = []
    this.selectedDrawingId = null
    this.dragState = null
    this.onDrawingsChange = null
    this.reportLineSeries = []
    this.triangleLineSeries = []
    this.drawingSeries = []
    this.fibSeries = []
    this.priceLines = []
    this.tradeMarkers = []
    this.signalMarkers = []
    this.extremaMarkers = []
    this.peakBottomMarkers = []
    this.shSlMarkers = []
    this.activeTool = null
    this.pendingPoint = null
    this.snapEnabled = true
    this.createDragState = null
    this.draftDrawing = null
    this.contextMenuDrawingId = null
    this.showRSIPanel = true
    this.showMACDPanel = true
    this.layerVisibility = {
      ema: true,
      volume: true,
      rsi: true,
      macd: true,
      peakBottom: true,
      shSl: true,
    }
    this.manualPriceRange = null

    this.canvas.style.display = 'none'
    this.root = document.createElement('div')
    this.root.className = 'tv-like-root'
    this.topbar = document.createElement('div')
    this.topbar.className = 'tv-like-topbar'
    this.shell = document.createElement('div')
    this.shell.className = 'tv-like-shell'
    this.toolbar = document.createElement('div')
    this.toolbar.className = 'tv-like-left-toolbar'
    this.stage = document.createElement('div')
    this.stage.className = 'tv-like-stage'
    this.chartNode = document.createElement('div')
    this.chartNode.className = 'tv-like-chart'
    this.overlay = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    this.overlay.classList.add('tv-like-drawing-overlay')
    this.sidePanel = document.createElement('aside')
    this.sidePanel.className = 'tv-like-side-panel'
    this.contextMenu = document.createElement('div')
    this.contextMenu.className = 'tv-like-context-menu'
    this.contextMenu.hidden = true
    this.infoPanel = document.createElement('div')
    this.infoPanel.className = 'tv-like-info-panel'
    this.status = document.createElement('div')
    this.status.className = 'tv-like-status'
    this.status.textContent = 'Ready'

    this.root.appendChild(this.topbar)
    this.root.appendChild(this.shell)
    this.shell.appendChild(this.toolbar)
    this.shell.appendChild(this.stage)
    this.shell.appendChild(this.sidePanel)
    this.stage.appendChild(this.chartNode)
    this.stage.appendChild(this.overlay)
    this.stage.appendChild(this.contextMenu)
    this.stage.appendChild(this.infoPanel)
    this.root.appendChild(this.status)
    this.container.appendChild(this.root)
    this.buildToolbar()

    this.chart = createChart(this.chartNode, {
      autoSize: true,
      layout: {
        background: { color: '#131722' },
        textColor: TEXT_COLOR,
        panes: {
          separatorColor: 'rgba(120, 123, 134, 0.28)',
          separatorHoverColor: 'rgba(120, 123, 134, 0.55)',
        },
      },
      grid: {
        vertLines: { color: GRID_COLOR },
        horzLines: { color: GRID_COLOR },
      },
      crosshair: {
        mode: 0,
        vertLine: { color: '#758696', labelBackgroundColor: '#2a2e39' },
        horzLine: { color: '#758696', labelBackgroundColor: '#2a2e39' },
      },
      rightPriceScale: {
        borderColor: 'rgba(197, 203, 206, 0.25)',
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
      timeScale: {
        borderColor: 'rgba(197, 203, 206, 0.25)',
        timeVisible: true,
        secondsVisible: false,
      },
      localization: {
        priceFormatter: formatPrice,
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        axisPressedMouseMove: true,
        mouseWheel: true,
        pinch: true,
      },
    })

    this.candleSeries = this.chart.addSeries(CandlestickSeries, {
      upColor: UP_COLOR,
      downColor: DOWN_COLOR,
      wickUpColor: UP_COLOR,
      wickDownColor: DOWN_COLOR,
      borderVisible: false,
      priceLineVisible: true,
    }, 0)
    this.volumeSeries = this.chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
      color: 'rgba(120, 123, 134, 0.38)',
      lastValueVisible: false,
      priceLineVisible: false,
    }, 0)
    this.volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 },
    })

    this.ema51Series = this.chart.addSeries(LineSeries, { color: '#f59e0b', lineWidth: 1, lastValueVisible: false }, 0)
    this.ema89Series = this.chart.addSeries(LineSeries, { color: '#60a5fa', lineWidth: 1, lastValueVisible: false }, 0)
    this.ema200Series = this.chart.addSeries(LineSeries, { color: '#c084fc', lineWidth: 1, lastValueVisible: false }, 0)

    this.rsiSeries = this.chart.addSeries(LineSeries, {
      color: '#a78bfa',
      lineWidth: 2,
      priceScaleId: 'rsi',
      lastValueVisible: false,
    }, 1)
    this.macdHistogramSeries = this.chart.addSeries(HistogramSeries, {
      priceScaleId: 'macd',
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
      lastValueVisible: false,
    }, 2)
    this.macdDifSeries = this.chart.addSeries(LineSeries, { color: '#22ab94', lineWidth: 1, priceScaleId: 'macd' }, 2)
    this.macdDeaSeries = this.chart.addSeries(LineSeries, { color: '#2962ff', lineWidth: 1, priceScaleId: 'macd' }, 2)

    this.markerApi = createSeriesMarkers(this.candleSeries, [])
    this.disposers = []
    const onCrosshairMove = (param) => this.handleCrosshairMove(param)
    const onChartPointerDown = (event) => this.handleChartPointerDown(event)
    const onOverlayClick = (event) => this.handleOverlayClick(event)
    const onOverlayContextMenu = (event) => this.handleOverlayContextMenu(event)
    const onOverlayPointerDown = (event) => this.handleOverlayPointerDown(event)
    const onOverlayPointerMove = (event) => this.handleOverlayPointerMove(event)
    const onOverlayPointerUp = () => this.handleOverlayPointerUp()
    const onCreatePointerMove = (event) => this.handleCreatePointerMove(event)
    const onCreatePointerUp = () => this.handleCreatePointerUp()
    const onKeyDown = (event) => this.handleKeyDown(event)
    const onDocumentClick = (event) => {
      if (!this.contextMenu.hidden && !this.contextMenu.contains(event.target)) this.hideContextMenu()
    }
    const onVisibleRangeChange = () => this.renderDrawingOverlay()

    this.chart.subscribeCrosshairMove(onCrosshairMove)
    this.disposers.push(() => this.chart.unsubscribeCrosshairMove(onCrosshairMove))
    this.chartNode.addEventListener('pointerdown', onChartPointerDown)
    this.disposers.push(() => this.chartNode.removeEventListener('pointerdown', onChartPointerDown))
    this.overlay.addEventListener('click', onOverlayClick)
    this.disposers.push(() => this.overlay.removeEventListener('click', onOverlayClick))
    this.overlay.addEventListener('contextmenu', onOverlayContextMenu)
    this.disposers.push(() => this.overlay.removeEventListener('contextmenu', onOverlayContextMenu))
    this.overlay.addEventListener('pointerdown', onOverlayPointerDown)
    this.disposers.push(() => this.overlay.removeEventListener('pointerdown', onOverlayPointerDown))
    window.addEventListener('pointermove', onOverlayPointerMove)
    this.disposers.push(() => window.removeEventListener('pointermove', onOverlayPointerMove))
    window.addEventListener('pointerup', onOverlayPointerUp)
    this.disposers.push(() => window.removeEventListener('pointerup', onOverlayPointerUp))
    window.addEventListener('pointermove', onCreatePointerMove)
    this.disposers.push(() => window.removeEventListener('pointermove', onCreatePointerMove))
    window.addEventListener('pointerup', onCreatePointerUp)
    this.disposers.push(() => window.removeEventListener('pointerup', onCreatePointerUp))
    window.addEventListener('keydown', onKeyDown)
    this.disposers.push(() => window.removeEventListener('keydown', onKeyDown))
    document.addEventListener('click', onDocumentClick)
    this.disposers.push(() => document.removeEventListener('click', onDocumentClick))
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(onVisibleRangeChange)
    this.disposers.push(() => this.chart.timeScale().unsubscribeVisibleLogicalRangeChange(onVisibleRangeChange))

    if (!options.deferInitialRender) {
      this.setData(data || [])
    }
  }

  buildToolbar() {
    this.topbar.innerHTML = `
      <div class="tv-like-symbol">AutoTrade Chart</div>
      <div class="tv-like-layer-toggles"></div>
    `
    const layerToggles = [
      ['ema', 'EMA'],
      ['volume', 'Volume'],
      ['rsi', 'RSI'],
      ['macd', 'MACD'],
      ['peakBottom', 'Peak/Bottom'],
      ['shSl', 'SH/SL'],
    ]
    const togglesNode = this.topbar.querySelector('.tv-like-layer-toggles')
    layerToggles.forEach(([key, label]) => {
      const row = document.createElement('label')
      row.className = 'tv-like-layer-toggle'
      const input = document.createElement('input')
      input.type = 'checkbox'
      input.checked = this.layerVisibility[key] !== false
      input.addEventListener('change', () => this.setLayerVisibility(key, input.checked))
      const text = document.createElement('span')
      text.textContent = label
      row.appendChild(input)
      row.appendChild(text)
      togglesNode.appendChild(row)
    })
    const buttons = [
      ['cursor', 'CUR', 'Cursor'],
      ['ray', 'RAY', 'Ray trend line'],
      ['fib', 'FIB', 'Fibonacci retracement'],
      ['long-position', 'LONG', 'Long position'],
      ['short-position', 'SHORT', 'Short position'],
      ['snap', 'SNP', 'Snap to candle'],
      ['delete', 'DEL', 'Delete selected'],
      ['clear', 'CLR', 'Clear drawings'],
      ['fit', 'FIT', 'Fit content'],
    ]
    buttons.forEach(([tool, label, title]) => {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = label
      button.title = title
      button.dataset.tool = tool
      button.addEventListener('click', () => {
        if (tool === 'delete') {
          this.deleteSelectedDrawing()
          return
        }
        if (tool === 'clear') {
          this.clearUserDrawings()
          return
        }
        if (tool === 'fit') {
          this.chart.timeScale().fitContent()
          return
        }
        if (tool === 'snap') {
          this.snapEnabled = !this.snapEnabled
          button.classList.toggle('active', this.snapEnabled)
          this.status.textContent = this.snapEnabled ? 'Snap to candle enabled' : 'Snap to candle disabled'
          return
        }
        this.setActiveTool(tool === 'cursor' ? null : tool)
      })
      if (tool === 'snap') button.classList.add('active')
      this.toolbar.appendChild(button)
    })
    this.renderSidePanel()
  }

  setActiveTool(tool) {
    this.activeTool = tool
    this.pendingPoint = null
    this.draftDrawing = null
    this.createDragState = null
    this.toolbar.querySelectorAll('button').forEach((button) => {
      if (button.dataset.tool === 'snap') {
        button.classList.toggle('active', this.snapEnabled)
      } else {
        button.classList.toggle('active', button.dataset.tool === tool)
      }
    })
    this.status.textContent = tool ? `Drawing ${tool}: click first point or drag on chart` : 'Cursor mode'
    this.stage.classList.toggle('drawing', Boolean(tool))
    this.renderDrawingOverlay()
  }

  batchUpdate(callback) {
    callback()
  }

  normalizeCandles(data) {
    const seen = new Set()
    return (Array.isArray(data) ? data : [])
      .map((candle) => {
        const time = toUnixTime(candle.timestamp || candle.time || candle.Open_time)
        const open = toPrice(candle.Open_price ?? candle.open)
        const high = toPrice(candle.High_price ?? candle.high)
        const low = toPrice(candle.Low_price ?? candle.low)
        const close = toPrice(candle.Close_price ?? candle.close)
        if (time == null || open == null || high == null || low == null || close == null || seen.has(time)) return null
        seen.add(time)
        return {
          source: candle,
          time,
          open,
          high,
          low,
          close,
          volume: toPrice(candle.Volume ?? candle.volume) || 0,
        }
      })
      .filter(Boolean)
      .sort((left, right) => left.time - right.time)
  }

  rebuildTimeIndex() {
    this.timeToIndex = new Map()
    this.indexToTime = []
    this.data.forEach((item, index) => {
      this.timeToIndex.set(item.time, index)
      this.indexToTime[index] = item.time
    })
  }

  setData(data) {
    this.data = this.normalizeCandles(data)
    this.rebuildTimeIndex()
    this.candleSeries.setData(this.data.map((item) => ({
      time: item.time,
      open: item.open,
      high: item.high,
      low: item.low,
      close: item.close,
    })))
    this.volumeSeries.setData(this.data.map((item) => ({
      time: item.time,
      value: item.volume,
      color: item.close >= item.open ? 'rgba(34, 171, 148, 0.34)' : 'rgba(242, 54, 69, 0.34)',
    })))
    this.setEmaOverlays()
    this.refreshMarkers()
    this.chart.timeScale().fitContent()
    this.updateInfoPanel()
    this.renderDrawingOverlay()
  }

  computeEMA(length) {
    const alpha = 2 / (length + 1)
    let ema = null
    return this.data.map((item) => {
      ema = ema == null ? item.close : ema + alpha * (item.close - ema)
      return { time: item.time, value: ema }
    })
  }

  setEmaOverlays() {
    const ema51 = this.computeEMA(51)
    const ema89 = this.computeEMA(89)
    const ema200 = this.computeEMA(200)
    this.emaValues = {
      51: new Map(ema51.map((point) => [point.time, point.value])),
      89: new Map(ema89.map((point) => [point.time, point.value])),
      200: new Map(ema200.map((point) => [point.time, point.value])),
    }
    this.ema51Series.setData(ema51)
    this.ema89Series.setData(ema89)
    this.ema200Series.setData(ema200)
    this.applyLayerVisibility()
  }

  setLayerVisibility(key, visible) {
    if (!(key in this.layerVisibility)) return
    this.layerVisibility[key] = Boolean(visible)
    this.applyLayerVisibility()
  }

  applyLayerVisibility() {
    if (!this.candleSeries) return
    const visible = this.layerVisibility
    this.ema51Series?.applyOptions({ visible: visible.ema })
    this.ema89Series?.applyOptions({ visible: visible.ema })
    this.ema200Series?.applyOptions({ visible: visible.ema })
    this.volumeSeries?.applyOptions({ visible: visible.volume })
    this.rsiSeries?.applyOptions({ visible: visible.rsi })
    this.macdHistogramSeries?.applyOptions({ visible: visible.macd })
    this.macdDifSeries?.applyOptions({ visible: visible.macd })
    this.macdDeaSeries?.applyOptions({ visible: visible.macd })
    this.refreshMarkers()
    this.updateInfoPanel(this.hoveredTime)
  }

  nearestTime(value) {
    const target = toUnixTime(value)
    if (target == null || this.data.length === 0) return null
    let best = this.data[0].time
    let bestDiff = Math.abs(best - target)
    for (const item of this.data) {
      const diff = Math.abs(item.time - target)
      if (diff < bestDiff) {
        best = item.time
        bestDiff = diff
      }
    }
    return best
  }

  findDataIndexByTime(timeValue) {
    const time = this.nearestTime(timeValue)
    return time == null ? null : this.timeToIndex.get(time)
  }

  setExtremaData(extrema) {
    const build = (values, position, shape, color, prefix) => (Array.isArray(values) ? values : [])
      .map((idx) => {
        const index = Number(idx)
        const time = this.indexToTime[index]
        if (time == null) return null
        return { time, position, shape, color, text: prefix }
      })
      .filter(Boolean)
    this.peakBottomMarkers = [
      ...build(extrema?.peaks, 'aboveBar', 'circle', '#f59e0b', 'P'),
      ...build(extrema?.bottoms, 'belowBar', 'circle', '#22c55e', 'B'),
    ]
    this.shSlMarkers = [
      ...build(extrema?.sh, 'aboveBar', 'arrowDown', '#a855f7', 'SH'),
      ...build(extrema?.sl, 'belowBar', 'arrowUp', '#06b6d4', 'SL'),
    ]
    this.extremaMarkers = [...this.peakBottomMarkers, ...this.shSlMarkers]
    this.refreshMarkers()
  }

  setTradeMarkers(trades) {
    this.tradeMarkers = []
    for (const trade of Array.isArray(trades) ? trades : []) {
      const entryTime = this.nearestTime(trade.entry_time)
      const exitTime = this.nearestTime(trade.exit_time)
      const side = String(trade.side || trade.order_type || '').toUpperCase().includes('SELL') ? 'SELL' : 'BUY'
      if (entryTime != null) {
        this.tradeMarkers.push({
          time: entryTime,
          position: side === 'BUY' ? 'belowBar' : 'aboveBar',
          shape: side === 'BUY' ? 'arrowUp' : 'arrowDown',
          color: side === 'BUY' ? '#22ab94' : '#f23645',
          text: side,
        })
      }
      if (exitTime != null) {
        const pnl = _toFinite(trade.net_pnl)
        this.tradeMarkers.push({
          time: exitTime,
          position: pnl >= 0 ? 'aboveBar' : 'belowBar',
          shape: 'square',
          color: pnl >= 0 ? '#2962ff' : '#f23645',
          text: pnl == null ? 'EXIT' : `EXIT ${pnl.toFixed(1)}`,
        })
      }
    }
    this.refreshMarkers()
  }

  setSignalMarkers(markers) {
    this.signalMarkers = (Array.isArray(markers) ? markers : [])
      .map((marker) => {
        const time = this.nearestTime(marker.time)
        if (time == null) return null
        const side = String(marker.side || marker.type || '').toUpperCase()
        return {
          time,
          position: side.includes('SELL') ? 'aboveBar' : 'belowBar',
          shape: side.includes('SELL') ? 'arrowDown' : 'arrowUp',
          color: '#fbbf24',
          text: marker.label || marker.type || 'SIG',
        }
      })
      .filter(Boolean)
    this.refreshMarkers()
  }

  refreshMarkers() {
    const markers = [
      ...(this.layerVisibility.peakBottom ? this.peakBottomMarkers : []),
      ...(this.layerVisibility.shSl ? this.shSlMarkers : []),
      ...this.signalMarkers,
      ...this.tradeMarkers,
    ]
      .sort((left, right) => Number(left.time) - Number(right.time))
    this.markerApi.setMarkers(markers)
  }

  clearSeries(seriesList) {
    for (const series of seriesList) {
      try {
        this.chart.removeSeries(series)
      } catch {
        // Ignore already removed series.
      }
    }
    seriesList.length = 0
  }

  setTrendlinePatterns(patterns) {
    this.clearSeries(this.reportLineSeries)
    for (const pattern of Array.isArray(patterns) ? patterns : []) {
      this.addReportLine(pattern?.signal_line, '#7c3aed')
      this.addReportLine(pattern?.target_line, '#22c55e')
    }
  }

  addReportLine(line, fallbackColor) {
    if (!line) return
    const start = {
      time: this.nearestTime(line.start_time || line.anchor_a_time),
      price: toPrice(line.start_price ?? line.anchor_a_price),
    }
    const end = {
      time: this.nearestTime(line.end_time || line.anchor_b_time),
      price: toPrice(line.end_price ?? line.anchor_b_price),
    }
    const data = makeLineData(start, end)
    if (data.length !== 2) return
    const series = this.chart.addSeries(LineSeries, {
      color: line.color || fallbackColor,
      lineWidth: line.width || 2,
      lineStyle: 2,
      lastValueVisible: false,
      priceLineVisible: false,
    }, 0)
    series.setData(data)
    this.reportLineSeries.push(series)
  }

  setTrianglePatterns(patterns) {
    this.clearSeries(this.triangleLineSeries)
    for (const pattern of Array.isArray(patterns) ? patterns : []) {
      this.addTriangleLine(pattern?.upper_line, '#7c3aed')
      this.addTriangleLine(pattern?.lower_line, '#06b6d4')
    }
  }

  addTriangleLine(line, fallbackColor) {
    if (!line) return
    const start = {
      time: this.nearestTime(line.start_time || line.anchor_a_time || line.time1),
      price: toPrice(line.start_price ?? line.anchor_a_price ?? line.price1 ?? line.y1),
    }
    const end = {
      time: this.nearestTime(line.end_time || line.anchor_b_time || line.time2),
      price: toPrice(line.end_price ?? line.anchor_b_price ?? line.price2 ?? line.y2),
    }
    const data = makeLineData(start, end)
    if (data.length !== 2) return
    const series = this.chart.addSeries(LineSeries, {
      color: line.color || fallbackColor,
      lineWidth: line.width || 2,
      lineStyle: 2,
      lastValueVisible: false,
      priceLineVisible: false,
    }, 0)
    series.setData(data)
    this.triangleLineSeries.push(series)
  }

  setRSIData(rsiData) {
    const data = (Array.isArray(rsiData) ? rsiData : [])
      .map((point) => ({
        time: this.nearestTime(point.timestamp),
        value: toPrice(point.value ?? point.rsi_24),
      }))
      .filter((point) => point.time != null && point.value != null)
      .sort((left, right) => Number(left.time) - Number(right.time))
    this.rsiValues = new Map(data.map((point) => [point.time, point.value]))
    this.rsiSeries.setData(data)
    this.updateInfoPanel(this.hoveredTime)
  }

  setMACDData(macdData) {
    const rows = (Array.isArray(macdData) ? macdData : [])
      .map((point) => ({
        time: this.nearestTime(point.timestamp),
        dif: toPrice(point.dif ?? point.macd_dif),
        dea: toPrice(point.dea ?? point.macd_dea),
        macd: toPrice(point.macd),
      }))
      .filter((point) => point.time != null)
      .sort((left, right) => Number(left.time) - Number(right.time))
    this.macdValues = new Map(rows.map((point) => [point.time, point]))
    this.macdDifSeries.setData(rows.filter((p) => p.dif != null).map((p) => ({ time: p.time, value: p.dif })))
    this.macdDeaSeries.setData(rows.filter((p) => p.dea != null).map((p) => ({ time: p.time, value: p.dea })))
    this.macdHistogramSeries.setData(rows.filter((p) => p.macd != null).map((p) => ({
      time: p.time,
      value: p.macd,
      color: p.macd >= 0 ? 'rgba(34, 171, 148, 0.55)' : 'rgba(242, 54, 69, 0.55)',
    })))
    this.updateInfoPanel(this.hoveredTime)
  }

  setIndicatorData(indicators) {
    const rows = (Array.isArray(indicators) ? indicators : [])
      .map((point) => ({
        time: this.nearestTime(point.timestamp),
        ema51: toPrice(point.ema_51),
        ema89: toPrice(point.ema_89),
        ema200: toPrice(point.ema_200),
        rsi: toPrice(point.rsi_24),
        dif: toPrice(point.macd_dif),
        dea: toPrice(point.macd_dea),
        macd: toPrice(point.macd),
      }))
      .filter((point) => point.time != null)
      .sort((left, right) => Number(left.time) - Number(right.time))

    const ema51 = rows.filter((point) => point.ema51 != null).map((point) => ({ time: point.time, value: point.ema51 }))
    const ema89 = rows.filter((point) => point.ema89 != null).map((point) => ({ time: point.time, value: point.ema89 }))
    const ema200 = rows.filter((point) => point.ema200 != null).map((point) => ({ time: point.time, value: point.ema200 }))
    if (ema51.length || ema89.length || ema200.length) {
      this.emaValues = {
        51: new Map(ema51.map((point) => [point.time, point.value])),
        89: new Map(ema89.map((point) => [point.time, point.value])),
        200: new Map(ema200.map((point) => [point.time, point.value])),
      }
      this.ema51Series.setData(ema51)
      this.ema89Series.setData(ema89)
      this.ema200Series.setData(ema200)
    }

    this.setRSIData(rows.filter((point) => point.rsi != null).map((point) => ({ timestamp: point.time, value: point.rsi })))
    this.setMACDData(rows.map((point) => ({
      timestamp: point.time,
      dif: point.dif,
      dea: point.dea,
      macd: point.macd,
    })))
    this.applyLayerVisibility()
  }

  setIndicatorVisibility({ showRSI, showMACD } = {}) {
    if (typeof showRSI === 'boolean') this.showRSIPanel = showRSI
    if (typeof showMACD === 'boolean') this.showMACDPanel = showMACD
    this.layerVisibility.rsi = this.showRSIPanel
    this.layerVisibility.macd = this.showMACDPanel
    this.applyLayerVisibility()
  }

  setPriceRange(min, max) {
    const minValue = Number(min)
    const maxValue = Number(max)
    if (!Number.isFinite(minValue) || !Number.isFinite(maxValue) || minValue >= maxValue) return
    this.manualPriceRange = { minValue, maxValue }
    this.candleSeries.priceScale().setVisibleRange({ from: minValue, to: maxValue })
  }

  clearPriceRange() {
    this.manualPriceRange = null
    this.candleSeries.priceScale().setAutoScale(true)
  }

  setFVGData() {
    // FVG zones stay unsupported in this first TradingView-like pass.
  }

  resize() {
    this.chart.applyOptions({ autoSize: true })
    this.renderDrawingOverlay()
  }

  handleCrosshairMove(param) {
    if (!param?.time) {
      this.status.textContent = this.activeTool ? `Drawing ${this.activeTool}` : 'Ready'
      this.hoveredTime = null
      this.updateInfoPanel()
      return
    }
    this.hoveredTime = this.nearestTime(param.time)
    this.updateInfoPanel(this.hoveredTime)
  }

  updateInfoPanel(time = null) {
    if (!this.infoPanel) return
    const lines = [`Candles: ${this.data.length.toLocaleString('en-US')}`]
    const item = time == null ? null : this.data.find((row) => row.time === time)
    if (item) {
      lines[0] = `Candles: ${this.data.length.toLocaleString('en-US')} | O ${formatPrice(item.open)} H ${formatPrice(item.high)} L ${formatPrice(item.low)} C ${formatPrice(item.close)} V ${formatPrice(item.volume)}`
      if (this.layerVisibility.ema) {
        lines.push(`EMA 51 ${formatPrice(this.emaValues[51]?.get(time))} | EMA 89 ${formatPrice(this.emaValues[89]?.get(time))} | EMA 200 ${formatPrice(this.emaValues[200]?.get(time))}`)
      }
      const oscillatorParts = []
      if (this.layerVisibility.rsi) {
        oscillatorParts.push(`RSI ${formatPrice(this.rsiValues.get(time))}`)
      }
      if (this.layerVisibility.macd) {
        const macd = this.macdValues.get(time)
        oscillatorParts.push(`MACD ${formatPrice(macd?.macd)} | DIF ${formatPrice(macd?.dif)} | DEA ${formatPrice(macd?.dea)}`)
      }
      if (oscillatorParts.length) lines.push(oscillatorParts.join(' | '))
    } else {
      lines.push('Hover a candle to inspect OHLC, EMA, RSI and MACD')
    }
    this.infoPanel.innerHTML = lines.map((line) => `<div>${line}</div>`).join('')
  }

  normalizeDrawing(drawing) {
    const type = drawing?.type
    if (!['trendline', 'ray', 'fib', 'long-position', 'short-position'].includes(type)) return null
    const points = Array.isArray(drawing.points) ? drawing.points.slice(0, 2) : []
    if (points.length !== 2) return null
    const normalized = {
      id: drawing.id || drawing.drawing_id || `drawing-${Date.now()}-${Math.random().toString(16).slice(2)}`,
      type,
      points,
      color: drawing.color || (type === 'fib' ? '#2962ff' : type.includes('position') ? '#22ab94' : '#f59e0b'),
      width: Number(drawing.width) || (type === 'fib' ? 1 : 2),
      dashed: Boolean(drawing.dashed),
      showLabels: drawing.showLabels !== false,
    }
    if (type === 'fib') {
      normalized.levels = parseFibLevels(drawing.levels)
    }
    if (type === 'long-position' || type === 'short-position') {
      const entry = toPrice(drawing.entry) ?? points[0].price
      const fallbackDistance = Math.max(Math.abs(points[1].price - entry), Math.abs(entry) * 0.01, 1)
      normalized.entry = entry
      normalized.tp = toPrice(drawing.tp) ?? (type === 'long-position' ? entry + fallbackDistance : entry - fallbackDistance)
      normalized.sl = toPrice(drawing.sl) ?? (type === 'long-position' ? entry - fallbackDistance / 2 : entry + fallbackDistance / 2)
      normalized.color = drawing.color || (type === 'long-position' ? '#22ab94' : '#f23645')
    }
    return normalized
  }

  selectedDrawing() {
    return this.drawings.find((drawing) => drawing.id === this.selectedDrawingId) || null
  }

  addDrawing(drawing) {
    const normalized = this.normalizeDrawing(drawing)
    if (!normalized) return
    this.drawings.push(normalized)
    this.selectedDrawingId = normalized.id
    this.renderDrawingOverlay()
    this.renderSidePanel()
    this.emitDrawingsChange()
  }

  setDrawings(drawings) {
    this.drawings = (Array.isArray(drawings) ? drawings : [])
      .map((drawing) => this.normalizeDrawing(drawing))
      .filter(Boolean)
    this.selectedDrawingId = null
    this.renderDrawingOverlay()
    this.renderSidePanel()
  }

  clearUserDrawings() {
    this.drawings = []
    this.pendingPoint = null
    this.selectedDrawingId = null
    this.hideContextMenu()
    this.renderDrawingOverlay()
    this.renderSidePanel()
    this.emitDrawingsChange()
    this.status.textContent = 'Drawings cleared'
  }

  deleteSelectedDrawing() {
    if (!this.selectedDrawingId) return
    this.drawings = this.drawings.filter((drawing) => drawing.id !== this.selectedDrawingId)
    this.selectedDrawingId = null
    this.hideContextMenu()
    this.renderDrawingOverlay()
    this.renderSidePanel()
    this.emitDrawingsChange()
  }

  duplicateDrawing(drawingId) {
    const drawing = this.drawings.find((item) => item.id === drawingId)
    if (!drawing) return
    const copy = {
      ...drawing,
      id: undefined,
      points: drawing.points.map((point) => ({ ...point })),
    }
    this.addDrawing(copy)
    this.hideContextMenu()
  }

  renderSidePanel() {
    if (!this.sidePanel) return
    const selected = this.selectedDrawing()
    this.sidePanel.innerHTML = ''

    const objectsSection = document.createElement('section')
    objectsSection.className = 'tv-like-panel-section'
    objectsSection.innerHTML = '<h4>Objects</h4>'
    const list = document.createElement('div')
    list.className = 'tv-like-object-list'
    if (this.drawings.length === 0) {
      const empty = document.createElement('div')
      empty.className = 'tv-like-panel-empty'
      empty.textContent = 'No drawings'
      list.appendChild(empty)
    }
    this.drawings.forEach((drawing, index) => {
      const row = document.createElement('button')
      row.type = 'button'
      row.className = 'tv-like-object-row'
      row.classList.toggle('active', drawing.id === this.selectedDrawingId)
      row.innerHTML = `
        <span class="tv-like-object-color" style="background:${drawing.color}"></span>
        <span>${this.drawingLabel(drawing)} ${index + 1}</span>
      `
      row.addEventListener('click', () => {
        this.selectedDrawingId = drawing.id
        this.renderDrawingOverlay()
        this.renderSidePanel()
      })
      list.appendChild(row)
    })
    objectsSection.appendChild(list)
    this.sidePanel.appendChild(objectsSection)

    const styleSection = document.createElement('section')
    styleSection.className = 'tv-like-panel-section'
    styleSection.innerHTML = '<h4>Style</h4>'
    if (!selected) {
      const empty = document.createElement('div')
      empty.className = 'tv-like-panel-empty'
      empty.textContent = 'Select a drawing'
      styleSection.appendChild(empty)
      this.sidePanel.appendChild(styleSection)
      return
    }

    const colorRow = this.createStyleRow('Color')
    const colorInput = document.createElement('input')
    colorInput.type = 'color'
    colorInput.value = selected.color
    colorInput.addEventListener('input', () => this.updateSelectedDrawing({ color: colorInput.value }, true))
    colorRow.appendChild(colorInput)
    styleSection.appendChild(colorRow)

    const widthRow = this.createStyleRow('Width')
    const widthInput = document.createElement('input')
    widthInput.type = 'range'
    widthInput.min = '1'
    widthInput.max = '5'
    widthInput.value = String(selected.width || 2)
    widthInput.addEventListener('input', () => this.updateSelectedDrawing({ width: Number(widthInput.value) }, true))
    widthRow.appendChild(widthInput)
    styleSection.appendChild(widthRow)

    const dashedRow = this.createStyleRow('Dashed')
    const dashedInput = document.createElement('input')
    dashedInput.type = 'checkbox'
    dashedInput.checked = Boolean(selected.dashed)
    dashedInput.addEventListener('change', () => this.updateSelectedDrawing({ dashed: dashedInput.checked }))
    dashedRow.appendChild(dashedInput)
    styleSection.appendChild(dashedRow)

    if (selected.type === 'fib') {
      const levelsRow = this.createStyleRow('Levels')
      const levelsInput = document.createElement('input')
      levelsInput.type = 'text'
      levelsInput.value = (selected.levels || DEFAULT_FIB_LEVELS).map(formatLevel).join(', ')
      levelsInput.addEventListener('change', () => this.updateSelectedDrawing({ levels: parseFibLevels(levelsInput.value) }))
      levelsRow.appendChild(levelsInput)
      styleSection.appendChild(levelsRow)

      const labelsRow = this.createStyleRow('Labels')
      const labelsInput = document.createElement('input')
      labelsInput.type = 'checkbox'
      labelsInput.checked = selected.showLabels !== false
      labelsInput.addEventListener('change', () => this.updateSelectedDrawing({ showLabels: labelsInput.checked }))
      labelsRow.appendChild(labelsInput)
      styleSection.appendChild(labelsRow)
    }

    if (selected.type === 'long-position' || selected.type === 'short-position') {
      styleSection.appendChild(this.createNumberStyleRow('Entry', selected.entry, (value) => this.updateSelectedDrawing({ entry: value })))
      styleSection.appendChild(this.createNumberStyleRow('SL', selected.sl, (value) => this.updateSelectedDrawing({ sl: value })))
      styleSection.appendChild(this.createNumberStyleRow('TP', selected.tp, (value) => this.updateSelectedDrawing({ tp: value })))
    }

    const actions = document.createElement('div')
    actions.className = 'tv-like-panel-actions'
    const duplicateButton = document.createElement('button')
    duplicateButton.type = 'button'
    duplicateButton.textContent = 'Duplicate'
    duplicateButton.addEventListener('click', () => this.duplicateDrawing(selected.id))
    const deleteButton = document.createElement('button')
    deleteButton.type = 'button'
    deleteButton.textContent = 'Delete'
    deleteButton.addEventListener('click', () => this.deleteSelectedDrawing())
    actions.appendChild(duplicateButton)
    actions.appendChild(deleteButton)
    styleSection.appendChild(actions)
    this.sidePanel.appendChild(styleSection)
  }

  createStyleRow(label) {
    const row = document.createElement('label')
    row.className = 'tv-like-style-row'
    const text = document.createElement('span')
    text.textContent = label
    row.appendChild(text)
    return row
  }

  createNumberStyleRow(label, value, onChange) {
    const row = this.createStyleRow(label)
    const input = document.createElement('input')
    input.type = 'number'
    input.step = '0.01'
    input.value = Number.isFinite(Number(value)) ? String(value) : ''
    input.addEventListener('change', () => {
      const next = Number(input.value)
      if (Number.isFinite(next)) onChange(next)
    })
    row.appendChild(input)
    return row
  }

  drawingLabel(drawing) {
    if (drawing.type === 'fib') return 'Fib'
    if (drawing.type === 'ray') return 'Ray'
    if (drawing.type === 'trendline') return 'Line'
    if (drawing.type === 'long-position') return 'Long'
    if (drawing.type === 'short-position') return 'Short'
    return 'Object'
  }

  updateSelectedDrawing(patch, live = false) {
    const selected = this.selectedDrawing()
    if (!selected) return
    Object.assign(selected, patch)
    this.renderDrawingOverlay()
    if (!live) this.renderSidePanel()
    this.emitDrawingsChange()
  }

  setDrawingsChangeHandler(handler) {
    this.onDrawingsChange = typeof handler === 'function' ? handler : null
  }

  emitDrawingsChange() {
    this.onDrawingsChange?.(this.drawings)
  }

  drawingPointToXY(point) {
    const x = this.chart.timeScale().timeToCoordinate(point.time)
    const y = this.candleSeries.priceToCoordinate(point.price)
    if (x == null || y == null) return null
    return { x, y }
  }

  xyToDrawingPoint(clientX, clientY) {
    const rect = this.stage.getBoundingClientRect()
    const x = clientX - rect.left
    const y = clientY - rect.top
    const time = this.chart.timeScale().coordinateToTime(x)
    const price = this.candleSeries.coordinateToPrice(y)
    if (time == null || price == null) return null
    return this.snapPoint({ time, price }, { x, y })
  }

  snapPoint(point, xy = null) {
    if (!this.snapEnabled || this.data.length === 0) return point
    const snappedTime = this.nearestTime(point.time)
    if (snappedTime == null) return point
    const candle = this.data[this.timeToIndex.get(snappedTime)]
    if (!candle) return { ...point, time: snappedTime }

    let snappedPrice = point.price
    if (xy) {
      const candidates = [candle.open, candle.high, candle.low, candle.close]
        .map((price) => ({ price, y: this.candleSeries.priceToCoordinate(price) }))
        .filter((item) => item.y != null)
      let best = null
      for (const candidate of candidates) {
        const distance = Math.abs(candidate.y - xy.y)
        if (!best || distance < best.distance) best = { ...candidate, distance }
      }
      if (best && best.distance <= 12) snappedPrice = best.price
    }
    return { time: snappedTime, price: snappedPrice }
  }

  handleChartPointerDown(event) {
    if (!this.activeTool || event.button !== 0) return
    const point = this.xyToDrawingPoint(event.clientX, event.clientY)
    if (!point) return
    event.preventDefault()
    this.hideContextMenu()
    const type = this.activeTool
    this.createDragState = {
      type,
      start: point,
      moved: false,
      startClientX: event.clientX,
      startClientY: event.clientY,
    }
    this.draftDrawing = this.buildDrawingFromDrag(type, point, point)
    this.status.textContent = `Drawing ${type}: drag to set second anchor`
    this.renderDrawingOverlay()
  }

  handleCreatePointerMove(event) {
    if (!this.createDragState || !this.draftDrawing) return
    const point = this.xyToDrawingPoint(event.clientX, event.clientY)
    if (!point) return
    const distance = Math.hypot(event.clientX - this.createDragState.startClientX, event.clientY - this.createDragState.startClientY)
    this.createDragState.moved = this.createDragState.moved || distance > 4
    this.draftDrawing = this.buildDrawingFromDrag(this.createDragState.type, this.createDragState.start, point, this.draftDrawing)
    this.renderDrawingOverlay()
  }

  handleCreatePointerUp() {
    if (!this.createDragState || !this.draftDrawing) return
    const draft = this.draftDrawing
    const shouldCreate = this.createDragState.moved
    const type = this.createDragState.type
    const clickedPoint = draft.points[1]
    this.createDragState = null
    this.draftDrawing = null
    if (shouldCreate) {
      this.addDrawing(draft)
      this.status.textContent = `Added ${draft.type}`
    } else {
      this.handleToolPointClick(type, clickedPoint)
    }
  }

  handleToolPointClick(type, point) {
    if (!point) return
    if (!this.pendingPoint) {
      this.pendingPoint = point
      this.status.textContent = `Drawing ${type}: click second point`
      this.renderDrawingOverlay()
      return
    }
    const drawing = this.buildDrawingFromDrag(type, this.pendingPoint, point)
    this.pendingPoint = null
    this.addDrawing(drawing)
    this.status.textContent = `Added ${type}`
  }

  buildDrawingFromDrag(type, start, end, previous = null) {
    const base = {
      ...(previous || {}),
      type,
      points: [start, end],
    }
    if (type === 'fib') {
      return this.normalizeDrawing({
        ...base,
        color: previous?.color || '#2962ff',
        levels: previous?.levels || DEFAULT_FIB_LEVELS,
      })
    }
    if (type === 'long-position' || type === 'short-position') {
      const entry = start.price
      const rawDistance = Math.abs(end.price - entry)
      const distance = Math.max(rawDistance, Math.abs(entry) * 0.005, 1)
      const isLong = type === 'long-position'
      const tp = isLong ? Math.max(end.price, entry + distance) : Math.min(end.price, entry - distance)
      const sl = isLong ? entry - distance / 2 : entry + distance / 2
      return this.normalizeDrawing({
        ...base,
        color: isLong ? '#22ab94' : '#f23645',
        entry,
        tp,
        sl,
      })
    }
    return this.normalizeDrawing({
      ...base,
      color: previous?.color || '#f59e0b',
      type: type === 'ray' ? 'ray' : 'trendline',
    })
  }

  renderDrawingOverlay() {
    const rect = this.stage.getBoundingClientRect()
    this.overlay.setAttribute('width', String(Math.max(0, rect.width)))
    this.overlay.setAttribute('height', String(Math.max(0, rect.height)))
    this.overlay.innerHTML = ''
    for (const drawing of this.drawings) {
      if (drawing.type === 'trendline' || drawing.type === 'ray') {
        this.renderTrendlineDrawing(drawing)
      } else if (drawing.type === 'fib') {
        this.renderFibDrawing(drawing)
      } else if (drawing.type === 'long-position' || drawing.type === 'short-position') {
        this.renderPositionDrawing(drawing)
      }
    }
    if (this.draftDrawing) {
      if (this.draftDrawing.type === 'trendline' || this.draftDrawing.type === 'ray') this.renderTrendlineDrawing(this.draftDrawing, true)
      if (this.draftDrawing.type === 'fib') this.renderFibDrawing(this.draftDrawing, true)
      if (this.draftDrawing.type === 'long-position' || this.draftDrawing.type === 'short-position') this.renderPositionDrawing(this.draftDrawing, true)
    }
    if (this.pendingPoint) {
      const pendingXY = this.drawingPointToXY(this.pendingPoint)
      if (pendingXY) this.appendPendingAnchor(pendingXY)
    }
  }

  renderTrendlineDrawing(drawing, draft = false) {
    const a = this.drawingPointToXY(drawing.points[0])
    const b = this.drawingPointToXY(drawing.points[1])
    if (!a || !b) return
    const selected = drawing.id === this.selectedDrawingId
    const end = drawing.type === 'ray' ? this.extendRayToRight(a, b) : b
    this.appendSvgLine(a, end, drawing.color, selected ? Math.max(3, drawing.width || 2) : drawing.width || 2, drawing.id, drawing.dashed || draft ? '6 4' : '', draft)
    if (selected && !draft) {
      this.appendAnchor(a, drawing.id, 0)
      this.appendAnchor(b, drawing.id, 1)
    }
  }

  extendRayToRight(a, b) {
    const rect = this.stage.getBoundingClientRect()
    const right = Math.max(a.x, rect.width)
    const dx = b.x - a.x
    if (Math.abs(dx) < 0.1) return { x: b.x, y: rect.height }
    const slope = (b.y - a.y) / dx
    return { x: right, y: a.y + slope * (right - a.x) }
  }

  renderFibDrawing(drawing, draft = false) {
    const a = this.drawingPointToXY(drawing.points[0])
    const b = this.drawingPointToXY(drawing.points[1])
    if (!a || !b) return
    const selected = drawing.id === this.selectedDrawingId
    const high = Math.max(a.y, b.y)
    const low = Math.min(a.y, b.y)
    const left = Math.min(a.x, b.x)
    const right = Math.max(a.x, b.x)
    const levels = drawing.levels || DEFAULT_FIB_LEVELS
    for (const level of levels) {
      const y = low + (high - low) * level
      const line = this.appendSvgElement('line', {
        x1: left,
        y1: y,
        x2: right,
        y2: y,
        stroke: level === 0.5 ? '#f59e0b' : drawing.color,
        'stroke-width': level === 0.5 ? Math.max(1.6, drawing.width || 1) : drawing.width || 1,
        'stroke-dasharray': drawing.dashed || draft ? '6 4' : '3 3',
        'data-drawing-id': drawing.id,
      })
      line.classList.add('tv-like-drawing-object')
      if (drawing.showLabels !== false) {
        const text = this.appendSvgElement('text', {
          x: right + 6,
          y: y + 4,
          fill: '#d1d4dc',
          'font-size': 11,
          'data-drawing-id': drawing.id,
        })
        text.textContent = `${(level * 100).toFixed(1)}%`
        text.classList.add('tv-like-drawing-label')
      }
    }
    this.appendSvgLine(a, b, '#9ca3af', selected ? 2 : 1, drawing.id, draft ? '6 4' : '3 4', draft)
    if (selected && !draft) {
      this.appendAnchor(a, drawing.id, 0)
      this.appendAnchor(b, drawing.id, 1)
    }
  }

  renderPositionDrawing(drawing, draft = false) {
    const a = this.drawingPointToXY({ ...drawing.points[0], price: drawing.entry })
    const b = this.drawingPointToXY({ ...drawing.points[1], price: drawing.entry })
    const entryY = this.candleSeries.priceToCoordinate(drawing.entry)
    const slY = this.candleSeries.priceToCoordinate(drawing.sl)
    const tpY = this.candleSeries.priceToCoordinate(drawing.tp)
    if (!a || !b || entryY == null || slY == null || tpY == null) return
    const selected = drawing.id === this.selectedDrawingId
    const left = Math.min(a.x, b.x)
    const right = Math.max(a.x, b.x)
    const width = Math.max(36, right - left)
    const profitTop = Math.min(entryY, tpY)
    const lossTop = Math.min(entryY, slY)
    const profitHeight = Math.max(1, Math.abs(entryY - tpY))
    const lossHeight = Math.max(1, Math.abs(entryY - slY))
    const isLong = drawing.type === 'long-position'

    this.appendSvgRect(left, profitTop, width, profitHeight, 'rgba(34, 171, 148, 0.18)', drawing.id, draft)
    this.appendSvgRect(left, lossTop, width, lossHeight, 'rgba(242, 54, 69, 0.18)', drawing.id, draft)
    this.appendSvgLine({ x: left, y: tpY }, { x: left + width, y: tpY }, '#22ab94', 1.5, drawing.id, '', draft)
    this.appendSvgLine({ x: left, y: entryY }, { x: left + width, y: entryY }, '#d1d4dc', selected ? 2 : 1.5, drawing.id, '', draft)
    this.appendSvgLine({ x: left, y: slY }, { x: left + width, y: slY }, '#f23645', 1.5, drawing.id, '', draft)
    this.appendPositionLabel(left + 6, tpY - 6, `TP ${formatPrice(drawing.tp)}`, '#22ab94', drawing.id)
    this.appendPositionLabel(left + 6, entryY - 6, `${isLong ? 'LONG' : 'SHORT'} ${formatPrice(drawing.entry)}`, '#d1d4dc', drawing.id)
    this.appendPositionLabel(left + 6, slY - 6, `SL ${formatPrice(drawing.sl)}`, '#f23645', drawing.id)
    if (selected && !draft) {
      this.appendAnchor(a, drawing.id, 0)
      this.appendAnchor(b, drawing.id, 1)
    }
  }

  appendSvgLine(a, b, color, width, drawingId, dash = '', draft = false) {
    const line = this.appendSvgElement('line', {
      x1: a.x,
      y1: a.y,
      x2: b.x,
      y2: b.y,
      stroke: color,
      'stroke-width': width,
      'stroke-dasharray': dash,
      'data-drawing-id': drawingId,
    })
    line.classList.add('tv-like-drawing-object')
    if (draft) line.classList.add('draft')
  }

  appendSvgRect(x, y, width, height, fill, drawingId, draft = false) {
    const rect = this.appendSvgElement('rect', {
      x,
      y,
      width,
      height,
      fill,
      stroke: 'rgba(209, 212, 220, 0.18)',
      'data-drawing-id': drawingId,
    })
    rect.classList.add('tv-like-drawing-object')
    if (draft) rect.classList.add('draft')
  }

  appendPositionLabel(x, y, textValue, color, drawingId) {
    const text = this.appendSvgElement('text', {
      x,
      y,
      fill: color,
      'font-size': 11,
      'font-weight': 700,
      'data-drawing-id': drawingId,
    })
    text.textContent = textValue
    text.classList.add('tv-like-drawing-label')
  }

  appendAnchor(point, drawingId, pointIndex) {
    const circle = this.appendSvgElement('circle', {
      cx: point.x,
      cy: point.y,
      r: 5,
      fill: '#131722',
      stroke: '#ffffff',
      'stroke-width': 2,
      'data-drawing-id': drawingId,
      'data-point-index': pointIndex,
    })
    circle.classList.add('tv-like-drawing-anchor')
  }

  appendPendingAnchor(point) {
    const circle = this.appendSvgElement('circle', {
      cx: point.x,
      cy: point.y,
      r: 6,
      fill: '#2962ff',
      stroke: '#ffffff',
      'stroke-width': 2,
    })
    circle.classList.add('tv-like-pending-anchor')
  }

  appendSvgElement(tag, attrs) {
    const element = document.createElementNS('http://www.w3.org/2000/svg', tag)
    Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, String(value)))
    this.overlay.appendChild(element)
    return element
  }

  showContextMenu(clientX, clientY, drawingId) {
    this.contextMenuDrawingId = drawingId
    this.selectedDrawingId = drawingId
    const rect = this.stage.getBoundingClientRect()
    this.contextMenu.innerHTML = ''
    const actions = [
      ['Duplicate', () => this.duplicateDrawing(drawingId)],
      ['Delete', () => this.deleteSelectedDrawing()],
      ['Bring front', () => this.bringDrawingToFront(drawingId)],
    ]
    actions.forEach(([label, action]) => {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = label
      button.addEventListener('click', (event) => {
        event.stopPropagation()
        action()
      })
      this.contextMenu.appendChild(button)
    })
    const x = Math.min(Math.max(8, clientX - rect.left), Math.max(8, rect.width - 132))
    const y = Math.min(Math.max(8, clientY - rect.top), Math.max(8, rect.height - 112))
    this.contextMenu.style.left = `${x}px`
    this.contextMenu.style.top = `${y}px`
    this.contextMenu.hidden = false
    this.renderDrawingOverlay()
    this.renderSidePanel()
  }

  hideContextMenu() {
    if (!this.contextMenu) return
    this.contextMenu.hidden = true
    this.contextMenuDrawingId = null
  }

  bringDrawingToFront(drawingId) {
    const index = this.drawings.findIndex((drawing) => drawing.id === drawingId)
    if (index < 0) return
    const [drawing] = this.drawings.splice(index, 1)
    this.drawings.push(drawing)
    this.hideContextMenu()
    this.renderDrawingOverlay()
    this.renderSidePanel()
    this.emitDrawingsChange()
  }

  handleOverlayClick(event) {
    const drawingId = event.target?.dataset?.drawingId
    if (drawingId) {
      event.stopPropagation()
      this.selectedDrawingId = drawingId
      this.renderDrawingOverlay()
      this.renderSidePanel()
    }
  }

  handleOverlayContextMenu(event) {
    const drawingId = event.target?.dataset?.drawingId
    if (!drawingId) return
    event.preventDefault()
    event.stopPropagation()
    this.showContextMenu(event.clientX, event.clientY, drawingId)
  }

  handleOverlayPointerDown(event) {
    const drawingId = event.target?.dataset?.drawingId
    const pointIndex = event.target?.dataset?.pointIndex
    if (!drawingId) return
    event.preventDefault()
    event.stopPropagation()
    this.hideContextMenu()
    this.selectedDrawingId = drawingId
    this.dragState = {
      drawingId,
      pointIndex: pointIndex == null ? null : Number(pointIndex),
      startPoint: this.xyToDrawingPoint(event.clientX, event.clientY),
      originalPoints: this.drawings.find((drawing) => drawing.id === drawingId)?.points.map((point) => ({ ...point })) || [],
    }
    this.renderDrawingOverlay()
    this.renderSidePanel()
  }

  handleOverlayPointerMove(event) {
    if (!this.dragState) return
    const point = this.xyToDrawingPoint(event.clientX, event.clientY)
    if (!point) return
    const drawing = this.drawings.find((item) => item.id === this.dragState.drawingId)
    if (!drawing) return
    if (Number.isInteger(this.dragState.pointIndex)) {
      drawing.points[this.dragState.pointIndex] = drawing.type.includes('position')
        ? { ...drawing.points[this.dragState.pointIndex], time: point.time }
        : point
    } else if (this.dragState.startPoint && this.dragState.originalPoints.length === 2) {
      const startIndex = this.findDataIndexByTime(this.dragState.startPoint.time)
      const currentIndex = this.findDataIndexByTime(point.time)
      const indexDelta = startIndex == null || currentIndex == null ? 0 : currentIndex - startIndex
      const priceDelta = point.price - this.dragState.startPoint.price
      drawing.points = this.dragState.originalPoints.map((original) => {
        const originalIndex = this.findDataIndexByTime(original.time)
        const nextIndex = originalIndex == null ? null : Math.max(0, Math.min(this.indexToTime.length - 1, originalIndex + indexDelta))
        return {
          time: nextIndex == null ? original.time : this.indexToTime[nextIndex],
          price: original.price + priceDelta,
        }
      })
      if (drawing.type === 'long-position' || drawing.type === 'short-position') {
        drawing.entry += priceDelta
        drawing.sl += priceDelta
        drawing.tp += priceDelta
        this.dragState.startPoint = point
        this.dragState.originalPoints = drawing.points.map((original) => ({ ...original }))
      }
    }
    this.renderDrawingOverlay()
  }

  handleOverlayPointerUp() {
    if (!this.dragState) return
    this.dragState = null
    this.renderSidePanel()
    this.emitDrawingsChange()
  }

  handleKeyDown(event) {
    if (event.key === 'Delete' || event.key === 'Backspace') {
      this.deleteSelectedDrawing()
    }
    if (event.key === 'Escape') {
      this.setActiveTool(null)
      this.pendingPoint = null
      this.createDragState = null
      this.draftDrawing = null
      this.hideContextMenu()
      this.renderDrawingOverlay()
    }
  }

  destroy() {
    for (const dispose of this.disposers || []) {
      try {
        dispose()
      } catch {
        // Best-effort cleanup for chart teardown.
      }
    }
    this.disposers = []
    try {
      this.chart?.remove()
    } catch {
      // Ignore chart teardown errors from already removed instances.
    }
    this.root?.remove()
  }
}

function _toFinite(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}
