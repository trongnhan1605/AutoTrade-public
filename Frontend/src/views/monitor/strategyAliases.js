export const STRATEGY_ALIAS_STORAGE_KEY = 'autotrade.liveStrategyAliases.v1'

export function loadStrategyAliases() {
  try {
    const raw = window.localStorage.getItem(STRATEGY_ALIAS_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : {}
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export function buildDefaultStrategyLabel(strategy, index) {
  const raw = String(strategy?.display_name || strategy?.strategy_name || strategy?.strategy_key || '').toUpperCase()
  const side = raw.includes('SELL') ? 'SELL' : raw.includes('BUY') ? 'BUY' : `Preset ${String(index + 1).padStart(2, '0')}`
  const ratio = Number(strategy?.base_ratio)
  const ratioLabel = Number.isFinite(ratio) && ratio > 0 ? ` ${(ratio * 100).toFixed(1)}` : ''
  const filterLabel = raw.includes('GAP') ? ' Gap Filter' : ''
  return raw.includes('SHSL') ? `SHSL 1H ${side}${ratioLabel}${filterLabel}` : (strategy?.display_name || side)
}
