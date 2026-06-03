export async function fetchMonitorJson({ url, onUnauthorized, options = {} }) {
  const mergedOptions = {
    credentials: 'include',
    ...options,
    headers: {
      ...(options.headers || {}),
    },
  }

  const res = await fetch(url, mergedOptions)
  const body = await res.json().catch(() => ({}))

  if (res.status === 401) {
    onUnauthorized?.()
    throw new Error('Vui long dang nhap lai')
  }

  if (!res.ok || body?.status === 'error') {
    throw new Error(body?.error || body?.message || `HTTP ${res.status}`)
  }

  return body.data || {}
}

export async function fetchMonitorTradeHistory({ apiUrl, onUnauthorized, accountId, botId, symbol = 'BTCUSDT', limit = 120 }) {
  const url = `${apiUrl}/api/live/order-history?symbol=${encodeURIComponent(symbol)}&limit=${encodeURIComponent(limit)}${
    accountId ? `&account_id=${encodeURIComponent(accountId)}` : ''
  }${botId ? `&bot_id=${encodeURIComponent(botId)}` : ''}`

  const data = await fetchMonitorJson({ url, onUnauthorized })
  return data.orders || []
}

export async function fetchMonitorUnmanagedOrders({ apiUrl, onUnauthorized, accountId, symbol = 'BTCUSDT', limit = 100 }) {
  const url = `${apiUrl}/api/live/unmanaged-orders?symbol=${encodeURIComponent(symbol)}&limit=${encodeURIComponent(limit)}${
    accountId ? `&account_id=${encodeURIComponent(accountId)}` : ''
  }`

  const data = await fetchMonitorJson({ url, onUnauthorized })
  return {
    orders: data.orders || [],
    errors: data.errors || [],
    source: data.source || '',
    sourceEndpoint: data.source_endpoint || '',
    fetchedAt: data.fetched_at || '',
  }
}

export async function fetchLivePerformance({ apiUrl, onUnauthorized, symbol = 'BTCUSDT', limit = 120 }) {
  return fetchMonitorJson({
    url: `${apiUrl}/api/live/performance?symbol=${encodeURIComponent(symbol)}&limit=${encodeURIComponent(limit)}`,
    onUnauthorized,
  })
}

export async function fetchMonitorAuditLogs({ apiUrl, onUnauthorized, limit = 150 }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/admin/audit-logs?limit=${limit}`,
    onUnauthorized,
  })
  return data.logs || []
}

export async function fetchMarketDataHealth({
  apiUrl,
  onUnauthorized,
  provider = 'bingx',
  symbol = 'BTCUSDT',
  interval = '15m',
  maxGapSamples = 20,
}) {
  const params = new URLSearchParams({
    provider,
    symbol,
    interval,
    max_gap_samples: String(maxGapSamples),
  })
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/market-data/health?${params.toString()}`,
    onUnauthorized,
  })
  return data.health || null
}

export async function backfillMarketDataGap({
  apiUrl,
  onUnauthorized,
  provider,
  symbol,
  interval,
  gap,
}) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/market-data/gaps/backfill`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        provider,
        symbol,
        interval,
        after: gap?.after,
        before: gap?.before,
        missing_count: gap?.missing_count,
      }),
    },
  })
  return data.result || {}
}

export async function resetLiveDashboardState({ apiUrl, onUnauthorized }) {
  return fetchMonitorJson({
    url: `${apiUrl}/api/live/admin/reset`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    },
  })
}

export async function resumeLiveBot({ apiUrl, onUnauthorized, botId }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/bots/${encodeURIComponent(botId)}/start`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    },
  })
  return data.bot || {}
}

export async function archiveLiveBot({ apiUrl, onUnauthorized, botId, archived = true }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/bots/${encodeURIComponent(botId)}/archive`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ archived }),
    },
  })
  return data.bot || {}
}

export async function fetchWorkerStatus({ apiUrl, onUnauthorized }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/worker/status`,
    onUnauthorized,
  })
  return data.worker || {}
}

export async function fetchWorkerLogs({ apiUrl, onUnauthorized, limit = 120 }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/worker/logs?limit=${encodeURIComponent(limit)}`,
    onUnauthorized,
  })
  return data.logs || { lines: [], count: 0, limit, log_path: '' }
}

export async function clearWorkerLogs({ apiUrl, onUnauthorized }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/worker/logs/clear`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    },
  })
  return data.logs || { lines: [], count: 0, limit: 120, log_path: '' }
}

export async function startWorker({ apiUrl, onUnauthorized }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/worker/start`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    },
  })
  return data.worker || {}
}

export async function stopWorker({ apiUrl, onUnauthorized }) {
  const data = await fetchMonitorJson({
    url: `${apiUrl}/api/live/worker/stop`,
    onUnauthorized,
    options: {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    },
  })
  return data.worker || {}
}
