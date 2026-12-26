import React, { useEffect, useRef, useState } from 'react'
import { Send, ShoppingBag, Sparkles, Square, UtensilsCrossed } from 'lucide-react'
import { getCartBadgeInfo } from '../cartUi'
import { getPreviewCardStatus } from '../previewSync'
import type { Cart, ChatMessage, OrderPreview, ToolTrace, UserProfile } from '../types'
import { formatRupees } from './DietBadge'
import { OrderPreviewCard } from './OrderPreviewCard'
import { ToolTraceCard } from './ToolTraceCard'

const EXAMPLE_PROMPTS = [
  "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.",
  'Get me a light Jain lunch.',
  'Chicken biryani for two.',
  'Thoda teekha aur ₹300 ke andar kuch order karo.',
]

interface Props {
  user: UserProfile
  cart: Cart | null
  isCartOpen: boolean
  messages: ChatMessage[]
  streamingText: string
  liveTraces: ToolTrace[]
  livePreview: OrderPreview | null
  isStreaming: boolean
  streamError: string | null
  placedByConfirmation: Record<string, string>
  placedOrderNumberByConfirmation?: Record<string, string>
  invalidatedByConfirmation: Record<string, string>
  onSend: (text: string) => Promise<void>
  onStopStream: () => void
  onToggleCart: () => void
  onConfirmPlace: (confirmationId: string, highValueConfirmed: boolean) => Promise<void>
}

