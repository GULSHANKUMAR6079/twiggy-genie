import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, streamChatMessage } from './api'
import {
  canOptimisticallyAddDish,
  CartMutationCoordinator,
  createSnapshotFromCartItem,
  createSnapshotFromDish,
  normalizeDishId,
  OPTIMISTIC_ITEM_PREFIX,
  type OptimisticDishSnapshot,
} from './cartOptimistic'
import { getInitialCartOpen } from './cartUi'
import {
  appendOrReplaceAssistantMessage,
  needsOrdersRefreshFromTraces,
  reconcileUserMessageId,
  upsertConversationSummaryFromTurn,
  upsertOrderInList,
} from './chatSync'
import {
  DesktopSidebar,
  MobileHeader,
  MobileNavDrawer,
  parseNavTabFromHash,
  type NavTab,
} from './components/AppNavigation'
import { AuthView } from './components/AuthView'
import { CartPanel } from './components/CartPanel'
import { ChatView } from './components/ChatView'
import { DiscoverView } from './components/DiscoverView'
import { OrdersView } from './components/OrdersView'
import { ProfileView } from './components/ProfileView'
import {
  applyOrderPlaceFailure,
  applyOrderPlaced,
  mergeOrderNumbersFromOrders,
  mergePlacedFromOrders,
  resolvePlacedConfirmationId,
} from './previewSync'
import type {
  AgentTurnResult,
  Cart,
  ChatMessage,
  ConversationSummary,
  Dish,
  MenuResponse,
  Order,
  OrderPreview,
  ToolTrace,
  UserProfile,
} from './types'

const TOKEN_STORAGE_KEY = 'twiggy_genie_bearer_token'

