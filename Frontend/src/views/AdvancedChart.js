/**
 * Advanced Candlestick Chart Component with TradingView-like Features
 * Features:
 * - Zoom in/out (mouse wheel)
 * - Pan/scroll (drag)
 * - Hover tooltip with OHLC
 * - Grid and crosshair
 * - Responsive sizing
 */
export class AdvancedChart {
  constructor(canvas, data, options = {}) {
    this.canvas = canvas
    this.data = data || []
    this.ctx = canvas.getContext('2d')
    
    // Chart state
    this.zoom = 1
    this.panX = 0
    this.panY = 0
    this.hoveredCandleIdx = -1
    this.tooltipPos = null
    this.isDragging = false
    this.dragStart = 0
    this.manualPriceRange = null
    this.extrema = { peaks: [], bottoms: [], sh: [], sl: [] }
    this.fvgData = { bullish: [], bearish: [] }
    this.tradeMarkers = []
    this.signalMarkers = []
    this.trianglePatterns = []
    this.trendlinePatterns = []
    this.rsiData = []
    this.macdData = []
    this.emaData = { ema51: [], ema89: [], ema200: [] }
    this.showRSIPanel = true
    this.showMACDPanel = true
    this.timestampToIndex = new Map()
    
    // Performance optimization: batch renders with requestAnimationFrame
    this.renderPending = false
    this.renderBatchDepth = 0
    this.renderAfterBatch = false
    this.cachedPriceRange = null
    this.lastRenderTime = 0
    this.cacheVersion = 0
    
    // Dimensions
    this.padding = { top: 40, right: 60, bottom: 40, left: 60 }
    this.updateDimensions()
    
    // Event listeners
    this.setupEventListeners()
    if (!options.deferInitialRender) {
      this.render()
    }
  }

  updateDimensions() {
    this.width = this.canvas.width
    this.height = this.canvas.height
    this.chartWidth = this.width - this.padding.left - this.padding.right
    this.chartHeight = this.height - this.padding.top - this.padding.bottom
    this.panelGap = 14
    const visibleIndicatorPanels = (this.showRSIPanel ? 1 : 0) + (this.showMACDPanel ? 1 : 0)
    const totalGap = this.panelGap * visibleIndicatorPanels
    const availableHeight = Math.max(180, this.chartHeight - totalGap)
    const totalRatio = 7 + (this.showRSIPanel ? 1.5 : 0) + (this.showMACDPanel ? 1.5 : 0)
    this.mainChartHeight = Math.max(180, availableHeight * 7 / totalRatio)
    this.mainChartBottom = this.padding.top + this.mainChartHeight
    this.rsiPanelHeight = this.showRSIPanel ? Math.max(64, availableHeight * 1.5 / totalRatio) : 0
    this.macdPanelHeight = this.showMACDPanel ? Math.max(64, availableHeight * 1.5 / totalRatio) : 0
    this.rsiPanelTop = this.showRSIPanel ? this.mainChartBottom + this.panelGap : this.mainChartBottom
    this.rsiPanelBottom = this.rsiPanelTop + this.rsiPanelHeight
    this.macdPanelTop = this.showMACDPanel
      ? (this.showRSIPanel ? this.rsiPanelBottom + this.panelGap : this.mainChartBottom + this.panelGap)
      : (this.showRSIPanel ? this.rsiPanelBottom : this.mainChartBottom)
    this.macdPanelBottom = this.macdPanelTop + this.macdPanelHeight
    this.chartContentBottom = this.showMACDPanel
      ? this.macdPanelBottom
      : (this.showRSIPanel ? this.rsiPanelBottom : this.mainChartBottom)
  }

  getVisibleRange() {
    const visibleCandles = Math.max(5, Math.floor(this.data.length / this.zoom))
    const startIdx = Math.floor(this.panX * Math.max(1, this.data.length - visibleCandles))
    return { visibleCandles, startIdx }
  }

  getPriceRange() {
    if (this.data.length === 0) return { min: 0, max: 100, range: 100 }

    // Return cached value if zoom/pan/range hasn't changed
    if (this.cachedPriceRange !== null && this.priceRangeCacheVersion === this.cacheVersion) {
      return this.cachedPriceRange
    }

    if (this.manualPriceRange) {
      const minPrice = this.manualPriceRange.min
      const maxPrice = this.manualPriceRange.max
      const range = maxPrice - minPrice || 1
      return { min: minPrice, max: maxPrice, range }
    }

    const visibleCandles = Math.max(5, Math.floor(this.data.length / this.zoom))
    const startIdx = Math.floor(this.panX * Math.max(1, this.data.length - visibleCandles))
    const endIdx = Math.min(startIdx + visibleCandles, this.data.length)
    
    // Optimize: single loop instead of flatMap + spread operator
    let minPrice = Infinity
    let maxPrice = -Infinity
    for (let i = startIdx; i < endIdx; i++) {
      const candle = this.data[i]
      minPrice = Math.min(minPrice, candle.Low_price)
      maxPrice = Math.max(maxPrice, candle.High_price)
    }
    
    const range = maxPrice - minPrice || 1
    const padding = range * 0.1
    
    const result = {
      min: minPrice - padding,
      max: maxPrice + padding,
      range: (maxPrice + padding) - (minPrice - padding)
    }
    
    // Cache the result
    this.cachedPriceRange = result
    this.priceRangeCacheVersion = this.cacheVersion
    return result
  }

  priceToY(price) {
    const range = this.getPriceRange()
    return this.padding.top + this.mainChartHeight - ((price - range.min) / range.range) * this.mainChartHeight
  }

  indexToX(idx) {
    const visibleCandles = Math.max(5, Math.floor(this.data.length / this.zoom))
    const startIdx = Math.floor(this.panX * Math.max(1, this.data.length - visibleCandles))
    const relativeIdx = idx - startIdx
    
    if (relativeIdx < 0 || relativeIdx >= visibleCandles) return null
    
    const candleSlot = this.chartWidth / visibleCandles
    const candleWidth = candleSlot * 0.8
    return this.padding.left + relativeIdx * candleSlot + candleWidth / 2
  }


  setupEventListeners() {
    this.canvas.addEventListener('mousemove', (e) => this.onMouseMove(e), { passive: true })
    this.canvas.addEventListener('mouseleave', () => this.onMouseLeave())
    this.canvas.addEventListener('wheel', (e) => this.onMouseWheel(e), { passive: false })
    this.canvas.addEventListener('mousedown', (e) => this.onMouseDown(e))
  }

  scheduleRender() {
    if (this.renderBatchDepth > 0) {
      this.renderAfterBatch = true
      return
    }

    // Use requestAnimationFrame to batch multiple render calls into one
    if (!this.renderPending) {
      this.renderPending = true
      requestAnimationFrame(() => {
        this.render()
        this.renderPending = false
      })
    }
  }

  batchUpdate(callback) {
    this.renderBatchDepth += 1
    try {
      callback()
    } finally {
      this.renderBatchDepth -= 1
      if (this.renderBatchDepth === 0 && this.renderAfterBatch) {
        this.renderAfterBatch = false
        this.scheduleRender()
      }
    }
  }

  onMouseMove(e) {
    if (this.isDragging) return

    const rect = this.canvas.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top

    const chartBottom = this.chartContentBottom ?? (this.height - this.padding.bottom)
    if (x < this.padding.left || x > this.width - this.padding.right ||
        y < this.padding.top || y > chartBottom) {
      if (this.hoveredCandleIdx !== -1) {
        this.hoveredCandleIdx = -1
        this.scheduleRender()
      }
      return
    }

    // Find hovered candle - update state without immediate render
    const visibleCandles = Math.max(5, Math.floor(this.data.length / this.zoom))
    const startIdx = Math.floor(this.panX * Math.max(1, this.data.length - visibleCandles))
    const candleWidth = this.chartWidth / visibleCandles
    const relativeX = x - this.padding.left
    const candleIdx = Math.floor(relativeX / candleWidth)
    
    const newHoveredIdx = (candleIdx >= 0 && candleIdx < visibleCandles && startIdx + candleIdx < this.data.length)
      ? startIdx + candleIdx
      : -1

    // Only schedule render if hover state changed
    if (newHoveredIdx !== this.hoveredCandleIdx) {
      this.hoveredCandleIdx = newHoveredIdx
      this.tooltipPos = { x, y }
      this.scheduleRender()
    } else if (this.tooltipPos) {
      // Still update tooltip position without re-rendering full chart
      this.tooltipPos = { x, y }
    }
  }

