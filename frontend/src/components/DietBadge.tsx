import React from 'react'
import { Flame } from 'lucide-react'

export function VegIndicator({ vegType, size = 'sm' }: { vegType: string; size?: 'sm' | 'md' }) {
  const box = size === 'md' ? 'w-4 h-4' : 'w-3.5 h-3.5'
  const dot = size === 'md' ? 'w-2 h-2' : 'w-1.5 h-1.5'
  if (vegType === 'veg') {
    return (
      <span
        title="Vegetarian"
        className={`inline-flex ${box} shrink-0 items-center justify-center rounded-[3px] border border-emerald-600 bg-white`}
      >
        <span className={`${dot} rounded-full bg-emerald-600`} />
      </span>
    )
  }
  if (vegType === 'egg') {
    return (
      <span
        title="Contains Egg"
        className={`inline-flex ${box} shrink-0 items-center justify-center rounded-[3px] border border-amber-500 bg-white`}
      >
        <span className={`${dot} rounded-full bg-amber-500`} />
      </span>
    )
  }
  return (
    <span
      title="Non-Vegetarian"
      className={`inline-flex ${box} shrink-0 items-center justify-center rounded-[3px] border border-rose-600 bg-white`}
    >
      <span className={`${dot} rounded-full bg-rose-600`} />
    </span>
  )
}

export function JainBadge() {
  return (
    <span className="inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-600/20">
      Jain
    </span>
  )
}

export function SpiceIndicator({ level }: { level: number }) {
  if (level <= 0) {
    return <span className="text-[11px] text-stone-400">No spice</span>
  }
  return (
    <span className="inline-flex items-center gap-0.5 text-[11px] text-amber-700" title={`Spice level ${level}/5`}>
      {Array.from({ length: Math.min(level, 5) }).map((_, i) => (
        <Flame key={i} className="h-3 w-3 fill-saffron-500 text-saffron-600" />
      ))}
    </span>
  )
}

export function formatRupees(amount: string | number | null | undefined): string {
  const num = Number(amount ?? 0)
  if (Number.isNaN(num)) return '₹0'
  return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: num % 1 === 0 ? 0 : 2, maximumFractionDigits: 2 })}`
}