export function App() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_STORAGE_KEY))
  const [user, setUser] = useState<UserProfile | null>(null)
  const [authChecking, setAuthChecking] = useState<boolean>(() => Boolean(sessionStorage.getItem(TOKEN_STORAGE_KEY)))

  const [tab, setTab] = useState<NavTab>(() =>
    parseNavTabFromHash(typeof window !== 'undefined' ? window.location.hash : undefined),
  )
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false)
  const [isCartOpen, setIsCartOpen] = useState<boolean>(() =>
    getInitialCartOpen(typeof window !== 'undefined' ? window.innerWidth : undefined),
  )

  const [cart, setCart] = useState<Cart | null>(null)
  const [isCartSyncing, setIsCartSyncing] = useState(false)
  const [orders, setOrders] = useState<Order[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeConvId, setActiveConvId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [activePreview, setActivePreview] = useState<OrderPreview | null>(null)
  const [placedByConfirmation, setPlacedByConfirmation] = useState<Record<string, string>>({})
  const [placedOrderNumberByConfirmation, setPlacedOrderNumberByConfirmation] = useState<Record<string, string>>({})
  const [invalidatedByConfirmation, setInvalidatedByConfirmation] = useState<Record<string, string>>({})
  const inFlightConfirmationsRef = useRef<Set<string>>(new Set())
  const tokenRef = useRef<string | null>(token)
  tokenRef.current = token

  const cartCoordinatorRef = useRef<CartMutationCoordinator | null>(null)
  if (!cartCoordinatorRef.current) {
    cartCoordinatorRef.current = new CartMutationCoordinator(
      {
        addCartItem: (dishId, quantity) => {
          const tok = tokenRef.current
          if (!tok) return Promise.reject(new Error('Not authenticated'))
          return api.addCartItem(tok, dishId, quantity)
        },
        updateCartItem: (itemId, quantity) => {
          const tok = tokenRef.current
          if (!tok) return Promise.reject(new Error('Not authenticated'))
          return api.updateCartItem(tok, itemId, quantity)
        },
        deleteCartItem: (itemId) => {
          const tok = tokenRef.current
          if (!tok) return Promise.reject(new Error('Not authenticated'))
          return api.deleteCartItem(tok, itemId)
        },
        clearCart: () => {
          const tok = tokenRef.current
          if (!tok) return Promise.reject(new Error('Not authenticated'))
          return api.clearCart(tok)
        },
      },
      (displayCart, pending) => {
        setCart(displayCart)
        setIsCartSyncing(pending)
      },
    )
  }

  // Live streaming state
  const [isStreaming, setIsStreaming] = useState(false)
  const [streamingText, setStreamingText] = useState('')
  const [liveTraces, setLiveTraces] = useState<ToolTrace[]>([])
  const [livePreview, setLivePreview] = useState<OrderPreview | null>(null)
  const [streamError, setStreamError] = useState<string | null>(null)
  const streamAbortRef = useRef<AbortController | null>(null)

  const refreshCart = useCallback(async (tok: string, opts: { force?: boolean } = {}) => {
    const c = await api.getCart(tok)
    cartCoordinatorRef.current?.syncFromServer(c, opts)
  }, [])

  const refreshOrders = useCallback(async (tok: string) => {
    const list = await api.listOrders(tok)
    setOrders(list)
    setPlacedByConfirmation((prev) => mergePlacedFromOrders(prev, list))
    setPlacedOrderNumberByConfirmation((prev) => mergeOrderNumbersFromOrders(prev, list))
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
        tokenRef.current = tok
        setToken(tok)
        sessionStorage.setItem(TOKEN_STORAGE_KEY, tok)
        const [, , convs] = await Promise.all([
          refreshCart(tok, { force: true }),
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

  const navigateTab = useCallback((nextTab: NavTab) => {
    setTab(nextTab)
    setIsMobileNavOpen(false)
    if (typeof window !== 'undefined') {
      const nextUrl =
        nextTab === 'chat'
          ? `${window.location.pathname}${window.location.search}`
          : `${window.location.pathname}${window.location.search}#${nextTab}`
      window.history.replaceState(null, '', nextUrl)
    }
  }, [])

  useEffect(() => {
    const onHashChange = () => {
      setTab(parseNavTabFromHash(window.location.hash))
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  // When shrinking from wide desktop (>= 1280px) to mobile/laptop (< 1280px),
  // collapse the desktop-docked cart panel so it does not cover the narrow viewport.
  const prevWidthRef = useRef<number>(typeof window !== 'undefined' ? window.innerWidth : 0)
  useEffect(() => {
    const onResize = () => {
      const nextWidth = window.innerWidth
      if (prevWidthRef.current >= 1280 && nextWidth < 1280) {
        setIsCartOpen(false)
      }
      prevWidthRef.current = nextWidth
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  useEffect(() => {
    if (!isCartOpen && !isMobileNavOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (isMobileNavOpen) {
        setIsMobileNavOpen(false)
        return
      }
      if (isCartOpen && window.innerWidth < 1280) {
        setIsCartOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isCartOpen, isMobileNavOpen])

  const handleLogout = async () => {
    if (token) {
      await api.logout(token).catch(() => {})
    }
    sessionStorage.removeItem(TOKEN_STORAGE_KEY)
    tokenRef.current = null
    setToken(null)
    setUser(null)
    cartCoordinatorRef.current?.reset()
    setOrders([])
    setConversations([])
    setMessages([])
    setActiveConvId(null)
    setActivePreview(null)
    setPlacedByConfirmation({})
    setPlacedOrderNumberByConfirmation({})
    setInvalidatedByConfirmation({})
    inFlightConfirmationsRef.current.clear()
    navigateTab('chat')
  }

  const handleNewChat = async () => {
    if (!token) return
    const created = await api.createConversation(token)
    setActiveConvId(created.id)
    setMessages([])
    setStreamError(null)
    navigateTab('chat')
    await refreshConversations(token)
  }

  const handleSendMessage = async (text: string) => {
    if (!token) return
    setStreamError(null)

    // Render optimistic user message immediately BEFORE creating a conversation
    // so the user sees instant (<16 ms) feedback even on the very first turn.
    const tempUserId = `temp_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
    const tempUserMsg: ChatMessage = {
      id: tempUserId,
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

    let convId = activeConvId
    let createdAtIso: string | undefined
    const ctrl = new AbortController()
    streamAbortRef.current = ctrl
    const turnToolTraces: ToolTrace[] = []
    let doneResult: AgentTurnResult | null = null
    let sawStreamError = false

    try {
      if (!convId) {
        const created = await api.createConversation(token, text.slice(0, 72))
        convId = created.id
        createdAtIso = created.created_at
        setActiveConvId(convId)
        setConversations((prev) =>
          upsertConversationSummaryFromTurn(prev, {
            id: created.id,
            userMessage: created.title,
            createdAt: created.created_at,
            updatedAt: created.updated_at,
            messageDelta: 0,
          }),
        )
      }

      await streamChatMessage(
        token,
        convId,
        text,
        {
          onMeta: (meta) => {
            setMessages((prev) => reconcileUserMessageId(prev, tempUserId, meta.user_message_id))
          },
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
            cartCoordinatorRef.current?.syncFromServer(c)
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
              if (o.order_number) {
                setPlacedOrderNumberByConfirmation((prev) =>
                  prev[consumedCid] === o.order_number ? prev : { ...prev, [consumedCid]: o.order_number },
                )
              }
              setInvalidatedByConfirmation((prev) => {
                if (!(consumedCid in prev)) return prev
                const next = { ...prev }
                delete next[consumedCid]
                return next
              })
            }
            setOrders((prev) => upsertOrderInList(prev, o))
            setActivePreview(null)
            setLivePreview(null)
          },
          onToken: (delta) => {
            setStreamingText((prev) => prev + delta)
          },
          onDone: (result) => {
            doneResult = result
          },
          onError: (err) => {
            sawStreamError = true
            setStreamError(`[${err.code}] ${err.message}`)
          },
        },
        ctrl.signal,
      )

      // Hydrate canonical conversation, sidebar, cart, preview, and order directly from
      // the SSE `done` payload — eliminating the four redundant post-stream REST reloads.
      if (doneResult) {
        const resolved: AgentTurnResult = doneResult
        setMessages((prev) => appendOrReplaceAssistantMessage(prev, resolved.assistant_message))
        setConversations((prev) =>
          upsertConversationSummaryFromTurn(prev, {
            id: resolved.conversation_id || convId!,
            userMessage: text,
            createdAt: createdAtIso,
            updatedAt: resolved.assistant_message.created_at,
            messageDelta: 2,
          }),
        )
        if (resolved.cart) {
          cartCoordinatorRef.current?.syncFromServer(resolved.cart, {
            force: Boolean(resolved.order),
          })
          if (!resolved.preview) {
            setActivePreview((prev) =>
              prev && prev.cart_version === resolved.cart!.version ? prev : null,
            )
          }
        }
        if (resolved.preview) {
          setActivePreview(resolved.preview)
        }
        if (resolved.order) {
          const placedOrder = resolved.order
          setOrders((prev) => upsertOrderInList(prev, placedOrder))
          const consumedCid = resolvePlacedConfirmationId(placedOrder, resolved.tool_traces)
          if (consumedCid && placedOrder.id) {
            setPlacedByConfirmation((prev) =>
              prev[consumedCid] === placedOrder.id ? prev : { ...prev, [consumedCid]: placedOrder.id },
            )
            if (placedOrder.order_number) {
              setPlacedOrderNumberByConfirmation((prev) =>
                prev[consumedCid] === placedOrder.order_number
                  ? prev
                  : { ...prev, [consumedCid]: placedOrder.order_number },
              )
            }
            setInvalidatedByConfirmation((prev) => {
              if (!(consumedCid in prev)) return prev
              const next = { ...prev }
              delete next[consumedCid]
              return next
            })
          }
          setActivePreview(null)
        }
        if (needsOrdersRefreshFromTraces(resolved.tool_traces)) {
          void refreshOrders(token)
        }
      } else if (convId && !sawStreamError) {
        // Fallback recovery only if stream ended abnormally without a `done` payload
        await openConversation(token, convId)
      }
    } catch (err) {
      if (!convId) {
        setMessages((prev) => prev.filter((m) => m.id !== tempUserId))
      }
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
      if (order.order_number) {
        setPlacedOrderNumberByConfirmation((prev) => ({ ...prev, [resolvedCid]: order.order_number }))
      }
      setInvalidatedByConfirmation(next.invalidated)
      setActivePreview(null)
      await Promise.all([refreshCart(token, { force: true }), refreshOrders(token)])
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
      if (errCode === 'CONFIRMATION_ALREADY_USED' && typeof errDetails?.order_number === 'string' && errDetails.order_number.trim()) {
        setPlacedOrderNumberByConfirmation((prev) => ({
          ...prev,
          [confirmationId]: (errDetails.order_number as string).trim(),
        }))
      }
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

  const handleAddDishFromMenu = async (
    dish: Dish,
    restaurant: MenuResponse['restaurant'],
  ) => {
    const coord = cartCoordinatorRef.current
    if (!token || !coord) return
    const current = coord.getDisplayCart()
    if (!canOptimisticallyAddDish(current, dish, restaurant.is_open)) {
      const updated = await coord.addDishDirect(dish.id, 1)
      setActivePreview((prev) => (prev && prev.cart_version === updated.version ? prev : null))
      return
    }
    setActivePreview(null)
    const snapshot = createSnapshotFromDish(dish, restaurant)
    await coord.setDishQuantity(snapshot, 1)
  }

  const handleUpdateCartQty = async (
    itemId: string,
    qty: number,
    dish?: Dish,
    restaurant?: MenuResponse['restaurant'],
  ) => {
    const coord = cartCoordinatorRef.current
    if (!token || !coord) return
    const current = coord.getDisplayCart()
    let snapshot: OptimisticDishSnapshot | null = null
    if (dish && restaurant) {
      snapshot = createSnapshotFromDish(dish, restaurant)
    } else if (current) {
      const found =
        current.items.find((i) => i.id === itemId) ??
        (itemId.startsWith(OPTIMISTIC_ITEM_PREFIX)
          ? current.items.find(
              (i) =>
                normalizeDishId(i.dish_id) ===
                normalizeDishId(itemId.slice(OPTIMISTIC_ITEM_PREFIX.length)),
            )
          : undefined)
      if (found) {
        snapshot = createSnapshotFromCartItem(current, found)
      }
    }
    if (!snapshot) {
      const c =
        qty <= 0
          ? await api.deleteCartItem(token, itemId)
          : await api.updateCartItem(token, itemId, qty)
      coord.syncFromServer(c)
      setActivePreview(null)
      return
    }
    setActivePreview(null)
    await coord.setDishQuantity(snapshot, qty)
  }

  const handleClearCart = async () => {
    const coord = cartCoordinatorRef.current
    if (!token || !coord) return
    setActivePreview(null)
    await coord.clearCart()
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

  const handleNavigateToDiscover = () => {
    navigateTab('discover')
    if (typeof window !== 'undefined' && window.innerWidth < 1280) {
      setIsCartOpen(false)
    }
  }

  const handleSelectConversation = (convId: string) => {
    void openConversation(token, convId)
    navigateTab('chat')
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#FAF9F6]">
      {/* Permanent Desktop Left Sidebar */}
      <DesktopSidebar
        user={user}
        activeTab={tab}
        cart={cart}
        ordersCount={orders.length}
        conversations={conversations}
        activeConvId={activeConvId}
        onSelectTab={navigateTab}
        onNewChat={handleNewChat}
        onOpenConversation={handleSelectConversation}
        onLogout={handleLogout}
      />

      {/* Mobile Navigation Drawer */}
      <MobileNavDrawer
        isOpen={isMobileNavOpen}
        onClose={() => setIsMobileNavOpen(false)}
        user={user}
        activeTab={tab}
        cart={cart}
        ordersCount={orders.length}
        conversations={conversations}
        activeConvId={activeConvId}
        onSelectTab={navigateTab}
        onNewChat={handleNewChat}
        onOpenConversation={handleSelectConversation}
        onLogout={handleLogout}
      />

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile top nav */}
        <MobileHeader
          activeTab={tab}
          cart={cart}
          isMenuOpen={isMobileNavOpen}
          onOpenMenu={() => setIsMobileNavOpen(true)}
          onSelectCart={() => navigateTab('cart')}
        />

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
              placedOrderNumberByConfirmation={placedOrderNumberByConfirmation}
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
              onAddDish={handleAddDishFromMenu}
              onUpdateCartQty={handleUpdateCartQty}
              onOpenCart={() => setIsCartOpen(true)}
            />
          )}
          {tab === 'cart' && (
            <CartPanel
              variant="page"
              cart={cart}
              syncing={isCartSyncing}
              activePreview={activePreview}
              placedByConfirmation={placedByConfirmation}
              placedOrderNumberByConfirmation={placedOrderNumberByConfirmation}
              invalidatedByConfirmation={invalidatedByConfirmation}
              onUpdateQty={handleUpdateCartQty}
              onClearCart={handleClearCart}
              onPreviewOrder={handlePreviewOrder}
              onConfirmPlace={handleConfirmPlace}
              onDiscoverRestaurants={() => navigateTab('discover')}
            />
          )}
          {tab === 'orders' && (
            <OrdersView
              token={token}
              orders={orders}
              onRefresh={() => refreshOrders(token)}
              onDiscoverRestaurants={() => navigateTab('discover')}
            />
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

      {/* Right Cart Panel (wide desktop >= 1280px, hidden on dedicated Cart page to avoid duplication) */}
      {isCartOpen && tab !== 'cart' && (
        <div className="hidden w-80 shrink-0 xl:block">
          <CartPanel
            cart={cart}
            syncing={isCartSyncing}
            activePreview={activePreview}
            placedByConfirmation={placedByConfirmation}
            placedOrderNumberByConfirmation={placedOrderNumberByConfirmation}
            invalidatedByConfirmation={invalidatedByConfirmation}
            onUpdateQty={handleUpdateCartQty}
            onClearCart={handleClearCart}
            onPreviewOrder={handlePreviewOrder}
            onConfirmPlace={handleConfirmPlace}
            onDiscoverRestaurants={handleNavigateToDiscover}
            onClose={() => setIsCartOpen(false)}
          />
        </div>
      )}

      {/* Slide-over Cart Drawer (mobile, tablet, and standard 1024-1279px laptops, hidden on dedicated Cart page) */}
      {isCartOpen && tab !== 'cart' && (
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
              syncing={isCartSyncing}
              activePreview={activePreview}
              placedByConfirmation={placedByConfirmation}
              placedOrderNumberByConfirmation={placedOrderNumberByConfirmation}
              invalidatedByConfirmation={invalidatedByConfirmation}
              onUpdateQty={handleUpdateCartQty}
              onClearCart={handleClearCart}
              onPreviewOrder={handlePreviewOrder}
              onConfirmPlace={handleConfirmPlace}
              onDiscoverRestaurants={handleNavigateToDiscover}
              onClose={() => setIsCartOpen(false)}
            />
          </div>
        </div>
      )}
    </div>
  )
}

export default App
