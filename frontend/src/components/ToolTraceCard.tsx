import React, { useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, ShieldAlert, Wrench } from 'lucide-react'
import type { ToolTrace } from '../types'

interface Props {
  traces: ToolTrace[]
  defaultOpen?: boolean
}

export function ToolTraceCard({ traces, defaultOpen = true }: Props) {
  const [open, setOpen] = useState(defaultOpen)
  if (!traces.length) return null

  const pendingCount = traces.filter((t) => t.status === 'pending').length
  const errorCount = traces.filter((t) => t.status === 'error').length
  const totalMs = traces.reduce((acc, t) => acc + (t.duration_ms || 0), 0)

  return (
    <div className="mb-3 rounded-xl border border-stone-200/90 bg-white/90 text-xs shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between px-3 py-2 text-left hover:bg-stone-50 rounded-xl transition-colors"
      >
        <div className="flex items-center gap-2 font-semibold text-stone-700">
          <Wrench className="h-3.5 w-3.5 text-saffron-600" />
          <span>
            MCP Tool Execution ({traces.length} {traces.length === 1 ? 'call' : 'calls'})
          </span>
          {pendingCount > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
              <Loader2 className="h-3 w-3 animate-spin" /> Running
            </span>
          )}
          {pendingCount === 0 && errorCount > 0 && (
            <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700">
              {errorCount} blocked/error
            </span>
          )}
          {pendingCount === 0 && errorCount === 0 && (
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
              Verified • {Math.round(totalMs)}ms
            </span>
          )}
        </div>
        {open ? <ChevronDown className="h-4 w-4 text-stone-400" /> : <ChevronRight className="h-4 w-4 text-stone-400" />}
      </button>

      {open && (
        <div className="divide-y divide-stone-100 border-t border-stone-100 px-3 py-1.5">
          {traces.map((step) => (
            <div key={step.step_id} className="flex items-start gap-2.5 py-2">
              <div className="mt-0.5 shrink-0">
                {step.status === 'pending' && <Loader2 className="h-4 w-4 animate-spin text-saffron-600" />}
                {step.status === 'success' && <CheckCircle2 className="h-4 w-4 text-emerald-600" />}
                {step.status === 'error' && <ShieldAlert className="h-4 w-4 text-rose-600" />}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-stone-800">{step.label}</span>
                  <code className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[11px] text-stone-600">
                    {step.tool_name}
                  </code>
                  {step.duration_ms !== null && (
                    <span className="text-[11px] text-stone-400">{Math.round(step.duration_ms)}ms</span>
                  )}
                  {step.error_code && (
                    <span className="rounded bg-rose-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-rose-700">
                      {step.error_code}
                    </span>
                  )}
                </div>
                {step.summary && (
                  <p className={`mt-0.5 ${step.status === 'error' ? 'text-rose-700' : 'text-stone-600'}`}>
                    {step.summary}
                  </p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