  onMouseLeave() {
    if (this.hoveredCandleIdx !== -1) {
      this.hoveredCandleIdx = -1
      this.scheduleRender()
    }
  }

  onMouseWheel(e) {
    e.preventDefault()
    const zoomSpeed = 1.2
    const direction = e.deltaY < 0 ? 1 / zoomSpeed : zoomSpeed
    const newZoom = this.zoom * direction
    const oldZoom = this.zoom
    this.zoom = Math.max(1, Math.min(newZoom, Math.max(10, this.data.length)))
    
    // Invalidate cache if zoom changed
    if (oldZoom !== this.zoom) {
      this.cacheVersion++
      this.scheduleRender()
    }
  }

  onMouseDown(e) {
    this.isDragging = true
    this.dragStart = e.clientX

    const onMouseMove = (moveEvent) => {
      const delta = moveEvent.clientX - this.dragStart
      const visibleCandles = Math.floor(this.data.length / this.zoom)
      const pixelsPerCandle = this.chartWidth / visibleCandles
      
      const oldPanX = this.panX
      this.panX = Math.max(0, Math.min(this.panX - (delta / pixelsPerCandle) / this.data.length, 1))
      this.dragStart = moveEvent.clientX
      
      // Invalidate cache if pan changed
      if (oldPanX !== this.panX) {
        this.cacheVersion++
        this.scheduleRender()
      }
    }

    const onMouseUp = () => {
      this.isDragging = false
      document.removeEventListener('mousemove', onMouseMove)
      document.removeEventListener('mouseup', onMouseUp)
    }

    document.addEventListener('mousemove', onMouseMove)
    document.addEventListener('mouseup', onMouseUp)
  }

  render() {
    // Clear canvas
    this.ctx.fillStyle = '#fff'
    this.ctx.fillRect(0, 0, this.width, this.height)

    // Draw grid and axes
    this.drawGrid()
    
    // Draw FVG zones (behind candles)
    this.drawFVG()

    // Draw candlesticks (on top of FVG)
    this.drawCandlesticks()

    // Draw EMA overlays on the main chart
    this.drawEMAOverlays()

    // Draw triangle compression overlays
    this.drawTriangles()

    // Draw strategy-provided SH/SL trendlines
    this.drawTrendlines()

    // Draw peaks/bottoms & structural levels
    this.drawExtrema()

    // Draw strategy signal/arm markers
    this.drawSignalMarkers()

    // Draw backtest entries/exits
    this.drawTradeMarkers()

    if (this.showRSIPanel) {
      this.drawRSIPanel()
    }

    if (this.showMACDPanel) {
      this.drawMACDPanel()
    }

    // Draw axis labels
    this.drawAxisLabels()

    // Draw crosshair and tooltip
    if (this.hoveredCandleIdx >= 0) {
      this.drawCrosshair()
      this.drawTooltip()
    }
  }

  drawGrid() {
    const range = this.getPriceRange()
    this.ctx.strokeStyle = '#f0f0f0'
    this.ctx.lineWidth = 1
    this.ctx.fillStyle = '#999'
    this.ctx.font = '12px Arial'
    this.ctx.textAlign = 'right'

    // Horizontal grid lines
    for (let i = 0; i <= 5; i++) {
      const price = range.min + (range.range * i / 5)
      const y = this.priceToY(price)
      
      // Price labels on the right side
      this.ctx.textAlign = 'left'
      this.ctx.fillText(this.formatCurrency(price), this.width - this.padding.right + 10, y + 4)
      
      this.ctx.beginPath()
      this.ctx.moveTo(this.padding.left, y)
      this.ctx.lineTo(this.width - this.padding.right, y)
      this.ctx.stroke()
    }

    // Draw axes (price panel)
    this.ctx.strokeStyle = '#000'
    this.ctx.lineWidth = 2
    this.ctx.beginPath()
    this.ctx.moveTo(this.padding.left, this.padding.top)
    this.ctx.lineTo(this.padding.left, this.mainChartBottom)
    this.ctx.lineTo(this.width - this.padding.right, this.mainChartBottom)
    this.ctx.stroke()

  }

  drawRSIPanel() {
    if (!Array.isArray(this.rsiData) || this.rsiData.length === 0) return

    const top = this.rsiPanelTop
    const bottom = this.rsiPanelBottom
    const left = this.padding.left
    const right = this.width - this.padding.right
    const height = bottom - top
    const rsiToY = (value) => top + ((100 - value) / 100) * height

    this.ctx.save()
    this.ctx.fillStyle = '#fafafa'
    this.ctx.fillRect(left, top, right - left, height)

    this.ctx.strokeStyle = '#d9d9d9'
    this.ctx.lineWidth = 1
    this.ctx.strokeRect(left, top, right - left, height)

    ;[35, 50, 65].forEach((level) => {
      const y = rsiToY(level)
      this.ctx.strokeStyle = level === 50 ? '#d0d7de' : '#ffd8a8'
      this.ctx.setLineDash(level === 50 ? [4, 4] : [6, 4])
      this.ctx.beginPath()
      this.ctx.moveTo(left, y)
      this.ctx.lineTo(right, y)
      this.ctx.stroke()

      this.ctx.setLineDash([])
      this.ctx.fillStyle = '#777'
      this.ctx.font = '11px Arial'
      this.ctx.textAlign = 'left'
      this.ctx.fillText(`RSI ${level}`, right + 8, y + 4)
    })

    this.ctx.strokeStyle = '#7c3aed'
    this.ctx.lineWidth = 2
    this.ctx.beginPath()

    let drewSegment = false
    for (let i = 0; i < this.rsiData.length; i++) {
      const point = this.rsiData[i]
      const idx = Number.isInteger(point.chart_idx) ? point.chart_idx : this.findDataIndexByTime(point.timestamp)
      const value = Number(point.value)
      if (idx === null || idx === undefined || !Number.isFinite(value)) continue

      const x = this.indexToX(idx)
      if (x === null) continue

      const y = rsiToY(Math.max(0, Math.min(100, value)))
      if (!drewSegment) {
        this.ctx.moveTo(x, y)
        drewSegment = true
      } else {
        this.ctx.lineTo(x, y)
      }
    }

    if (drewSegment) {
      this.ctx.stroke()
    }

    const hoveredRSI = this.getRSIValueForIndex(this.hoveredCandleIdx)
    if (hoveredRSI) {
      const hoveredY = rsiToY(Math.max(0, Math.min(100, hoveredRSI.value)))
      this.ctx.fillStyle = '#7c3aed'
      this.ctx.beginPath()
      this.ctx.arc(hoveredRSI.x, hoveredY, 4, 0, Math.PI * 2)
      this.ctx.fill()

      this.ctx.fillStyle = 'rgba(124, 58, 237, 0.12)'
      this.ctx.fillRect(right - 92, top + 8, 84, 24)
      this.ctx.strokeStyle = '#7c3aed'
      this.ctx.strokeRect(right - 92, top + 8, 84, 24)
      this.ctx.fillStyle = '#5f3dc4'
      this.ctx.font = 'bold 12px Arial'
      this.ctx.textAlign = 'left'
      this.ctx.fillText(`RSI ${hoveredRSI.value.toFixed(2)}`, right - 86, top + 24)
    }

    this.ctx.fillStyle = '#5f3dc4'
    this.ctx.font = '12px Arial'
    this.ctx.textAlign = 'left'
    this.ctx.fillText('RSI24 1H', left + 8, top + 16)
    this.ctx.restore()
  }

