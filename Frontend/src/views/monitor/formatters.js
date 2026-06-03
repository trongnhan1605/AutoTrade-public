const VIETNAM_TIMEZONE = 'Asia/Ho_Chi_Minh'
const VIETNAM_LOCALE = 'vi-VN'

function normalizeDateInput(value) {
  if (value == null || value === '') return null
  if (value instanceof Date) return value

  const text = String(value).trim()
  if (!text) return null

  const hasExplicitTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text)
  if (hasExplicitTimezone) {
    return new Date(text)
  }

  const normalized = text.includes('T') ? text : text.replace(' ', 'T')
  return new Date(`${normalized}Z`)
}

export function formatVietnamDateTime(value) {
  if (!value) return '-'
  const date = normalizeDateInput(value)
  if (Number.isNaN(date.getTime())) return '-'
  return new Intl.DateTimeFormat(VIETNAM_LOCALE, {
    timeZone: VIETNAM_TIMEZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

export function getVietnamTimezoneLabel() {
  return 'HCM'
}
