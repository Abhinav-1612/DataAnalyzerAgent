const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 5 })
const dateFormat = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' })

export const number = (value) => typeof value === 'number' && Number.isFinite(value) ? format.format(value) : '—'
export const percent = (value) => typeof value === 'number' && Number.isFinite(value) ? `${number(value)}%` : '—'
export const date = (value) => value && !Number.isNaN(Date.parse(value)) ? dateFormat.format(new Date(value)) : '—'
export const label = (value) => String(value || '').replaceAll('_', ' ').replace(/^./, (first) => first.toUpperCase())
export function bytes(value) {
  if (typeof value !== 'number') return '—'
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB']
  let size = value / 1024
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1 }
  return `${size.toFixed(size >= 10 ? 0 : 1)} ${units[unit]}`
}

export function cell(value) {
  if (value == null) return '—'
  if (typeof value === 'number') return number(value)
  if (typeof value === 'boolean') return value ? 'True' : 'False'
  if (Array.isArray(value)) return value.map(cell).join(' · ')
  return typeof value === 'object' ? JSON.stringify(value) : value
}

export const analysisLink = (datasetId, conversationId, prompt) => {
  const query = new URLSearchParams()
  if (datasetId) query.set('dataset', datasetId)
  if (conversationId) query.set('conversation', conversationId)
  if (prompt) query.set('prompt', prompt)
  return `/analysis${query.size ? `?${query}` : ''}`
}