  drawMACDPanel() {
    if (!Array.isArray(this.macdData) || this.macdData.length === 0) return

    const top = this.macdPanelTop
    const bottom = this.macdPanelBottom
    const left = this.padding.left
    const right = this.width - this.padding.right
    const height = bottom - top
    const midY = top + height / 2

    let minValue = Infinity
    let maxValue = -Infinity
    for (let i = 0; i < this.macdData.length; i++) {
      const point = this.macdData[i]
      const idx = Number.isInteger(point.chart_idx) ? point.chart_idx : this.findDataIndexByTime(point.timestamp)
      const dif = Number(point.dif)
      const dea = Number(point.dea)
      const macd = Number(point.macd)
      if (idx == null) continue
      if (Number.isFinite(dif)) {
        minValue = Math.min(minValue, dif)
        maxValue = Math.max(maxValue, dif)
      }
      if (Number.isFinite(dea)) {
        minValue = Math.min(minValue, dea)
        maxValue = Math.max(maxValue, dea)
      }
      if (Number.isFinite(macd)) {
        minValue = Math.min(minValue, macd)
        maxValue = Math.max(maxValue, macd)
      }
    }

    if (!Number.isFinite(minValue) || !Number.isFinite(maxValue)) return

    const absMax = Math.max(Math.abs(minValue), Math.abs(maxValue), 1)
    minValue = -absMax
    maxValue = absMax
    const valueRange = maxValue - minValue
    const valueToY = (value) => top + (1 - ((value - minValue) / valueRange)) * height

    this.ctx.save()
    this.ctx.fillStyle = '#f7fbff'
    this.ctx.fillRect(left, top, right - left, height)

    this.ctx.strokeStyle = '#d9d9d9'
    this.ctx.lineWidth = 1
    this.ctx.strokeRect(left, top, right - left, height)

    ;[minValue / 2, 0, maxValue / 2].forEach((level) => {
      const y = valueToY(level)
      this.ctx.strokeStyle = level === 0 ? '#cbd5e1' : '#bfdbfe'
      this.ctx.setLineDash(level === 0 ? [4, 4] : [6, 4])
      this.ctx.beginPath()
      this.ctx.moveTo(left, y)
      this.ctx.lineTo(right, y)
      this.ctx.stroke()
      this.ctx.setLineDash([])
      this.ctx.fillStyle = '#64748b'
      this.ctx.font = '11px Arial'
      this.ctx.textAlign = 'left'
      this.ctx.fillText(level === 0 ? '0' : level.toFixed(2), right + 8, y + 4)
    })

    const { visibleCandles } = this.getVisibleRange()
    const candleSlot = this.chartWidth / visibleCandles

    for (let i = 0; i < this.macdData.length; i++) {
      const point = this.macdData[i]
      const idx = Number.isInteger(point.chart_idx) ? point.chart_idx : this.findDataIndexByTime(point.timestamp)
      const histValue = Number(point.macd)
      if (idx == null || !Number.isFinite(histValue)) continue

      const x = this.indexToX(idx)
      if (x === null) continue

      const y = valueToY(histValue)
      const barTop = Math.min(midY, y)
      const barHeight = Math.max(1, Math.abs(y - midY))
      this.ctx.fillStyle = histValue >= 0 ? 'rgba(22, 163, 74, 0.45)' : 'rgba(220, 38, 38, 0.45)'
      this.ctx.fillRect(x - candleSlot * 0.3, barTop, candleSlot * 0.6, barHeight)
    }

    const drawSeries = (key, color) => {
      this.ctx.strokeStyle = color
      this.ctx.lineWidth = 2
      this.ctx.beginPath()

      let drewSegment = false
      for (let i = 0; i < this.macdData.length; i++) {
        const point = this.macdData[i]
        const idx = Number.isInteger(point.chart_idx) ? point.chart_idx : this.findDataIndexByTime(point.timestamp)
        const value = Number(point[key])
        if (idx == null || !Number.isFinite(value)) continue

        const x = this.indexToX(idx)
        if (x === null) continue

        const y = valueToY(value)
        if (!drewSegment) {
          this.ctx.moveTo(x, y)
          drewSegment = true
        } else {
          this.ctx.lineTo(x, y)
        }
      }

      if (drewSegment) {
        this.ctx.stroke()
      }
    }

    drawSeries('dif', '#0f766e')
    drawSeries('dea', '#1d4ed8')

    const hoveredMacd = this.getMACDValueForIndex(this.hoveredCandleIdx)
    if (hoveredMacd) {
      const hoveredY = valueToY(hoveredMacd.dif)
      this.ctx.fillStyle = '#0f766e'
      this.ctx.beginPath()
      this.ctx.arc(hoveredMacd.x, hoveredY, 4, 0, Math.PI * 2)
      this.ctx.fill()

      const deaY = valueToY(hoveredMacd.dea)
      this.ctx.fillStyle = '#1d4ed8'
      this.ctx.beginPath()
      this.ctx.arc(hoveredMacd.x, deaY, 4, 0, Math.PI * 2)
      this.ctx.fill()

      this.ctx.fillStyle = 'rgba(15, 118, 110, 0.08)'
      this.ctx.fillRect(right - 208, top + 8, 200, 42)
      this.ctx.strokeStyle = '#0f766e'
      this.ctx.strokeRect(right - 208, top + 8, 200, 42)
      this.ctx.font = 'bold 12px Arial'
      this.ctx.textAlign = 'left'
      this.ctx.fillStyle = '#115e59'
      this.ctx.fillText(`DIF ${hoveredMacd.dif.toFixed(2)}`, right - 202, top + 24)
      this.ctx.fillStyle = '#1d4ed8'
      this.ctx.fillText(`DEA ${hoveredMacd.dea.toFixed(2)}`, right - 202, top + 40)
      this.ctx.fillStyle = hoveredMacd.macd >= 0 ? '#15803d' : '#b91c1c'
      this.ctx.fillText(`MACD ${hoveredMacd.macd.toFixed(2)}`, right - 102, top + 24)
    }

    this.ctx.fillStyle = '#115e59'
    this.ctx.font = '12px Arial'
    this.ctx.textAlign = 'left'
    this.ctx.fillText('MACD (89,200,51)', left + 8, top + 16)
    this.ctx.restore()
  }

  drawCandlesticks() {
    if (this.data.length === 0) return

    const { visibleCandles, startIdx } = this.getVisibleRange()
    const maxDrawableCandles = Math.max(300, Math.floor(this.chartWidth * 1.5))
    const stride = Math.max(1, Math.ceil(visibleCandles / maxDrawableCandles))

    for (let i = 0; i < visibleCandles && startIdx + i < this.data.length; i += stride) {
      const bucketStart = startIdx + i
      const bucketEnd = Math.min(bucketStart + stride - 1, this.data.length - 1, startIdx + visibleCandles - 1)
      const candle = stride === 1
        ? this.data[bucketStart]
        : this.buildAggregatedCandle(bucketStart, bucketEnd)
      const x = this.indexToX(bucketStart + Math.floor((bucketEnd - bucketStart) / 2))
      const candleWidth = Math.max(1, (this.chartWidth / visibleCandles) * 0.8 * stride)

      if (x === null) continue

      const isHovered = this.hoveredCandleIdx >= bucketStart && this.hoveredCandleIdx <= bucketEnd
      this.drawCandle(x, candle, candleWidth, isHovered)
    }
  }

  computeEMA(period) {
    if (!Array.isArray(this.data) || this.data.length === 0) return []

    const alpha = 2 / (period + 1)
    let emaValue = null

    return this.data.map((candle) => {
      const close = Number(candle?.Close_price)
      if (!Number.isFinite(close)) {
        return null
      }
      emaValue = emaValue == null ? close : emaValue + alpha * (close - emaValue)
      return emaValue
    })
  }

  drawEMALegend() {
    const items = [
      { label: 'EMA 51', color: '#d97706' },
      { label: 'EMA 89', color: '#2563eb' },
      { label: 'EMA 200', color: '#7c3aed' },
    ]

    this.ctx.save()
    this.ctx.font = '12px Arial'
    this.ctx.textAlign = 'left'

    let x = this.padding.left + 8
    const y = this.padding.top - 20
    items.forEach((item) => {
      this.ctx.fillStyle = item.color
      this.ctx.fillRect(x, y - 9, 14, 3)
      this.ctx.fillText(item.label, x + 20, y)
      x += 82
    })

    this.ctx.restore()
  }

