import React, { useState } from 'react'
import { AlertTriangle, Clock, Compass, Minus, Plus, ShoppingCart, Trash2, X } from 'lucide-react'
import { getPreviewCardStatus } from '../previewSync'
import type { Cart, OrderPreview } from '../types'
import { formatRupees, VegIndicator } from './DietBadge'
import { OrderPreviewCard } from './OrderPreviewCard'

interface Props {
  cart: Cart | null
  syncing?: boolean
  activePreview: OrderPreview | null
  placedByConfirmation?: Record<string, string>
  placedOrderNumberByConfirmation?: Record<string, string>
  invalidatedByConfirmation?: Record<string, string>
  variant?: 'panel' | 'page'
  onUpdateQty: (itemId: string, qty: number) => Promise<void>
  onClearCart: () => Promise<void>
  onPreviewOrder: () => Promise<void>
  onConfirmPlace: (confirmationId: string, highValueConfirmed: boolean) => Promise<void>
  onDiscoverRestaurants?: () => void
  onClose?: () => void
}

export function CartPanel({
  cart,
  syncing = false,
  activePreview,
  placedByConfirmation = {},
  placedOrderNumberByConfirmation = {},
  invalidatedByConfirmation = {},
  variant = 'panel',
  onUpdateQty,
  onClearCart,
  onPreviewOrder,
  onConfirmPlace,
  onDiscoverRestaurants,
  onClose,
}: Props) {
  const [previewBusy, setPreviewBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isPage = variant === 'page'

  const handleImmediateAction = async (fn: () => Promise<void>) => {
    setError(null)
    try {
      await fn()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cart action failed')
    }
  }

  const handlePreviewAction = async () => {
    setError(null)
    setPreviewBusy(true)
    try {
      await onPreviewOrder()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not preview order')
    } finally {
      setPreviewBusy(false)
    }
  }

  const RootTag = isPage ? 'section' : 'aside'

  return (
    <RootTag
      data-testid={isPage ? 'cart-view' : 'cart-panel'}
      aria-label="Your Cart"
      className={
        isPage
          ? 'flex h-full flex-col overflow-hidden bg-[#FAF9F6]'
          : 'flex h-full flex-col border-l border-stone-200 bg-white'
      }
    >
      <div
        className={
          isPage
            ? 'flex items-center justify-between border-b border-stone-200 bg-white px-6 py-4'
            : 'flex items-center justify-between border-b border-stone-200 px-4 py-3.5'
        }
      >
        <div className="flex items-center gap-2.5">
          <ShoppingCart className={`${isPage ? 'h-5 w-5' : 'h-4 w-4'} text-saffron-600`} aria-hidden="true" />
          <div>
            <div className="flex items-center gap-2">
              {isPage ? (
                <h1 className="text-lg font-extrabold text-stone-900">Your Cart</h1>
              ) : (
                <h2 className="text-sm font-bold text-stone-900">Your Cart</h2>
              )}
              {cart && cart.item_count > 0 && (
                <span
                  data-testid="cart-panel-count"
                  className="rounded-full bg-saffron-100 px-2 py-0.5 text-xs font-bold text-saffron-700"
                >
                  {cart.item_count}
                </span>
              )}
            </div>
            {isPage && (
              <p className="text-xs text-stone-500">
                Review items, adjust quantities, preview checkout, and confirm your order.
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {cart && cart.items.length > 0 && (
            <button
              type="button"
              data-testid="clear-cart-button"
              disabled={previewBusy}
              onClick={() => handleImmediateAction(onClearCart)}
              className={
                isPage
                  ? 'rounded-xl border border-stone-200 bg-white px-3 py-1.5 text-xs font-semibold text-stone-600 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50'
                  : 'text-xs font-medium text-stone-400 transition hover:text-rose-600'
              }
            >
              {isPage ? 'Clear Cart' : 'Clear'}
            </button>
          )}
          {onClose && !isPage && (
            <button
              type="button"
              data-testid="close-cart-button"
              aria-label="Close cart"
              onClick={onClose}
              className="rounded-lg p-1 text-stone-400 transition hover:bg-stone-100 hover:text-stone-700"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div className={`flex-1 overflow-y-auto ${isPage ? 'p-4 sm:p-6' : 'p-4'}`}>
        <div className={isPage ? 'mx-auto max-w-2xl' : undefined}>
          {error && (
            <div className="mb-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          {!cart || cart.items.length === 0 ? (
            <div
              data-testid="cart-empty-state"
              className={`flex flex-col items-center justify-center text-center ${
                isPage
                  ? 'rounded-2xl border border-dashed border-stone-300 bg-white px-6 py-16 shadow-sm'
                  : 'py-14'
              }`}
            >
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-100 text-stone-400">
                <ShoppingCart className="h-5 w-5" aria-hidden="true" />
              </div>
              <p className="text-sm font-semibold text-stone-700">Your cart is empty</p>
              <p className="mt-1 max-w-[240px] text-xs text-stone-400">
                Ask Genie to recommend dishes or add items from Discover Restaurants.
              </p>
              {onDiscoverRestaurants && (
                <button
                  type="button"
                  data-testid="empty-cart-discover-button"
                  onClick={onDiscoverRestaurants}
                  className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-saffron-600 px-4 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700"
                >
                  <Compass className="h-3.5 w-3.5" aria-hidden="true" />
                  Discover Restaurants
                </button>
              )}
            </div>
          ) : (
            <div
              className={
                isPage
                  ? 'space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm'
                  : 'space-y-4'
              }
            >
            <div className="rounded-xl bg-stone-50 px-3 py-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-stone-900">{cart.restaurant_name}</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    cart.restaurant_is_open ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-800'
                  }`}
                >
                  {cart.restaurant_is_open ? 'Open' : 'Closed'}
                </span>
              </div>
              {cart.eta && (
                <div className="mt-1 flex items-center gap-1 text-[11px] text-stone-500">
                  <Clock className="h-3 w-3 text-saffron-600" />
                  Est. {cart.eta.total_minutes} min (simulated ETA)
                </div>
              )}
            </div>

            <div className="divide-y divide-stone-100">
              {cart.items.map((item) => (
                <div key={item.dish_id} data-testid={`cart-item-${item.dish_id}`} className="py-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2">
                      <div className="mt-1">
                        <VegIndicator vegType={item.veg_type} />
                      </div>
                      <div>
                        <p className="text-xs font-semibold text-stone-900">{item.dish_name}</p>
                        <p className="text-[11px] text-stone-400">{formatRupees(item.unit_price)} each</p>
                      </div>
                    </div>
                    <span className="text-xs font-bold text-stone-900">{formatRupees(item.line_total)}</span>
                  </div>
                  <div className="mt-2 flex items-center justify-between">
                    <div className="inline-flex items-center rounded-lg border border-stone-200 bg-white">
                      <button
                        type="button"
                        data-testid={`cart-item-dec-${item.dish_id}`}
                        disabled={previewBusy}
                        onClick={() => handleImmediateAction(() => onUpdateQty(item.id, item.quantity - 1))}
                        className="px-2 py-1 text-stone-600 hover:bg-stone-50"
                        aria-label="Decrease quantity"
                      >
                        <Minus className="h-3 w-3" />
                      </button>
                      <span
                        data-testid={`cart-item-qty-${item.dish_id}`}
                        className="min-w-[24px] text-center text-xs font-bold tabular-nums"
                      >
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        data-testid={`cart-item-inc-${item.dish_id}`}
                        disabled={previewBusy}
                        onClick={() => handleImmediateAction(() => onUpdateQty(item.id, item.quantity + 1))}
                        className="px-2 py-1 text-stone-600 hover:bg-stone-50"
                        aria-label="Increase quantity"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    </div>
                    <button
                      type="button"
                      data-testid={`cart-item-remove-${item.dish_id}`}
                      disabled={previewBusy}
                      onClick={() => handleImmediateAction(() => onUpdateQty(item.id, 0))}
                      className="text-stone-400 hover:text-rose-600"
                      aria-label="Remove item"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {cart.warnings.length > 0 && (
              <div className="space-y-1.5">
                {cart.warnings.map((w, idx) => (
                  <div
                    key={idx}
                    className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900"
                  >
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                    <span>{w.message}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="space-y-1 border-t border-stone-200 pt-3 text-xs">
              <div className="flex justify-between text-stone-500">
                <span>Subtotal</span>
                <span>{formatRupees(cart.subtotal)}</span>
              </div>
              <div className="flex justify-between text-stone-500">
                <span>Delivery</span>
                <span>{Number(cart.delivery_fee) === 0 ? 'Free' : formatRupees(cart.delivery_fee)}</span>
              </div>
              <div data-testid="cart-total-row" className="flex justify-between pt-1 text-sm font-extrabold text-stone-900">
                <span>Total</span>
                <span>{formatRupees(cart.total_amount)}</span>
              </div>
            </div>

            {activePreview && activePreview.cart_version === cart.version ? (() => {
              const status = getPreviewCardStatus(activePreview, {
                placedByConfirmation,
                invalidatedByConfirmation,
                cart,
              })
              return (
                <OrderPreviewCard
                  preview={activePreview}
                  onConfirmPlace={onConfirmPlace}
                  placedOrderId={status.kind === 'placed' ? status.orderId : null}
                  placedOrderNumber={
                    status.kind === 'placed'
                      ? placedOrderNumberByConfirmation[activePreview.confirmation_id] ?? null
                      : null
                  }
                  invalidReason={
                    status.kind === 'invalidated' ||
                    status.kind === 'expired' ||
                    status.kind === 'superseded'
                      ? status.reason
                      : null
                  }
                />
              )
            })() : (
              <button
                type="button"
                data-testid="preview-checkout-button"
                disabled={previewBusy || syncing || !cart.restaurant_is_open}
                onClick={handlePreviewAction}
                className="w-full rounded-xl bg-stone-900 py-2.5 text-xs font-bold text-white shadow-sm transition hover:bg-stone-800 disabled:opacity-50"
              >
                {previewBusy ? 'Validating cart…' : syncing ? 'Syncing cart…' : 'Preview & Confirm Checkout'}
              </button>
            )}
            </div>
          )}
        </div>
      </div>
    </RootTag>
  )
}
