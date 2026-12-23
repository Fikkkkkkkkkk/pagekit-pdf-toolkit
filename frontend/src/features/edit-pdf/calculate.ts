import type { Field } from './types'

type Actions = Map<string, string[]> | null | undefined
const strings = (text: string) => [...text.matchAll(/"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g)].map(([, double, single]) => (double ?? single).replace(/\\(.)/g, '$1'))

/** What a form says a field is the total of, and how its number is shown. Only the ready-made calculations of PDF forms are followed: the scripts of a PDF are never run. */
export function calculationOf(actions: Actions): Pick<Field, 'sum' | 'format' | 'scripted'> {
  const sum = /^\s*AFSimple_Calculate\s*\(\s*["'](SUM|AVG|PRD|MIN|MAX)["']\s*,\s*([\s\S]*?)\)\s*;?\s*$/.exec(actions?.get('Calculate')?.[0] ?? '')
  const format = /AFNumber_Format\s*\(\s*(\d+)\s*,\s*(\d)\s*,\s*(\d)\s*,\s*\d+\s*,\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*,\s*(true|false)/.exec(actions?.get('Format')?.[0] ?? '')
  return {
    ...(sum && { sum: { how: sum[1] as 'SUM', of: (/^["']/.test(sum[2]) ? strings(sum[2]).flatMap(names => names.split(',')) : strings(sum[2])).map(name => name.trim()).filter(Boolean) } }),
    ...(format && { format: { decimals: Math.min(10, Number(format[1])), style: Number(format[2]), negative: Number(format[3]), currency: strings(format[4])[0].replace(/u([\da-f]{4})/gi, (_, code) => String.fromCharCode(parseInt(code, 16))), before: format[5] === 'true' } }),
    ...(!sum && actions?.get('Calculate')?.some(script => script.trim()) && { scripted: true }),
  }
}

/** A number as people type it: 1,234.5 or, in a form that writes it so, 1.234,5. */
export function numberOf(value: string | boolean, field?: Field): number | null {
  if (typeof value === 'boolean') return null
  const comma = field?.format && (field.format.style === 2 || field.format.style === 3), text = value.replace(/[^\d.,()-]/g, ''), negative = /^\(.*\)$|^-/.test(text)
  // The PDF itself writes 1234.5, whatever it shows.
  const digits = text.replace(/[()-]/g, ''), plain = comma && !/^\d+\.(\d{1,2}|\d{4,})$/.test(digits) ? digits.replace(/\./g, '').replace(',', '.') : digits.replace(/,/g, '')
  return /^(\d+\.?\d*|\.\d+)$/.test(plain) ? Number(plain) * (negative ? -1 : 1) : null
}

/** How a field shows its number. */
export function shownNumber(value: string, field: Field): string {
  const number = numberOf(value, field), { format } = field
  if (!format || number === null) return value
  const [whole, part] = Math.abs(number).toFixed(format.decimals).split('.'), comma = format.style === 2 || format.style === 3
  const grouped = [',', '', '.', '', '\u2019'][format.style] ? whole.replace(/\B(?=(\d{3})+$)/g, [',', '', '.', '', '\u2019'][format.style]) : whole
  const text = grouped + (part ? (comma ? ',' : '.') + part : ''), money = format.before ? format.currency + text : text + format.currency
  return number < 0 ? format.negative >= 2 ? `(${money})` : `-${money}` : money
}

/** The new values of the fields that are totals of others, by name. */
export function totals(fields: Field[], valueOf: (field: Field) => string | boolean): Map<string, string> {
  const found = new Map<string, string>(), summed = fields.filter(field => field.sum)
  for (let round = 0; round < Math.min(summed.length, 20) + 1; round++) {  // A total can count other totals.
    let changed = false
    for (const field of summed) {
      const { how, of } = field.sum!, names = new Set<string>()
      const values = of.flatMap(name => fields.filter(other => other.name === name || other.name.startsWith(`${name}.`))).filter(({ name }) => !names.has(name) && names.add(name)).map(other => numberOf(found.get(other.name) ?? valueOf(other), other) ?? 0)
      const sum = values.reduce((a, b) => a + b, 0)
      const result = !values.length ? 0 : how === 'SUM' ? sum : how === 'AVG' ? sum / values.length : how === 'PRD' ? values.reduce((a, b) => a * b, 1) : how === 'MIN' ? Math.min(...values) : Math.max(...values)
      const plain = String(Math.round(result * 1e6) / 1e6), text = field.format?.style === 2 || field.format?.style === 3 ? plain.replace('.', ',') : plain
      if (found.get(field.name) !== text) { found.set(field.name, text); changed = true }
    }
    if (!changed) break
  }
  return found
}