  drawEMASeries(series, color) {
    if (!Array.isArray(series) || series.length === 0) return

    this.ctx.save()
    this.ctx.strokeStyle = color
    this.ctx.lineWidth = 1.8
    this.ctx.beginPath()

    let drewSegment = false
    for (let idx = 0; idx < series.length; idx++) {
      const value = series[idx]
      if (!Number.isFinite(value)) continue

      const x = this.indexToX(idx)
      if (x === null) continue

      const y = this.priceToY(value)
      if (!drewSegment) {
        this.ctx.moveTo(x, y)
        drewSegment = true
      } else {
        this.ctx.lineTo(x, y)
      }
    }

    if (drewSegment) {
      this.ctx.stroke()
    }

    if (this.hoveredCandleIdx >= 0) {
      const hoveredValue = series[this.hoveredCandleIdx]
      const hoveredX = this.indexToX(this.hoveredCandleIdx)
      if (Number.isFinite(hoveredValue) && hoveredX !== null) {
        this.ctx.fillStyle = color
        this.ctx.beginPath()
        this.ctx.arc(hoveredX, this.priceToY(hoveredValue), 3, 0, Math.PI * 2)
        this.ctx.fill()
      }
    }

    this.ctx.restore()
  }

  drawEMAOverlays() {
    const { ema51, ema89, ema200 } = this.emaData || {}
    if (!Array.isArray(ema51) || ema51.length === 0) return

    this.drawEMASeries(ema51, '#d97706')
    this.drawEMASeries(ema89, '#2563eb')
    this.drawEMASeries(ema200, '#7c3aed')
    this.drawEMALegend()
  }

  drawFVG() {
    const { visibleCandles, startIdx } = this.getVisibleRange()
    
    // Helper to draw a horizontal FVG zone at candle `idx`
    // Backend provides `idx` as the middle candle (k) of the 3-candle FVG (k-1, k, k+1),
    // and `level_low/level_high` are the actual price gap boundaries.
    // Đồng thời kéo ngang sang 4 cây nến tiếp theo.
    const drawFVGZone = (fvg, type, colorFill, colorStroke) => {
      const idx = Number(fvg?.idx)
      if (idx < startIdx || idx >= startIdx + visibleCandles) return

      const xCenterStart = this.indexToX(idx)
      if (xCenterStart === null) return

      const candleSlot = this.chartWidth / visibleCandles
      const candleWidth = candleSlot

      // Extend FVG zone over the next 4 candles
      const lastIdx = Math.min(
        idx + 4,
        startIdx + visibleCandles - 1,
        this.data.length - 1
      )
      const xCenterEnd = this.indexToX(lastIdx)
      if (xCenterEnd === null) return

      const xLeft = xCenterStart - candleWidth / 2
      const zoneWidth = (xCenterEnd - xCenterStart) + candleWidth

      const levelHigh = Number(fvg?.level_high)
      const levelLow = Number(fvg?.level_low)
      if (!Number.isFinite(levelHigh) || !Number.isFinite(levelLow)) return

      const topPrice = Math.max(levelHigh, levelLow)
      const bottomPrice = Math.min(levelHigh, levelLow)

      const topY = this.priceToY(topPrice)
      const bottomY = this.priceToY(bottomPrice)
      const height = Math.max(2, bottomY - topY)

      // Semi-transparent yellow zone
      this.ctx.fillStyle = colorFill
      this.ctx.fillRect(xLeft, topY, zoneWidth, height)

      // Border for clearer visibility
      this.ctx.strokeStyle = colorStroke
      this.ctx.lineWidth = 1.5
      this.ctx.strokeRect(xLeft, topY, zoneWidth, height)
    }
    
    // Draw Bullish FVG (yellow shaded zones)
    this.fvgData.bullish.forEach((fvg) => {
      drawFVGZone(
        fvg,
        'bullish',
        'rgba(255, 215, 0, 0.25)',  // fill: yellow, ~25% transparent
        '#FFC107'                  // border: warm yellow
      )
    })
    
    // Draw Bearish FVG (same style, yellow shaded zones)
    this.fvgData.bearish.forEach((fvg) => {
      drawFVGZone(
        fvg,
        'bearish',
        'rgba(255, 215, 0, 0.25)',  // fill: yellow, ~25% transparent
        '#FFC107'                  // border: warm yellow
      )
    })
  }

  drawExtrema() {
    if (!this.extrema || this.data.length === 0) return

    const drawDot = (idx, price, color) => {
      const x = this.indexToX(idx)
      if (x === null) return
      const y = this.priceToY(price)
      this.ctx.fillStyle = color
      this.ctx.beginPath()
      this.ctx.arc(x, y, 2, 0, Math.PI * 2)
      this.ctx.fill()
    }

    const drawTriangle = (idx, price, direction, color) => {
      const x = this.indexToX(idx)
      if (x === null) return
      const y = this.priceToY(price)
      const size = 6
      this.ctx.fillStyle = color
      this.ctx.beginPath()
      if (direction === 'down') {
        this.ctx.moveTo(x - size, y - size)
        this.ctx.lineTo(x + size, y - size)
        this.ctx.lineTo(x, y + size)
      } else {
        this.ctx.moveTo(x - size, y + size)
        this.ctx.lineTo(x + size, y + size)
        this.ctx.lineTo(x, y - size)
      }
      this.ctx.closePath()
      this.ctx.fill()
    }

    this.extrema.peaks.forEach((idx) => {
      drawDot(idx, Number(this.data[idx].High_price), '#616161')
    })
    this.extrema.bottoms.forEach((idx) => {
      drawDot(idx, Number(this.data[idx].Low_price), '#616161')
    })
    this.extrema.sh.forEach((idx) => {
      drawTriangle(idx, Number(this.data[idx].High_price), 'down', '#e53935')
    })
    this.extrema.sl.forEach((idx) => {
      drawTriangle(idx, Number(this.data[idx].Low_price), 'up', '#1e88e5')
    })
  }

  drawTradeMarkers() {
    if (!Array.isArray(this.tradeMarkers) || this.tradeMarkers.length === 0 || this.data.length === 0) return

    this.tradeMarkers.forEach((trade) => {
      const exitVisual = this.getTradeExitVisual(trade)
      const entryIdx = Number.isInteger(trade.entry_idx) ? trade.entry_idx : this.findDataIndexByTime(trade.entry_time)
      const exitIdx = Number.isInteger(trade.exit_idx) ? trade.exit_idx : this.findDataIndexByTime(trade.exit_time)
      const entryX = entryIdx !== null ? this.indexToX(entryIdx) : null
      const exitX = exitIdx !== null ? this.indexToX(exitIdx) : null

      if (entryX !== null) {
        const levelEndX = exitX ?? entryX
        const stopPrice = Number(trade.stop_price)
        const takeProfitPrice = Number(trade.take_profit_price)

        if (Number.isFinite(stopPrice)) {
          this.ctx.save()
          this.ctx.strokeStyle = exitVisual.usesStopLine ? exitVisual.lineColor : 'rgba(220, 38, 38, 0.75)'
          this.ctx.lineWidth = exitVisual.usesStopLine ? 2 : 1
          this.ctx.setLineDash([4, 3])
          this.ctx.beginPath()
          this.ctx.moveTo(entryX, this.priceToY(stopPrice))
          this.ctx.lineTo(levelEndX, this.priceToY(stopPrice))
          this.ctx.stroke()
          this.ctx.restore()
        }

        if (Number.isFinite(takeProfitPrice)) {
          this.ctx.save()
          this.ctx.strokeStyle = exitVisual.usesTakeProfitLine ? exitVisual.lineColor : 'rgba(22, 163, 74, 0.75)'
          this.ctx.lineWidth = exitVisual.usesTakeProfitLine ? 2 : 1
          this.ctx.setLineDash([4, 3])
          this.ctx.beginPath()
          this.ctx.moveTo(entryX, this.priceToY(takeProfitPrice))
          this.ctx.lineTo(levelEndX, this.priceToY(takeProfitPrice))
          this.ctx.stroke()
          this.ctx.restore()
        }
      }

      if (entryIdx !== null) {
        this.drawTradeEntry(entryIdx, Number(trade.entry_price), trade.side)
      }

      if (exitIdx !== null) {
        this.drawTradeExit(exitIdx, Number(trade.exit_price), trade)
      }

      if (entryIdx !== null && exitIdx !== null) {
        if (entryX !== null && exitX !== null) {
          this.ctx.strokeStyle = Number(trade.net_pnl) >= 0 ? 'rgba(30, 136, 229, 0.35)' : 'rgba(230, 57, 70, 0.35)'
          this.ctx.lineWidth = 1
          this.ctx.beginPath()
          this.ctx.moveTo(entryX, this.priceToY(Number(trade.entry_price)))
          this.ctx.lineTo(exitX, this.priceToY(Number(trade.exit_price)))
          this.ctx.stroke()
        }
      }
    })
  }