export function ChatView({
  user,
  cart,
  isCartOpen,
  messages,
  streamingText,
  liveTraces,
  livePreview,
  isStreaming,
  streamError,
  placedByConfirmation,
  placedOrderNumberByConfirmation = {},
  invalidatedByConfirmation,
  onSend,
  onStopStream,
  onToggleCart,
  onConfirmPlace,
}: Props) {
  const [input, setInput] = useState('')
  const bottomRef = useRef<HTMLDivElement | null>(null)
  const cartBadge = getCartBadgeInfo(cart)

  const latestPreviewConfirmationId =
    livePreview?.confirmation_id ??
    [...messages].reverse().find((m) => m.preview)?.preview?.confirmation_id ??
    null

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: isStreaming ? 'auto' : 'smooth' })
  }, [messages.length, streamingText, liveTraces.length, livePreview, isStreaming])

  const submit = async (text: string) => {
    const trimmed = text.trim()
    if (!trimmed || isStreaming) return
    setInput('')
    await onSend(trimmed)
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#FAF9F6]">
      {/* Profile strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 bg-white px-5 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-stone-900">Twiggy Genie</span>
          <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-semibold capitalize text-emerald-800">
            {user.diet}
          </span>
          <span className="rounded-full bg-stone-100 px-2 py-0.5 font-medium text-stone-600">{user.city}</span>
          {user.default_budget && (
            <span className="rounded-full bg-stone-100 px-2 py-0.5 font-medium text-stone-600">
              Budget ₹{user.default_budget}
            </span>
          )}
          {user.allergens.map((a) => (
            <span key={a} className="rounded-full bg-rose-50 px-2 py-0.5 font-semibold text-rose-700">
              No {a.replace('_', ' ')}
            </span>
          ))}
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden text-[11px] text-stone-400 sm:inline">Powered by live MCP tools</span>
          <button
            type="button"
            data-testid="chat-cart-button"
            aria-label={cartBadge.ariaLabel}
            aria-expanded={isCartOpen}
            onClick={onToggleCart}
            className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-bold shadow-sm transition ${
              cartBadge.hasItems
                ? 'bg-saffron-600 text-white hover:bg-saffron-700'
                : isCartOpen
                  ? 'border border-saffron-300 bg-saffron-50 text-saffron-800'
                  : 'border border-stone-200 bg-stone-50 text-stone-700 hover:border-saffron-300 hover:bg-saffron-50/60'
            }`}
          >
            <ShoppingBag className="h-3.5 w-3.5" />
            <span>Cart</span>
            <span
              data-testid="chat-cart-count"
              className={`rounded-full px-1.5 py-0.5 text-[11px] font-extrabold leading-none ${
                cartBadge.hasItems
                  ? 'bg-white text-saffron-700'
                  : 'bg-stone-200 text-stone-700'
              }`}
            >
              {cartBadge.itemCount}
            </span>
            {cartBadge.totalAmount && (
              <span
                data-testid="chat-cart-total"
                className="border-l border-white/30 pl-1.5 text-[11px] font-semibold"
              >
                {formatRupees(cartBadge.totalAmount)}
              </span>
            )}
          </button>
        </div>
      </div>

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {messages.length === 0 && !isStreaming ? (
            <div className="py-10 text-center">
              <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-saffron-600 text-white shadow-sm">
                <UtensilsCrossed className="h-7 w-7" />
              </div>
              <h2 className="text-xl font-extrabold text-stone-900">What are you craving today?</h2>
              <p className="mx-auto mt-1.5 max-w-md text-sm text-stone-500">
                Tell Genie your cravings, budget, spice level, or ETA. Every search, dietary check, cart update, and order confirmation executes live MCP tools.
              </p>

              <div className="mt-6 grid grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
                {EXAMPLE_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => submit(prompt)}
                    className="group rounded-2xl border border-stone-200 bg-white p-3.5 text-xs font-medium text-stone-700 shadow-sm transition hover:border-saffron-400 hover:bg-saffron-50/40"
                  >
                    <div className="mb-1 flex items-center gap-1.5 font-bold text-saffron-700">
                      <Sparkles className="h-3.5 w-3.5" /> Try asking
                    </div>
                    <p className="leading-relaxed text-stone-700 group-hover:text-stone-900">{prompt}</p>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <>
              {messages.map((msg) => (
                <div key={msg.id} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  {msg.role === 'user' ? (
                    <div className="max-w-[82%] rounded-2xl rounded-br-md bg-stone-900 px-4 py-3 text-sm text-white shadow-sm">
                      {msg.content}
                    </div>
                  ) : (
                    <div className="w-full max-w-[92%]">
                      {msg.tool_traces && msg.tool_traces.length > 0 && (
                        <ToolTraceCard traces={msg.tool_traces} defaultOpen={false} />
                      )}
                      {msg.preview && (() => {
                        const status = getPreviewCardStatus(msg.preview, {
                          placedByConfirmation,
                          invalidatedByConfirmation,
                          cart,
                          latestPreviewConfirmationId,
                        })
                        return (
                          <OrderPreviewCard
                            preview={msg.preview}
                            onConfirmPlace={onConfirmPlace}
                            placedOrderId={status.kind === 'placed' ? status.orderId : null}
                            placedOrderNumber={
                              status.kind === 'placed'
                                ? placedOrderNumberByConfirmation[msg.preview.confirmation_id] ?? null
                                : null
                            }
                            invalidReason={
                              status.kind === 'invalidated' ||
                              status.kind === 'expired' ||
                              status.kind === 'superseded'
                                ? status.reason
                                : null
                            }
                            disabled={isStreaming}
                          />
                        )
                      })()}
                      <div className="whitespace-pre-wrap rounded-2xl rounded-tl-md border border-stone-200 bg-white px-4 py-3.5 text-sm leading-relaxed text-stone-800 shadow-sm">
                        {msg.content}
                      </div>
                    </div>
                  )}
                </div>
              ))}

              {isStreaming && (
                <div className="flex justify-start">
                  <div className="w-full max-w-[92%]">
                    {liveTraces.length > 0 && <ToolTraceCard traces={liveTraces} defaultOpen={true} />}
                    {livePreview && (
                      <OrderPreviewCard
                        preview={livePreview}
                        onConfirmPlace={onConfirmPlace}
                        placedOrderId={placedByConfirmation[livePreview.confirmation_id]}
                        placedOrderNumber={placedOrderNumberByConfirmation[livePreview.confirmation_id] ?? null}
                        disabled={true}
                      />
                    )}
                    <div className="whitespace-pre-wrap rounded-2xl rounded-tl-md border border-stone-200 bg-white px-4 py-3.5 text-sm leading-relaxed text-stone-800 shadow-sm">
                      {streamingText || (
                        <span className="text-stone-400">Genie is running MCP tools and verifying options…</span>
                      )}
                      <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-saffron-600 align-middle" />
                    </div>
                  </div>
                </div>
              )}
            </>
          )}

          {streamError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
              {streamError}
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input Composer */}
      <div className="border-t border-stone-200 bg-white px-4 py-3 sm:px-6">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit(input)
          }}
          className="mx-auto flex max-w-3xl items-center gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={isStreaming}
            placeholder="Ask Genie: 'Order something spicy under ₹300', 'Make it two', 'Actually make it Jain'…"
            className="flex-1 rounded-xl border border-stone-200 bg-stone-50 px-4 py-3 text-sm focus:border-saffron-500 focus:bg-white focus:outline-none disabled:opacity-60"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={onStopStream}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-3 text-xs font-bold text-white hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5 fill-white" /> Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-saffron-600 px-4 py-3 text-xs font-bold text-white shadow-sm hover:bg-saffron-700 disabled:opacity-50"
            >
              <Send className="h-4 w-4" /> Send
            </button>
          )}
        </form>
      </div>
    </div>
  )
}
