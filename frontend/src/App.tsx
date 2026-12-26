import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  Compass,
  LogOut,
  MessageSquare,
  Package,
  Plus,
  ShoppingBag,
  User as UserIcon,
  UtensilsCrossed,
} from 'lucide-react'
import { api, ApiError, streamChatMessage } from './api'
import { getInitialCartOpen } from './cartUi'
import { AuthView } from './components/AuthView'
import { CartPanel } from './components/CartPanel'
import { ChatView } from './components/ChatView'
import { DiscoverView } from './components/DiscoverView'
import { OrdersView } from './components/OrdersView'
import { ProfileView } from './components/ProfileView'
import {
  applyOrderPlaceFailure,
  applyOrderPlaced,
  mergePlacedFromOrders,
  resolvePlacedConfirmationId,
} from './previewSync'
import type {
  Cart,
  ChatMessage,
  ConversationSummary,
  Order,
  OrderPreview,
  ToolTrace,
  UserProfile,
} from './types'

type NavTab = 'chat' | 'discover' | 'orders' | 'profile'

const TOKEN_STORAGE_KEY = 'twiggy_genie_bearer_token'

export function App() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_STORAGE_KEY))
  const [user, setUser] = useState<UserProfile | null>(null)
  const [authChecking, setAuthChecking] = useState<boolean>(() => Boolean(sessionStorage.getItem(TOKEN_STORAGE_KEY)))

  const [tab, setTab] = useState<NavTab>('chat')
  const [isCartOpen, setIsCartOpen] = useState<boolean>(() =>
    getInitialCartOpen(typeof window !== 'undefined' ? window.innerWidth : undefined),
  )

  const [cart, setCart] = useState<Cart | null>(null)
  const [orders, setOrders] = useState<Order[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeConvId, setActiveConvId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [activePreview, setActivePreview] = useState<OrderPreview | null>(null)
  const [placedByConfirmation, setPlacedByConfirmation] = useState<Record<string, string>>({})
  const [invalidatedByConfirmation, setInvalidatedByConfirmation] = useState<Record<string, string>>({})
  const inFlightConfirmationsRef = useRef<Set<string>>(new Set())

  // Live streaming state
  const [isStreaming, setIsStreaming] = useState(false)
  const [streamingText, setStreamingText] = useState('')
  const [liveTraces, setLiveTraces] = useState<ToolTrace[]>([])
  const [livePreview, setLivePreview] = useState<OrderPreview | null>(null)
  const [streamError, setStreamError] = useState<string | null>(null)
  const streamAbortRef = useRef<AbortController | null>(null)

  const refreshCart = useCallback(async (tok: string) => {
    const c = await api.getCart(tok)
    setCart(c)
  }, [])

  const refreshOrders = useCallback(async (tok: string) => {
    const list = await api.listOrders(tok)
    setOrders(list)
    setPlacedByConfirmation((prev) => mergePlacedFromOrders(prev, list))
  }, [])

  const refreshConversations = useCallback(async (tok: string) => {
    const list = await api.listConversations(tok)
    setConversations(list)
    return list
  }, [])

  const openConversation = useCallback(async (tok: string, convId: string) => {
    const detail = await api.getConversation(tok, convId)
    setActiveConvId(detail.id)
    setMessages(detail.messages)
    setStreamError(null)
  }, [])

  const bootstrapSession = useCallback(
    async (tok: string, knownUser?: UserProfile) => {
      try {
        const me = knownUser || (await api.getMe(tok))
        setUser(me)
        setToken(tok)
        sessionStorage.setItem(TOKEN_STORAGE_KEY, tok)
        const [, , convs] = await Promise.all([
          refreshCart(tok),
          refreshOrders(tok),
          refreshConversations(tok),
        ])
        if (convs.length > 0) {
          await openConversation(tok, convs[0].id)
        } else {
          setActiveConvId(null)
          setMessages([])
        }
      } catch {
        sessionStorage.removeItem(TOKEN_STORAGE_KEY)
        setToken(null)
        setUser(null)
      } finally {
        setAuthChecking(false)
      }
    },
    [openConversation, refreshCart, refreshConversations, refreshOrders],
  )

  useEffect(() => {
    const existing = sessionStorage.getItem(TOKEN_STORAGE_KEY)
    if (existing) {
      bootstrapSession(existing)
    } else {
      setAuthChecking(false)
    }
  }, [bootstrapSession])

  useEffect(() => {
    if (!isCartOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && window.innerWidth < 1280) {
        setIsCartOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isCartOpen])

  const handleLogout = async () => {
    if (token) {
      await api.logout(token).catch(() => {})
    }
    sessionStorage.removeItem(TOKEN_STORAGE_KEY)
    setToken(null)
    setUser(null)
    setCart(null)
    setOrders([])
    setConversations([])
    setMessages([])
    setActiveConvId(null)
    setActivePreview(null)
    setPlacedByConfirmation({})
    setInvalidatedByConfirmation({})
    inFlightConfirmationsRef.current.clear()
  }

  const handleNewChat = async () => {
    if (!token) return
    const created = await api.createConversation(token)
    setActiveConvId(created.id)
    setMessages([])
    setStreamError(null)
    setTab('chat')
    await refreshConversations(token)
  }

  const handleSendMessage = async (text: string) => {
    if (!token) return
    setStreamError(null)
    let convId = activeConvId
    if (!convId) {
      const created = await api.createConversation(token, text.slice(0, 64))
      convId = created.id
      setActiveConvId(convId)
    }

    // Optimistic user message
    const tempUserMsg: ChatMessage = {
      id: `temp_${Date.now()}`,
      role: 'user',
      content: text,
      tool_traces: [],
      preview: null,
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, tempUserMsg])
    setIsStreaming(true)
    setStreamingText('')
    setLiveTraces([])
    setLivePreview(null)

    const ctrl = new AbortController()
    streamAbortRef.current = ctrl
    const turnToolTraces: ToolTrace[] = []

    try {
      await streamChatMessage(
        token,
        convId,
        text,
        {
          onToolStart: (ev) => {
            setLiveTraces((prev) => [
              ...prev,
              {
                step_id: ev.step_id,
                tool_name: ev.tool_name,
                label: ev.label,
                arguments: ev.arguments,
                status: 'pending',
                duration_ms: null,
                summary: null,
                error_code: null,
              },
            ])
          },
          onToolEnd: (trace) => {
            const idx = turnToolTraces.findIndex((t) => t.step_id === trace.step_id)
            if (idx >= 0) {
              turnToolTraces[idx] = trace
            } else {
              turnToolTraces.push(trace)
            }
            setLiveTraces((prev) => prev.map((t) => (t.step_id === trace.step_id ? trace : t)))
          },
          onCartUpdate: (c) => {
            setCart(c)
            setActivePreview((prev) => (prev && prev.cart_version === c.version ? prev : null))
          },
          onPreview: (p) => {
            setLivePreview(p)
            setActivePreview(p)
          },
          onOrderPlaced: (o) => {
            const consumedCid = resolvePlacedConfirmationId(o, turnToolTraces)
            if (consumedCid && o.id) {
              setPlacedByConfirmation((prev) =>
                prev[consumedCid] === o.id ? prev : { ...prev, [consumedCid]: o.id },
              )
              setInvalidatedByConfirmation((prev) => {
                if (!(consumedCid in prev)) return prev
                const next = { ...prev }
                delete next[consumedCid]
                return next
              })
            }
            setActivePreview(null)
            setLivePreview(null)
            void refreshOrders(token)
            void refreshCart(token)
          },
          onToken: (delta) => {
            setStreamingText((prev) => prev + delta)
          },
          onError: (err) => {
            setStreamError(`[${err.code}] ${err.message}`)
          },
        },
        ctrl.signal,
      )
      // Reload canonical persisted conversation + sidebar list + cart
      await Promise.all([
        openConversation(token, convId),
        refreshConversations(token),
        refreshCart(token),
        refreshOrders(token),
      ])
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setStreamError(err instanceof Error ? err.message : 'Streaming connection interrupted')
      }
    } finally {
      setIsStreaming(false)
      setStreamingText('')
      setLiveTraces([])
      setLivePreview(null)
    }
  }

  const handleConfirmPlace = async (confirmationId: string, highValueConfirmed: boolean) => {
    if (!token) return
    if (inFlightConfirmationsRef.current.has(confirmationId)) {
      return
    }
    inFlightConfirmationsRef.current.add(confirmationId)
    try {
      const order = await api.placeOrder(token, confirmationId, highValueConfirmed)
      const resolvedCid = resolvePlacedConfirmationId(order) || confirmationId
      const next = applyOrderPlaced(placedByConfirmation, invalidatedByConfirmation, resolvedCid, order.id)
      setPlacedByConfirmation(next.placed)
      setInvalidatedByConfirmation(next.invalidated)
      setActivePreview(null)
      await Promise.all([refreshCart(token), refreshOrders(token)])
    } catch (err) {
      const errCode = err instanceof ApiError ? err.code : undefined
      const errMsg = err instanceof Error ? err.message : 'Could not place order'
      const errDetails = err instanceof ApiError ? err.details : undefined
      const outcome = applyOrderPlaceFailure(
        placedByConfirmation,
        invalidatedByConfirmation,
        confirmationId,
        errCode,
        errMsg,
        errDetails,
      )
      setPlacedByConfirmation(outcome.placed)
      setInvalidatedByConfirmation(outcome.invalidated)
      if (outcome.shouldClearActivePreview) {
        setActivePreview(null)
      }
      if (outcome.shouldRefreshState) {
        void Promise.all([refreshCart(token), refreshOrders(token)])
      }
      throw err
    } finally {
      inFlightConfirmationsRef.current.delete(confirmationId)
    }
  }

  const handleUpdateCartQty = async (itemId: string, qty: number) => {
    if (!token) return
    const c =
      qty <= 0
        ? await api.deleteCartItem(token, itemId)
        : await api.updateCartItem(token, itemId, qty)
    setCart(c)
    setActivePreview(null)
  }

  const handleClearCart = async () => {
    if (!token) return
    const c = await api.clearCart(token)
    setCart(c)
    setActivePreview(null)
  }

  const handlePreviewOrder = async () => {
    if (!token) return
    const prev = await api.previewOrder(token)
    setActivePreview(prev)
  }

  if (authChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAF9F6] text-sm text-stone-500">
        Restoring your Twiggy Genie session…
      </div>
    )
  }

  if (!token || !user) {
    return <AuthView onAuthenticated={(tok, u) => bootstrapSession(tok, u)} />
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#FAF9F6]">
      {/* Left Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-stone-200 bg-white lg:flex">
        <div className="flex items-center gap-2.5 border-b border-stone-200 px-4 py-3.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-saffron-600 text-white">
            <UtensilsCrossed className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-extrabold leading-tight text-stone-900">Twiggy Genie</p>
            <p className="text-[10px] font-medium text-stone-400">MCP Commerce Platform</p>
          </div>
        </div>

        <div className="p-3">
          <button
            type="button"
            onClick={handleNewChat}
            className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-saffron-600 py-2 text-xs font-bold text-white shadow-sm hover:bg-saffron-700"
          >
            <Plus className="h-4 w-4" /> New Order Chat
          </button>
        </div>

        <nav className="space-y-0.5 px-2 text-xs font-semibold">
          {(
            [
              ['chat', 'Genie Assistant', MessageSquare],
              ['discover', 'Discover Restaurants', Compass],
              ['orders', `Orders (${orders.length})`, Package],
              ['profile', 'Profile & Preferences', UserIcon],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left transition ${
                tab === id ? 'bg-saffron-50 text-saffron-700' : 'text-stone-600 hover:bg-stone-50'
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </button>
          ))}
          <button
            type="button"
            data-testid="sidebar-cart-button"
            aria-expanded={isCartOpen}
            onClick={() => setIsCartOpen((v) => !v)}
            className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-left transition ${
              isCartOpen
                ? 'bg-saffron-50 text-saffron-700'
                : 'text-stone-600 hover:bg-stone-50'
            }`}
          >
            <span className="flex items-center gap-2.5">
              <ShoppingBag className="h-4 w-4" />
              Cart
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${
                (cart?.item_count || 0) > 0
                  ? 'bg-saffron-600 text-white'
                  : 'bg-stone-100 text-stone-500'
              }`}
            >
              {cart?.item_count || 0}
            </span>
          </button>
        </nav>

        <div className="mt-4 flex-1 overflow-y-auto border-t border-stone-100 px-2 pt-3">
          <p className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-wider text-stone-400">
            Recent Conversations
          </p>
          <div className="space-y-0.5">
            {conversations.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => {
                  openConversation(token, c.id)
                  setTab('chat')
                }}
                className={`w-full truncate rounded-lg px-3 py-1.5 text-left text-xs transition ${
                  activeConvId === c.id && tab === 'chat'
                    ? 'bg-stone-100 font-bold text-stone-900'
                    : 'text-stone-500 hover:bg-stone-50'
                }`}
              >
                {c.title}
              </button>
            ))}
          </div>
        </div>

        <div className="border-t border-stone-200 p-3">
          <div className="flex items-center justify-between">
            <div className="min-w-0">
              <p className="truncate text-xs font-bold text-stone-900">{user.full_name}</p>
              <p className="truncate text-[11px] text-stone-400">
                {user.city} • {user.diet}
              </p>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sign out"
              className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100 hover:text-rose-600"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile top nav */}
        <header className="flex items-center justify-between border-b border-stone-200 bg-white px-3 py-2.5 lg:hidden">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-saffron-600 text-white">
              <UtensilsCrossed className="h-3.5 w-3.5" />
            </div>
            <span className="text-sm font-extrabold">Twiggy Genie</span>
          </div>
          <div className="flex items-center gap-1 text-xs font-semibold">
            {(['chat', 'discover', 'orders', 'profile'] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                className={`rounded-lg px-2 py-1 capitalize ${
                  tab === t ? 'bg-saffron-100 text-saffron-700' : 'text-stone-600'
                }`}
              >
                {t}
              </button>
            ))}
            <button
              type="button"
              data-testid="mobile-cart-button"
              aria-label={`Cart (${cart?.item_count || 0})`}
              aria-expanded={isCartOpen}
              onClick={() => setIsCartOpen((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg bg-saffron-600 px-2.5 py-1 text-white"
            >
              <ShoppingBag className="h-3.5 w-3.5" /> {cart?.item_count || 0}
            </button>
          </div>
        </header>

        <main className="min-h-0 flex-1">
          {tab === 'chat' && (
            <ChatView
              user={user}
              cart={cart}
              isCartOpen={isCartOpen}
              messages={messages}
              streamingText={streamingText}
              liveTraces={liveTraces}
              livePreview={livePreview}
              isStreaming={isStreaming}
              streamError={streamError}
              placedByConfirmation={placedByConfirmation}
              invalidatedByConfirmation={invalidatedByConfirmation}
              onSend={handleSendMessage}
              onStopStream={() => streamAbortRef.current?.abort()}
              onToggleCart={() => setIsCartOpen((v) => !v)}
              onConfirmPlace={handleConfirmPlace}
            />
          )}
          {tab === 'discover' && (
            <DiscoverView
              token={token}
              user={user}
              cart={cart}
              onAddDish={async (dishId) => {
                const updated = await api.addCartItem(token, dishId, 1)
                setCart(updated)
                setActivePreview(null)
              }}
              onUpdateCartQty={handleUpdateCartQty}
              onOpenCart={() => setIsCartOpen(true)}
            />
          )}
          {tab === 'orders' && (
            <OrdersView token={token} orders={orders} onRefresh={() => refreshOrders(token)} />
          )}
          {tab === 'profile' && (
            <ProfileView
              token={token}
              user={user}
              onUserUpdated={(u) => {
                setUser(u)
                refreshCart(token)
              }}
            />
          )}
        </main>
      </div>

      {/* Right Cart Panel (wide desktop >= 1280px) */}
      {isCartOpen && (
        <div className="hidden w-80 shrink-0 xl:block">
          <CartPanel
            cart={cart}
            activePreview={activePreview}
            placedByConfirmation={placedByConfirmation}
            invalidatedByConfirmation={invalidatedByConfirmation}
            onUpdateQty={handleUpdateCartQty}
            onClearCart={handleClearCart}
            onPreviewOrder={handlePreviewOrder}
            onConfirmPlace={handleConfirmPlace}
            onClose={() => setIsCartOpen(false)}
          />
        </div>
      )}

      {/* Slide-over Cart Drawer (mobile, tablet, and standard 1024-1279px laptops) */}
      {isCartOpen && (
        <div
          data-testid="cart-drawer-backdrop"
          className="fixed inset-0 z-50 flex justify-end bg-black/40 xl:hidden"
          onClick={() => setIsCartOpen(false)}
        >
          <div
            className="h-full w-80 max-w-full bg-white shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <CartPanel
              cart={cart}
              activePreview={activePreview}
              placedByConfirmation={placedByConfirmation}
              invalidatedByConfirmation={invalidatedByConfirmation}
              onUpdateQty={handleUpdateCartQty}
              onClearCart={handleClearCart}
              onPreviewOrder={handlePreviewOrder}
              onConfirmPlace={handleConfirmPlace}
              onClose={() => setIsCartOpen(false)}
            />
          </div>
        </div>
      )}
    </div>
  )
}

export default App