  drawSignalMarkers() {
    if (!Array.isArray(this.signalMarkers) || this.signalMarkers.length === 0 || this.data.length === 0) return

    const { visibleCandles, startIdx } = this.getVisibleRange()
    const endIdx = startIdx + visibleCandles
    const candleSlot = this.chartWidth / visibleCandles
    const labelEvery = candleSlot < 8 ? 12 : candleSlot < 16 ? 5 : 1
    let drawn = 0

    this.signalMarkers.forEach((marker) => {
      const idx = Number.isInteger(marker.chart_idx) ? marker.chart_idx : this.findDataIndexByTime(marker.time)
      if (!Number.isInteger(idx) || idx < startIdx || idx >= endIdx) return

      const x = this.indexToX(idx)
      if (x === null) return

      const side = String(marker.side || '').toUpperCase()
      const markerType = String(marker.marker_type || '').toUpperCase()
      const isArm = markerType === 'ARM'
      const isConfirm = markerType === 'CONFIRM'
      const price = Number(marker.price)
      const candle = this.data[idx]
      const fallbackPrice = side === 'SELL' ? Number(candle.High_price) : Number(candle.Low_price)
      const y = this.priceToY(Number.isFinite(price) ? price : fallbackPrice)
      const color = isArm
        ? '#f59e0b'
        : (isConfirm ? '#16a34a' : (side === 'SELL' ? '#d946ef' : '#2563eb'))
      const label = marker.label || (isArm ? 'ARM' : (isConfirm ? 'CONF' : 'SIG'))

      this.ctx.save()
      this.ctx.fillStyle = color
      this.ctx.strokeStyle = '#ffffff'
      this.ctx.lineWidth = 1.5

      if (isArm || isConfirm) {
        this.ctx.beginPath()
        this.ctx.moveTo(x, y - 6)
        this.ctx.lineTo(x + 6, y)
        this.ctx.lineTo(x, y + 6)
        this.ctx.lineTo(x - 6, y)
        this.ctx.closePath()
        this.ctx.fill()
        this.ctx.stroke()
      } else if (side === 'SELL') {
        this.ctx.fillRect(x - 4, y - 4, 8, 8)
        this.ctx.strokeRect(x - 4, y - 4, 8, 8)
      } else {
        this.ctx.beginPath()
        this.ctx.arc(x, y, 4.5, 0, Math.PI * 2)
        this.ctx.fill()
        this.ctx.stroke()
      }

      if (drawn % labelEvery === 0) {
        this.ctx.font = 'bold 10px Arial'
        this.ctx.textAlign = 'left'
        this.ctx.fillStyle = color
        this.ctx.fillText(label, x + 7, y - 7)
      }
      drawn += 1
      this.ctx.restore()
    })
  }

  drawTriangles() {
    if (!Array.isArray(this.trianglePatterns) || this.trianglePatterns.length === 0 || this.data.length === 0) return

    const resolveIdx = (value, timeValue) => {
      if (Number.isInteger(value)) {
        return value
      }
      return this.findDataIndexByTime(timeValue)
    }

    this.trianglePatterns.forEach((pattern, index) => {
      const triangleType = String(pattern?.triangle_type || 'symmetrical').toLowerCase()
      const breakoutDirection = String(pattern?.breakout?.direction || 'none').toLowerCase()
      const palette = triangleType === 'ascending'
        ? {
            fill: 'rgba(37, 99, 235, 0.10)',
            upper: '#2563eb',
            lower: '#1d4ed8',
            label: '#1e40af',
            name: 'Ascending',
          }
        : triangleType === 'descending'
          ? {
              fill: 'rgba(220, 38, 38, 0.10)',
              upper: '#dc2626',
              lower: '#b91c1c',
              label: '#991b1b',
              name: 'Descending',
            }
          : {
              fill: 'rgba(249, 115, 22, 0.10)',
              upper: '#f97316',
              lower: '#ea580c',
              label: '#9a3412',
              name: 'Symmetrical',
            }

      const polygon = Array.isArray(pattern?.polygon) ? pattern.polygon : []
      const upperLine = pattern?.upper_line
      const lowerLine = pattern?.lower_line
      if (polygon.length < 4 || !upperLine || !lowerLine) return

      const points = polygon.map((point) => {
        const pointIdx = resolveIdx(point?.idx, point?.timestamp)
        const x = this.indexToX(pointIdx)
        if (x === null) return null
        return {
          x,
          y: this.priceToY(Number(point.price)),
        }
      })

      if (points.some((point) => point === null)) {
        return
      }

      this.ctx.save()
  this.ctx.fillStyle = palette.fill
      this.ctx.beginPath()
      this.ctx.moveTo(points[0].x, points[0].y)
      for (let idx = 1; idx < points.length; idx++) {
        this.ctx.lineTo(points[idx].x, points[idx].y)
      }
      this.ctx.closePath()
      this.ctx.fill()

      const drawLine = (line, color) => {
        const startIdx = resolveIdx(line?.start_idx, line?.start_time)
        const endIdx = resolveIdx(line?.end_idx, line?.end_time)
        const startX = this.indexToX(startIdx)
        const endX = this.indexToX(endIdx)
        if (startX === null || endX === null) return

        this.ctx.strokeStyle = color
        this.ctx.lineWidth = 2
        this.ctx.beginPath()
        this.ctx.moveTo(startX, this.priceToY(Number(line.start_price)))
        this.ctx.lineTo(endX, this.priceToY(Number(line.end_price)))
        this.ctx.stroke()
      }

      drawLine(upperLine, palette.upper)
      drawLine(lowerLine, palette.lower)

      const labelPoint = points[0]
      this.ctx.fillStyle = palette.label
      this.ctx.font = 'bold 11px Arial'
      this.ctx.textAlign = 'left'
      const breakoutLabel = breakoutDirection === 'up'
        ? 'Break Up'
        : breakoutDirection === 'down'
          ? 'Break Down'
          : 'No Break'
      this.ctx.fillText(`${palette.name} ${index + 1} | ${breakoutLabel}`, labelPoint.x + 6, labelPoint.y - 8)

      const breakout = pattern?.breakout
      const breakoutIdx = resolveIdx(breakout?.idx, breakout?.time)
      if (breakout && breakoutIdx !== null && breakoutIdx !== undefined && Number.isFinite(Number(breakout.price))) {
        const breakoutX = this.indexToX(Number(breakoutIdx))
        if (breakoutX !== null) {
          const breakoutY = this.priceToY(Number(breakout.price))
          this.ctx.fillStyle = breakoutDirection === 'up' ? '#16a34a' : breakoutDirection === 'down' ? '#dc2626' : '#6b7280'
          this.ctx.strokeStyle = '#ffffff'
          this.ctx.lineWidth = 2
          this.ctx.beginPath()
          this.ctx.arc(breakoutX, breakoutY, 6, 0, Math.PI * 2)
          this.ctx.fill()
          this.ctx.stroke()
        }
      }
      this.ctx.restore()
    })
  }

