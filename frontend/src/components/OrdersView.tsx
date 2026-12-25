import React, { useEffect, useRef, useState } from 'react'
import { CheckCircle2, Clock, Radio, RefreshCw, XCircle } from 'lucide-react'
import { api, ApiError, subscribeOrderTracking } from '../api'
import type { Order } from '../types'
import { formatRupees } from './DietBadge'

const STEPS: Order['status'][] = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']

interface Props {
  token: string
  orders: Order[]
  onRefresh: () => Promise<void>
}

export function OrdersView({ token, orders, onRefresh }: Props) {
  const [liveOrderId, setLiveOrderId] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => abortRef.current?.abort()
  }, [])

  const toggleLiveStream = (orderId: string) => {
    if (liveOrderId === orderId) {
      abortRef.current?.abort()
      setLiveOrderId(null)
      return
    }
    abortRef.current?.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setLiveOrderId(orderId)
    subscribeOrderTracking(
      token,
      orderId,
      () => {
        onRefresh()
      },
      ctrl.signal,
    ).finally(() => {
      setLiveOrderId((curr) => (curr === orderId ? null : curr))
    })
  }

  const handleCancel = async (orderId: string) => {
    setError(null)
    setBusyId(orderId)
    try {
      await api.cancelOrder(token, orderId, 'Cancelled from Genie web UI')
      await onRefresh()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to cancel order')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-stone-200 bg-white px-6 py-4">
        <div>
          <h1 className="text-lg font-extrabold text-stone-900">Your Orders</h1>
          <p className="text-xs text-stone-500">
            Deterministic simulated lifecycle (PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED)
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {error && (
          <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
            {error}
          </div>
        )}

        {orders.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-12 text-center text-sm text-stone-500">
            You haven&apos;t placed any orders yet. Ask Genie to put together a meal!
          </div>
        ) : (
          <div className="space-y-4">
            {orders.map((order) => {
              const isCancelled = order.status === 'CANCELLED'
              const currentIdx = STEPS.indexOf(order.status)
              const isLive = liveOrderId === order.id

              return (
                <div key={order.id} className="rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <h3 className="text-sm font-extrabold text-stone-900">{order.restaurant_name}</h3>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                            isCancelled
                              ? 'bg-rose-100 text-rose-800'
                              : order.status === 'DELIVERED'
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-saffron-100 text-saffron-800'
                          }`}
                        >
                          {order.status.replace(/_/g, ' ')}
                        </span>
                      </div>
                      <p className="mt-0.5 font-mono text-[11px] text-stone-400">
                        Order {order.id} • Placed {new Date(order.placed_at).toLocaleString()}
                      </p>
                    </div>

                    <div className="flex items-center gap-2">
                      {!isCancelled && order.status !== 'DELIVERED' && (
                        <button
                          type="button"
                          onClick={() => toggleLiveStream(order.id)}
                          className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                            isLive
                              ? 'bg-emerald-600 text-white'
                              : 'border border-stone-200 text-stone-700 hover:bg-stone-50'
                          }`}
                        >
                          <Radio className={`h-3.5 w-3.5 ${isLive ? 'animate-pulse' : ''}`} />
                          {isLive ? 'Live SSE Active' : 'Track Live (SSE)'}
                        </button>
                      )}
                      {order.can_cancel && (
                        <button
                          type="button"
                          disabled={busyId === order.id}
                          onClick={() => handleCancel(order.id)}
                          className="inline-flex items-center gap-1 rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          {busyId === order.id ? 'Cancelling…' : 'Cancel'}
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Lifecycle Stepper */}
                  {!isCancelled && (
                    <div className="mt-4 grid grid-cols-5 gap-1.5">
                      {STEPS.map((st, idx) => {
                        const done = idx <= currentIdx
                        return (
                          <div key={st} className="space-y-1">
                            <div className={`h-1.5 rounded-full ${done ? 'bg-saffron-600' : 'bg-stone-200'}`} />
                            <p
                              className={`text-[10px] font-semibold ${
                                done ? 'text-stone-900' : 'text-stone-400'
                              }`}
                            >
                              {st.replace(/_/g, ' ')}
                            </p>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {/* Items */}
                  <div className="mt-4 rounded-xl bg-stone-50 p-3 text-xs">
                    <div className="space-y-1">
                      {order.items.map((item) => (
                        <div key={item.id} className="flex justify-between">
                          <span className="text-stone-700">
                            {item.dish_name} × {item.quantity}
                          </span>
                          <span className="font-semibold text-stone-900">{formatRupees(item.line_total)}</span>
                        </div>
                      ))}
                    </div>
                    <div className="mt-2 flex items-center justify-between border-t border-stone-200 pt-2 font-bold text-stone-900">
                      <span className="inline-flex items-center gap-1 font-normal text-stone-500">
                        <Clock className="h-3.5 w-3.5" /> Est. {order.eta_minutes}m
                      </span>
                      <span>Total: {formatRupees(order.total_amount)}</span>
                    </div>
                  </div>

                  {/* Events */}
                  <div className="mt-3 space-y-1 text-[11px] text-stone-500">
                    {order.events.map((ev, i) => (
                      <div key={i} className="flex items-center gap-2">
                        <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                        <span className="font-semibold text-stone-700">{ev.to_status}</span>
                        <span>— {ev.note || 'Status updated'}</span>
                        <span className="ml-auto font-mono text-[10px] text-stone-400">
                          {new Date(ev.occurred_at).toLocaleTimeString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
