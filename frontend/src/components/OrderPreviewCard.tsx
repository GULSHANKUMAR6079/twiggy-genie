import React, { useState } from 'react'
import { AlertTriangle, CheckCircle2, Clock, MapPin, ShieldCheck } from 'lucide-react'
import { formatOrderNumber, getPublicOrderCode } from '../orderUi'
import type { OrderPreview } from '../types'
import { formatRupees, VegIndicator } from './DietBadge'

interface Props {
  preview: OrderPreview
  onConfirmPlace: (confirmationId: string, highValueConfirmed: boolean) => Promise<void>
  placedOrderId?: string | null
  placedOrderNumber?: string | null
  invalidReason?: string | null
  disabled?: boolean
}

export function OrderPreviewCard({
  preview,
  onConfirmPlace,
  placedOrderId,
  placedOrderNumber,
  invalidReason,
  disabled,
}: Props) {
  const [submitting, setSubmitting] = useState(false)
  const [highValueAck, setHighValueAck] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const expiresDate = new Date(preview.expires_at)
  const isExpired = expiresDate.getTime() < Date.now()
  const isUnusable = Boolean(invalidReason) || isExpired
  const needsSecondStep = preview.requires_high_value_reconfirm

  const handleConfirm = async () => {
    if (submitting || disabled || isUnusable || placedOrderId) return
    setLocalError(null)
    setSubmitting(true)
    try {
      await onConfirmPlace(preview.confirmation_id, needsSecondStep ? highValueAck : false)
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Could not place order')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="my-3 overflow-hidden rounded-2xl border border-saffron-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-saffron-100 bg-saffron-50/70 px-4 py-3">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-saffron-700">
            <ShieldCheck className="h-4 w-4" />
            Verified Order Preview
          </div>
          <h4 className="mt-0.5 text-sm font-bold text-stone-900">{preview.restaurant_name}</h4>
        </div>
        <span className="rounded-lg bg-white px-2 py-1 font-mono text-[11px] text-stone-500 ring-1 ring-stone-200">
          {preview.confirmation_id.slice(0, 14)}…
        </span>
      </div>

      <div className="space-y-3 p-4 text-sm">
        <div className="divide-y divide-stone-100">
          {preview.items.map((item) => (
            <div key={item.id} className="flex items-center justify-between py-2">
              <div className="flex items-center gap-2">
                <VegIndicator vegType={item.veg_type} />
                <span className="font-medium text-stone-800">{item.dish_name}</span>
                <span className="text-xs text-stone-500">× {item.quantity}</span>
              </div>
              <span className="font-semibold text-stone-800">{formatRupees(item.line_total)}</span>
            </div>
          ))}
        </div>

        <div className="space-y-1 border-t border-stone-200 pt-2.5 text-xs text-stone-600">
          <div className="flex justify-between">
            <span>Item Subtotal</span>
            <span>{formatRupees(preview.subtotal)}</span>
          </div>
          <div className="flex justify-between">
            <span>Delivery Fee</span>
            <span>{Number(preview.delivery_fee) === 0 ? 'Free' : formatRupees(preview.delivery_fee)}</span>
          </div>
          <div className="flex justify-between pt-1 text-base font-bold text-stone-900">
            <span>Total</span>
            <span>{formatRupees(preview.total_amount)}</span>
          </div>
        </div>

        <div className="flex flex-wrap gap-3 rounded-xl bg-stone-50 px-3 py-2 text-xs text-stone-600">
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3.5 w-3.5 text-saffron-600" />
            Estimated delivery: ~{preview.eta.total_minutes} min ({preview.eta.distance_km} km)
          </span>
          <span className="inline-flex items-center gap-1">
            <MapPin className="h-3.5 w-3.5 text-stone-500" />
            {preview.delivery_address.line1}, {preview.delivery_address.city}
          </span>
        </div>

        {preview.warnings.length > 0 && (
          <div className="space-y-1.5">
            {preview.warnings.map((w, idx) => (
              <div
                key={idx}
                className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <span>{w.message}</span>
              </div>
            ))}
          </div>
        )}

        {localError && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            {localError}
          </div>
        )}

        {placedOrderId ? (
          <div
            data-testid="order-placed-confirmation"
            className="flex items-center gap-2 rounded-xl bg-emerald-50 px-3 py-2.5 text-xs font-semibold text-emerald-800 ring-1 ring-emerald-200"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>
              {getPublicOrderCode(placedOrderNumber)
                ? `${formatOrderNumber(placedOrderNumber)} placed successfully`
                : 'Order placed successfully'}
            </span>
          </div>
        ) : (
          <div className="space-y-2.5 pt-1">
            {needsSecondStep && (
              <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-amber-300 bg-amber-50/70 p-2.5 text-xs text-amber-950">
                <input
                  type="checkbox"
                  checked={highValueAck}
                  onChange={(e) => setHighValueAck(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-amber-400 text-saffron-600 focus:ring-saffron-500"
                />
                <span>
                  <strong>Second confirmation required:</strong> I explicitly confirm placing this high-value order of{' '}
                  <strong>{formatRupees(preview.total_amount)}</strong> (above ₹2,000).
                </span>
              </label>
            )}

            <div className="flex items-center justify-between gap-3">
              <span className="text-[11px] text-stone-400">
                {invalidReason
                  ? invalidReason
                  : isExpired
                    ? 'Preview expired — generate a new preview'
                    : `Expires at ${expiresDate.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`}
              </span>
              <button
                type="button"
                disabled={submitting || disabled || isUnusable || (needsSecondStep && !highValueAck)}
                onClick={handleConfirm}
                className="rounded-xl bg-saffron-600 px-4 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting
                  ? 'Placing order…'
                  : needsSecondStep
                    ? 'Confirm & Place High-Value Order'
                    : 'Confirm & Place Order'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