  drawTradeEntry(idx, price, side) {
    const x = this.indexToX(idx)
    if (x === null) return

    const y = this.priceToY(price)
    const size = 8
    const normalizedSide = String(side || '').toUpperCase()
    const isLong = normalizedSide === 'LONG' || normalizedSide === 'BUY'

    this.ctx.save()
    this.ctx.lineWidth = 2.5
    this.ctx.strokeStyle = '#ffffff'

    if (isLong) {
      this.ctx.fillStyle = '#16a34a'
      this.ctx.beginPath()
      this.ctx.arc(x, y, size, 0, Math.PI * 2)
      this.ctx.fill()
      this.ctx.stroke()
    } else {
      this.ctx.fillStyle = '#d946ef'
      this.ctx.fillRect(x - size, y - size, size * 2, size * 2)
      this.ctx.strokeRect(x - size, y - size, size * 2, size * 2)
    }

    this.ctx.restore()
  }

  getTradeExitVisual(trade) {
    const exitReason = String(trade?.exit_reason || '').toUpperCase()
    const netPnl = Number(trade?.net_pnl)
    const pnlLabel = Number.isFinite(netPnl)
      ? `${netPnl > 0 ? '+' : ''}${netPnl.toFixed(1)}`
      : 'PNL ?'
    const isLoss = Number.isFinite(netPnl) && netPnl < 0

    if (exitReason === 'TAKE_PROFIT') {
      return {
        label: pnlLabel,
        color: isLoss ? '#dc2626' : '#16a34a',
        lineColor: isLoss ? 'rgba(220, 38, 38, 0.95)' : 'rgba(22, 163, 74, 0.95)',
        usesStopLine: false,
        usesTakeProfitLine: true,
      }
    }

    if (exitReason === 'STOP_LOSS' && netPnl > 0) {
      return {
        label: pnlLabel,
        color: '#f59e0b',
        lineColor: 'rgba(245, 158, 11, 0.95)',
        usesStopLine: true,
        usesTakeProfitLine: false,
      }
    }

    if (exitReason === 'STOP_LOSS') {
      return {
        label: pnlLabel,
        color: isLoss ? '#dc2626' : '#6b7280',
        lineColor: isLoss ? 'rgba(220, 38, 38, 0.95)' : 'rgba(107, 114, 128, 0.95)',
        usesStopLine: true,
        usesTakeProfitLine: false,
      }
    }

    return {
      label: pnlLabel,
      color: netPnl >= 0 ? '#2563eb' : '#dc2626',
      lineColor: netPnl >= 0 ? 'rgba(37, 99, 235, 0.95)' : 'rgba(220, 38, 38, 0.95)',
      usesStopLine: false,
      usesTakeProfitLine: false,
    }
  }

  drawTrendlines() {
    if (!Array.isArray(this.trendlinePatterns) || this.trendlinePatterns.length === 0 || this.data.length === 0) return

    const resolveIdx = (value, timeValue) => {
      if (timeValue) {
        return this.findDataIndexByTime(timeValue)
          ?? this.findDataIndexAtOrBeforeTime(timeValue)
          ?? null
      }
      if (Number.isInteger(value) && value >= 0 && value < this.data.length) {
        return value
      }
      return null
    }

    const drawAnchorLabel = (x, y, text, color, align = 'center') => {
      this.ctx.save()
      this.ctx.fillStyle = '#ffffff'
      this.ctx.strokeStyle = color
      this.ctx.lineWidth = 2
      this.ctx.beginPath()
      this.ctx.arc(x, y, 4.5, 0, Math.PI * 2)
      this.ctx.fill()
      this.ctx.stroke()

      this.ctx.font = 'bold 11px Arial'
      this.ctx.textAlign = align
      this.ctx.textBaseline = 'bottom'
      this.ctx.lineWidth = 3
      this.ctx.strokeStyle = 'rgba(255,255,255,0.9)'
      this.ctx.strokeText(text, x, y - 8)
      this.ctx.fillStyle = color
      this.ctx.fillText(text, x, y - 8)
      this.ctx.restore()
    }

    const drawLine = (line, fallbackColor, label) => {
      const startIdx = resolveIdx(line?.start_idx, line?.start_time)
      const endIdx = resolveIdx(line?.end_idx, line?.end_time)
      if (!Number.isFinite(startIdx) || !Number.isFinite(endIdx)) return
      const startX = this.indexToX(startIdx)
      const endX = this.indexToX(endIdx)
      if (startX === null || endX === null) return
      const startPrice = Number(line?.start_price)
      const endPrice = Number(line?.end_price)
      if (!Number.isFinite(startPrice) || !Number.isFinite(endPrice)) return

      const color = line?.color || fallbackColor
      this.ctx.save()
      this.ctx.strokeStyle = color
      this.ctx.lineWidth = line?.width || 2
      this.ctx.setLineDash(line?.dash || [8, 5])
      this.ctx.beginPath()
      this.ctx.moveTo(startX, this.priceToY(startPrice))
      this.ctx.lineTo(endX, this.priceToY(endPrice))
      this.ctx.stroke()
      this.ctx.setLineDash([])

      const startY = this.priceToY(startPrice)
      const endY = this.priceToY(endPrice)
      if (line?.show_anchor_labels !== false) {
        const anchorPrefix = line?.kind === 'upper'
          ? 'SH'
          : line?.kind === 'lower'
            ? 'SL'
            : 'P'
        const anchorAIdx = resolveIdx(Number(line?.anchor_a_idx), line?.anchor_a_time)
        const anchorBIdx = resolveIdx(Number(line?.anchor_b_idx), line?.anchor_b_time)
        const anchorAX = this.indexToX(anchorAIdx)
        const anchorBX = this.indexToX(anchorBIdx)
        const anchorAPrice = Number(line?.anchor_a_price)
        const anchorBPrice = Number(line?.anchor_b_price)
        if (anchorAX !== null && Number.isFinite(anchorAPrice)) {
          drawAnchorLabel(anchorAX, this.priceToY(anchorAPrice), `${anchorPrefix}1`, color)
        }
        if (anchorBX !== null && Number.isFinite(anchorBPrice)) {
          drawAnchorLabel(anchorBX, this.priceToY(anchorBPrice), `${anchorPrefix}2`, color)
        }
        if (line?.project_to_entry) {
          drawAnchorLabel(endX, endY, 'ENTRY', color)
        } else if (anchorAX === null && anchorBX === null) {
          drawAnchorLabel(startX, startY, `${anchorPrefix}1`, color)
          drawAnchorLabel(endX, endY, `${anchorPrefix}2`, color)
        }
      }

      if (label && line?.show_label !== false) {
        this.ctx.fillStyle = color
        this.ctx.font = 'bold 10px Arial'
        this.ctx.textAlign = 'left'
        this.ctx.fillText(label, startX + 8, startY + 14)
      }
      this.ctx.restore()
    }

    this.trendlinePatterns.forEach((pattern, index) => {
      const labelPrefix = pattern?.source === 'shsl_trade_report'
        ? `SH/SL ${index + 1}`
        : pattern?.source === 'shsl_barrier_report'
          ? `Barrier ${index + 1}`
          : `Line ${index + 1}`
      if (pattern?.signal_line) {
        drawLine(pattern.signal_line, pattern.signal_line.kind === 'upper' ? '#7c3aed' : '#0891b2', `${labelPrefix} signal`)
      }
      if (pattern?.target_line) {
        drawLine(pattern.target_line, pattern.target_line.kind === 'upper' ? '#16a34a' : '#dc2626', `${labelPrefix} target`)
      }
    })
  }

  drawTradeExit(idx, price, trade) {
    const x = this.indexToX(idx)
    if (x === null) return

    const y = this.priceToY(price)
    const exitVisual = this.getTradeExitVisual(trade)

    this.ctx.save()
    this.ctx.strokeStyle = exitVisual.color
    this.ctx.lineWidth = 3
    this.ctx.beginPath()
    this.ctx.moveTo(x - 7, y - 7)
    this.ctx.lineTo(x + 7, y + 7)
    this.ctx.moveTo(x + 7, y - 7)
    this.ctx.lineTo(x - 7, y + 7)
    this.ctx.stroke()

    this.ctx.fillStyle = exitVisual.color
    this.ctx.font = 'bold 11px Arial'
    this.ctx.textAlign = 'left'
    this.ctx.fillText(exitVisual.label, x + 10, y - 10)
    this.ctx.restore()
  }

  findDataIndexByTime(timeValue) {
    if (!timeValue) return null

    const targetMs = this.normalizeTimestamp(timeValue)
    if (targetMs === null) return null

    return this.timestampToIndex.has(targetMs) ? this.timestampToIndex.get(targetMs) : null
  }

  findDataIndexAtOrBeforeTime(timeValue) {
    const targetMs = this.normalizeTimestamp(timeValue)
    if (targetMs === null || !Array.isArray(this.data) || this.data.length === 0) return null

    let candidate = null
    for (let i = 0; i < this.data.length; i++) {
      const candleMs = this.normalizeTimestamp(this.data[i]?.time || this.data[i]?.timestamp || this.data[i]?.Time || this.data[i]?.Timestamp)
      if (candleMs === null) continue
      if (candleMs > targetMs) {
        break
      }
      candidate = i
    }
    return candidate
  }

  normalizeTimestamp(value) {
    if (!value) return null

    if (value instanceof Date) {
      return Number.isNaN(value.getTime()) ? null : value.getTime()
    }

    if (typeof value === 'number') {
      return Number.isFinite(value) ? value : null
    }

    const parsed = Date.parse(value)
    return Number.isNaN(parsed) ? null : parsed
  }

  buildAggregatedCandle(startIdx, endIdx) {
    const first = this.data[startIdx]
    const last = this.data[endIdx]
    let high = Number(first.High_price)
    let low = Number(first.Low_price)

    for (let i = startIdx + 1; i <= endIdx; i++) {
      high = Math.max(high, Number(this.data[i].High_price))
      low = Math.min(low, Number(this.data[i].Low_price))
    }

    return {
      ...first,
      Open_price: first.Open_price,
      Close_price: last.Close_price,
      High_price: high,
      Low_price: low,
      timestamp: first.timestamp,
    }
  }

  rebuildTimestampIndex() {
    this.timestampToIndex = new Map()

    for (let i = 0; i < this.data.length; i++) {
      const candle = this.data[i]
      const normalized = this.normalizeTimestamp(
        candle?.time || candle?.timestamp || candle?.Time || candle?.Timestamp
      )
      if (normalized !== null && !this.timestampToIndex.has(normalized)) {
        this.timestampToIndex.set(normalized, i)
      }
    }
  }

  mapTradeMarkersToIndexes(tradeMarkers) {
    if (!Array.isArray(tradeMarkers)) return []

    return tradeMarkers.map((trade) => ({
      ...trade,
      entry_idx: this.findDataIndexByTime(trade.entry_time)
        ?? this.findDataIndexAtOrBeforeTime(trade.entry_time)
        ?? (Number.isInteger(trade.entry_idx)
          ? trade.entry_idx
          : (Number.isInteger(trade.entry_index) ? trade.entry_index : null)),
      exit_idx: this.findDataIndexByTime(trade.exit_time)
        ?? this.findDataIndexAtOrBeforeTime(trade.exit_time)
        ?? (Number.isInteger(trade.exit_idx)
          ? trade.exit_idx
          : (Number.isInteger(trade.exit_index) ? trade.exit_index : null)),
    }))
  }

  mapSignalMarkersToIndexes(signalMarkers) {
    if (!Array.isArray(signalMarkers)) return []

    return signalMarkers.map((marker) => ({
      ...marker,
      chart_idx: this.findDataIndexByTime(marker.time)
        ?? this.findDataIndexAtOrBeforeTime(marker.time)
        ?? (Number.isInteger(marker.chart_idx) ? marker.chart_idx : null),
    }))
  }


  drawCandle(x, candle, width, isHovered) {
    const open = parseFloat(candle.Open_price)
    const close = parseFloat(candle.Close_price)
    const high = parseFloat(candle.High_price)
    const low = parseFloat(candle.Low_price)

    const highY = this.priceToY(high)
    const lowY = this.priceToY(low)
    const openY = this.priceToY(open)
    const closeY = this.priceToY(close)

    const isGreen = close >= open
    const color = isGreen ? '#26a69a' : '#ef5350'
    const opacity = isHovered ? 1 : 0.85

    // Draw wick
    this.ctx.strokeStyle = color
    this.ctx.lineWidth = isHovered ? 2 : 1
    this.ctx.globalAlpha = opacity
    this.ctx.beginPath()
    this.ctx.moveTo(x, highY)
    this.ctx.lineTo(x, lowY)
    this.ctx.stroke()

    // Draw body
    const bodyTop = Math.min(openY, closeY)
    const bodyHeight = Math.abs(closeY - openY) || 2
    this.ctx.fillStyle = color
    this.ctx.fillRect(x - width / 2, bodyTop, width, bodyHeight)

    // Highlight on hover
    if (isHovered) {
      this.ctx.strokeStyle = '#000'
      this.ctx.lineWidth = 2
      this.ctx.strokeRect(x - width / 2 - 2, bodyTop - 2, width + 4, bodyHeight + 4)
    }

    this.ctx.globalAlpha = 1
  }

  drawCrosshair() {
    if (!this.tooltipPos) return

    this.ctx.strokeStyle = '#999'
    this.ctx.lineWidth = 1
    this.ctx.setLineDash([5, 5])

    // Vertical line
    this.ctx.beginPath()
    this.ctx.moveTo(this.tooltipPos.x, this.padding.top)
    this.ctx.lineTo(this.tooltipPos.x, this.chartContentBottom)
    this.ctx.stroke()

    // Horizontal line
    this.ctx.beginPath()
    this.ctx.moveTo(this.padding.left, this.tooltipPos.y)
    this.ctx.lineTo(this.width - this.padding.right, this.tooltipPos.y)
    this.ctx.stroke()

    this.ctx.setLineDash([])
  }

  drawTooltip() {
    if (this.hoveredCandleIdx < 0) return

    const candle = this.data[this.hoveredCandleIdx]
    const hoveredEMA = this.getEMAValuesForIndex(this.hoveredCandleIdx)
    const hoveredRSI = this.getRSIValueForIndex(this.hoveredCandleIdx)
    const hoveredMacd = this.getMACDValueForIndex(this.hoveredCandleIdx)
    const date = new Date(candle.timestamp)
    const timeStr = date.toLocaleString('en-US', { 
      timeZone: 'Asia/Ho_Chi_Minh',
      month: 'short', 
      day: 'numeric', 
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit'
    })

    const segments = [
      {
        text: `${timeStr} | O: $${this.formatPrice(candle.Open_price)} H: $${this.formatPrice(candle.High_price)} L: $${this.formatPrice(candle.Low_price)} C: $${this.formatPrice(candle.Close_price)}`,
        color: '#ffffff',
      },
    ]

    if (hoveredEMA) {
      segments.push({ text: ' | EMA51: ' + hoveredEMA.ema51.toFixed(2), color: '#f59e0b' })
      segments.push({ text: ' EMA89: ' + hoveredEMA.ema89.toFixed(2), color: '#60a5fa' })
      segments.push({ text: ' EMA200: ' + hoveredEMA.ema200.toFixed(2), color: '#c084fc' })
    }
    if (hoveredRSI) {
      segments.push({ text: ` | RSI24 1H: ${hoveredRSI.value.toFixed(2)}`, color: '#ffffff' })
    }
    if (hoveredMacd) {
      segments.push({ text: ` | DIF: ${hoveredMacd.dif.toFixed(2)} DEA: ${hoveredMacd.dea.toFixed(2)} MACD: ${hoveredMacd.macd.toFixed(2)}`, color: '#ffffff' })
    }

    // Fixed position at top-left
    const tooltipX = this.padding.left + 10
    const tooltipY = this.padding.top + 15

    // Tooltip background
    this.ctx.font = 'bold 12px Arial'
    const textWidth = segments.reduce((sum, segment) => sum + this.ctx.measureText(segment.text).width, 0)
    const tooltipWidth = Math.max(460, textWidth + 16)
    this.ctx.fillStyle = 'rgba(0, 0, 0, 0.85)'
    this.ctx.fillRect(tooltipX, tooltipY - 20, tooltipWidth, 25)

    // Tooltip text
    this.ctx.textAlign = 'left'
    let currentX = tooltipX + 5
    segments.forEach((segment) => {
      this.ctx.fillStyle = segment.color
      this.ctx.fillText(segment.text, currentX, tooltipY - 5)
      currentX += this.ctx.measureText(segment.text).width
    })
  }

  getEMAValuesForIndex(idx) {
    if (!this.emaData || idx == null || idx < 0) {
      return null
    }

    const ema51 = this.emaData?.ema51?.[idx]
    const ema89 = this.emaData?.ema89?.[idx]
    const ema200 = this.emaData?.ema200?.[idx]
    if (!Number.isFinite(ema51) || !Number.isFinite(ema89) || !Number.isFinite(ema200)) {
      return null
    }

    return { ema51, ema89, ema200 }
  }

  getRSIValueForIndex(idx) {
    if (!Array.isArray(this.rsiData) || this.rsiData.length === 0 || idx == null || idx < 0) {
      return null
    }

    let candidate = null
    for (let i = 0; i < this.rsiData.length; i++) {
      const point = this.rsiData[i]
      if (!Number.isInteger(point.chart_idx)) continue
      if (point.chart_idx > idx) break
      candidate = point
    }

    if (!candidate || !Number.isFinite(Number(candidate.value))) {
      return null
    }

    const x = this.indexToX(candidate.chart_idx)
    if (x === null) {
      return null
    }

    return {
      value: Number(candidate.value),
      x,
      chart_idx: candidate.chart_idx,
    }
  }

  getMACDValueForIndex(idx) {
    if (!Array.isArray(this.macdData) || this.macdData.length === 0 || idx == null || idx < 0) {
      return null
    }

    let candidate = null
    for (let i = 0; i < this.macdData.length; i++) {
      const point = this.macdData[i]
      if (!Number.isInteger(point.chart_idx)) continue
      if (point.chart_idx > idx) break
      candidate = point
    }

    if (!candidate) {
      return null
    }

    const dif = Number(candidate.dif)
    const dea = Number(candidate.dea)
    const macd = Number(candidate.macd)
    if (!Number.isFinite(dif) || !Number.isFinite(dea) || !Number.isFinite(macd)) {
      return null
    }

    const x = this.indexToX(candidate.chart_idx)
    if (x === null) {
      return null
    }

    return {
      dif,
      dea,
      macd,
      x,
      chart_idx: candidate.chart_idx,
    }
  }

  drawAxisLabels() {
    this.ctx.fillStyle = '#999'
    this.ctx.font = '12px Arial'
    this.ctx.textAlign = 'center'

    const { visibleCandles, startIdx } = this.getVisibleRange()

    // Draw time labels with year
    for (let i = 0; i < visibleCandles && startIdx + i < this.data.length; i += Math.ceil(visibleCandles / 5)) {
      const x = this.padding.left + (i / visibleCandles) * this.chartWidth
      const timestamp = this.data[startIdx + i].timestamp
      const date = new Date(timestamp)
      const label = date.toLocaleDateString('en-US', {
        timeZone: 'Asia/Ho_Chi_Minh',
        month: 'short',
        day: 'numeric',
        year: 'numeric'
      })
      this.ctx.fillText(label, x, this.height - this.padding.bottom + 20)
    }
  }

  setData(data) {
    this.data = data || []
    this.zoom = 1
    this.panX = 0
    this.hoveredCandleIdx = -1
    this.extrema = { peaks: [], bottoms: [], sh: [], sl: [] }
    this.fvgData = { bullish: [], bearish: [] }
    this.tradeMarkers = []
    this.signalMarkers = []
    this.trianglePatterns = []
    this.rsiData = []
    this.macdData = []
    this.emaData = {
      ema51: this.computeEMA(51),
      ema89: this.computeEMA(89),
      ema200: this.computeEMA(200),
    }
    this.rebuildTimestampIndex()
    this.cacheVersion++
    this.scheduleRender()
  }

  setExtremaData(extrema) {
    const normalizeIndices = (values) => {
      if (!Array.isArray(values)) return []
      return values
        .map((value) => Number(value))
        .filter((value) => Number.isInteger(value) && value >= 0 && value < this.data.length)
    }

    this.extrema = {
      peaks: normalizeIndices(extrema?.peaks),
      bottoms: normalizeIndices(extrema?.bottoms),
      sh: normalizeIndices(extrema?.sh),
      sl: normalizeIndices(extrema?.sl)
    }
    this.scheduleRender()
  }

  setFVGData(fvgData) {
    this.fvgData = {
      bullish: Array.isArray(fvgData?.bullish) ? fvgData.bullish : [],
      bearish: Array.isArray(fvgData?.bearish) ? fvgData.bearish : []
    }
    this.scheduleRender()
  }

  setTradeMarkers(tradeMarkers) {
    this.tradeMarkers = this.mapTradeMarkersToIndexes(tradeMarkers)
    this.scheduleRender()
  }

  setSignalMarkers(signalMarkers) {
    this.signalMarkers = this.mapSignalMarkersToIndexes(signalMarkers)
    this.scheduleRender()
  }

  setTrianglePatterns(patterns) {
    this.trianglePatterns = Array.isArray(patterns)
      ? patterns.map((pattern) => ({
          ...pattern,
          polygon: Array.isArray(pattern?.polygon) ? pattern.polygon : [],
          upper_line: pattern?.upper_line || null,
          lower_line: pattern?.lower_line || null,
        }))
      : []
    this.scheduleRender()
  }

  setRSIData(rsiData) {
    this.rsiData = Array.isArray(rsiData)
      ? rsiData.map((point) => ({
          ...point,
          chart_idx: this.findDataIndexByTime(point.timestamp),
        }))
      : []
    this.scheduleRender()
  }

  setMACDData(macdData) {
    this.macdData = Array.isArray(macdData)
      ? macdData.map((point) => ({
          ...point,
          chart_idx: this.findDataIndexByTime(point.timestamp),
        }))
      : []
    this.scheduleRender()
  }

  setTrendlinePatterns(patterns) {
    this.trendlinePatterns = Array.isArray(patterns) ? patterns : []
    this.scheduleRender()
  }

  setIndicatorVisibility({ showRSI, showMACD } = {}) {
    if (typeof showRSI === 'boolean') {
      this.showRSIPanel = showRSI
    }
    if (typeof showMACD === 'boolean') {
      this.showMACDPanel = showMACD
    }
    this.updateDimensions()
    this.cacheVersion++
    this.scheduleRender()
  }

  setPriceRange(min, max) {
    const minValue = Number(min)
    const maxValue = Number(max)
    if (!Number.isFinite(minValue) || !Number.isFinite(maxValue) || minValue >= maxValue) {
      return
    }
    this.manualPriceRange = { min: minValue, max: maxValue }
    this.cacheVersion++
    this.scheduleRender()
  }

  clearPriceRange() {
    this.manualPriceRange = null
    this.cacheVersion++
    this.scheduleRender()
  }

  resize(width, height) {
    this.canvas.width = width
    this.canvas.height = height
    this.updateDimensions()
    this.cacheVersion++
    this.scheduleRender()
  }

  // Helper: Format price with thousands separator and decimals
  formatPrice(price) {
    const num = parseFloat(price)
    return num.toLocaleString('en-US', { 
      minimumFractionDigits: 2, 
      maximumFractionDigits: 2 
    })
  }

  // Helper: Format currency for Y-axis
  formatCurrency(price) {
    const num = Math.round(price)
    if (num >= 1000000) {
      return '$' + (num / 1000000).toFixed(1) + 'M'
    } else if (num >= 1000) {
      return '$' + (num / 1000).toFixed(1) + 'K'
    }
    return '$' + num.toLocaleString()
  }
}
