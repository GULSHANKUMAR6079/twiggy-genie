import type {
  Address,
  AgentTurnResult,
  AuthResponse,
  Cart,
  ConversationDetail,
  ConversationSummary,
  DietType,
  MenuResponse,
  Order,
  OrderPreview,
  OrderTrack,
  RestaurantSummary,
  ToolTrace,
  UserPreference,
  UserProfile,
} from './types'

const API_BASE = (import.meta.env?.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') || ''

export function getApiBase(): string {
  return API_BASE
}

export class ApiError extends Error {
  code: string
  status: number
  details?: Record<string, unknown>

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

async function request<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {},
): Promise<T> {
  const { token, headers, ...rest } = options
  const mergedHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(headers as Record<string, string> | undefined),
  }
  if (token) {
    mergedHeaders.Authorization = `Bearer ${token}`
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...rest, headers: mergedHeaders })
  if (resp.status === 204) {
    return undefined as T
  }
  const text = await resp.text()
  let parsed: unknown = null
  try {
    parsed = text ? JSON.parse(text) : null
  } catch {
    parsed = null
  }
  if (!resp.ok) {
    const errObj = (parsed as { error?: { code?: string; message?: string; details?: Record<string, unknown> }; detail?: string })?.error
    const detail = (parsed as { detail?: unknown })?.detail
    throw new ApiError(
      resp.status,
      errObj?.code || `HTTP_${resp.status}`,
      errObj?.message || (typeof detail === 'string' ? detail : `Request failed (${resp.status})`),
      errObj?.details,
    )
  }
  return parsed as T
}

export const api = {
  // Auth
  signup: (payload: {
    email: string
    password: string
    full_name: string
    diet: DietType
    allergens: string[]
    city: string
    budget?: number | null
  }) => request<AuthResponse>('/api/auth/signup', { method: 'POST', body: JSON.stringify(payload) }),

  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),

  createEvalToken: (payload: {
    diet: DietType
    allergens: string[]
    city: string
    budget?: number | null
  }) => request<{ token: string }>('/api/eval/token', { method: 'POST', body: JSON.stringify(payload) }),

  logout: (token: string) => request<void>('/api/auth/logout', { method: 'POST', token }),

  getMe: (token: string) => request<UserProfile>('/api/users/me', { token }),

  updateMe: (
    token: string,
    payload: {
      full_name?: string
      diet?: DietType
      allergens?: string[]
      default_budget?: number | null
      clear_budget?: boolean
      city?: string
    },
  ) => request<UserProfile>('/api/users/me', { method: 'PATCH', token, body: JSON.stringify(payload) }),

  addAddress: (token: string, payload: { label: string; line1: string; city: string; is_default?: boolean }) =>
    request<Address>('/api/users/me/addresses', { method: 'POST', token, body: JSON.stringify(payload) }),

  upsertPreference: (token: string, payload: { key: string; value: string }) =>
    request<UserPreference>('/api/users/me/preferences', { method: 'PUT', token, body: JSON.stringify(payload) }),

  // Restaurants
  searchRestaurants: (
    token: string,
    params: {
      city?: string
      cuisine?: string
      veg_only?: boolean
      jain_only?: boolean
      max_price?: number
      min_rating?: number
      open_only?: boolean
      query?: string
      limit?: number
    },
  ) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
    })
    return request<RestaurantSummary[]>(`/api/restaurants?${qs.toString()}`, { token })
  },

  getMenu: (token: string, restaurantId: string) =>
    request<MenuResponse>(`/api/restaurants/${restaurantId}/menu`, { token }),

  // Cart
  getCart: (token: string) => request<Cart>('/api/cart', { token }),

  addCartItem: (token: string, dish_id: string, quantity = 1) =>
    request<Cart>('/api/cart/items', { method: 'POST', token, body: JSON.stringify({ dish_id, quantity }) }),

  updateCartItem: (token: string, itemId: string, quantity: number) =>
    request<Cart>(`/api/cart/items/${itemId}`, { method: 'PATCH', token, body: JSON.stringify({ quantity }) }),

  deleteCartItem: (token: string, itemId: string) =>
    request<Cart>(`/api/cart/items/${itemId}`, { method: 'DELETE', token }),

  clearCart: (token: string) => request<Cart>('/api/cart', { method: 'DELETE', token }),

  // Orders
  listOrders: (token: string) => request<Order[]>('/api/orders', { token }),

  previewOrder: (token: string) => request<OrderPreview>('/api/orders/preview', { method: 'POST', token }),

  placeOrder: (token: string, confirmation_id: string, high_value_confirmed = false) =>
    request<Order>('/api/orders/place', {
      method: 'POST',
      token,
      body: JSON.stringify({ confirmation_id, high_value_confirmed }),
    }),

  trackOrder: (token: string, orderId: string) =>
    request<OrderTrack>(`/api/orders/${encodeURIComponent(orderId)}/track`, { token }),

  cancelOrder: (token: string, orderId: string, reason?: string) =>
    request<Order>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
      token,
      body: JSON.stringify({ reason }),
    }),

  // Chat
  listConversations: (token: string) => request<ConversationSummary[]>('/api/chat/conversations', { token }),

  createConversation: (token: string, title?: string) =>
    request<ConversationDetail>('/api/chat/conversations', {
      method: 'POST',
      token,
      body: JSON.stringify({ title }),
    }),

  getConversation: (token: string, conversationId: string) =>
    request<ConversationDetail>(`/api/chat/conversations/${conversationId}`, { token }),
}

export interface StreamHandlers {
  onMeta?: (data: { conversation_id: string; user_message_id: string }) => void
  onToolStart?: (data: { step_id: string; tool_name: string; label: string; arguments: Record<string, unknown> }) => void
  onToolEnd?: (data: ToolTrace) => void
  onCartUpdate?: (cart: Cart) => void
  onPreview?: (preview: OrderPreview) => void
  onOrderPlaced?: (order: Order) => void
  onToken?: (delta: string) => void
  onDone?: (payload: AgentTurnResult) => void
  onError?: (err: { code: string; message: string }) => void
}

export async function streamChatMessage(
  token: string,
  conversationId: string,
  content: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(`${API_BASE}/api/chat/conversations/${conversationId}/messages/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({ content }),
    signal,
  })

  if (!resp.ok || !resp.body) {
    const text = await resp.text().catch(() => '')
    let msg = `Stream failed (${resp.status})`
    let code = `HTTP_${resp.status}`
    try {
      const parsed = JSON.parse(text)
      if (parsed?.error?.message) msg = parsed.error.message
      if (parsed?.error?.code) code = parsed.error.code
    } catch {
      /* ignore */
    }
    handlers.onError?.({ code, message: msg })
    return
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/)
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }
    if (!dataLines.length) return
    const rawData = dataLines.join('\n')
    let parsed: unknown
    try {
      parsed = JSON.parse(rawData)
    } catch {
      return
    }
    switch (eventName) {
      case 'meta':
        handlers.onMeta?.(parsed as { conversation_id: string; user_message_id: string })
        break
      case 'tool_start':
        handlers.onToolStart?.(
          parsed as { step_id: string; tool_name: string; label: string; arguments: Record<string, unknown> },
        )
        break
      case 'tool_end':
        handlers.onToolEnd?.(parsed as ToolTrace)
        break
      case 'cart_update':
        handlers.onCartUpdate?.(parsed as Cart)
        break
      case 'preview':
        handlers.onPreview?.(parsed as OrderPreview)
        break
      case 'order_placed':
        handlers.onOrderPlaced?.(parsed as Order)
        break
      case 'token':
        handlers.onToken?.((parsed as { delta?: string }).delta || '')
        break
      case 'done':
        handlers.onDone?.(parsed as AgentTurnResult)
        break
      case 'error': {
        const err = (parsed as { error?: { code?: string; message?: string } }).error
        handlers.onError?.({
          code: err?.code || 'STREAM_ERROR',
          message: err?.message || 'An unexpected streaming error occurred.',
        })
        break
      }
    }
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split(/\r?\n\r?\n/)
    buffer = blocks.pop() || ''
    for (const block of blocks) {
      if (block.trim()) dispatchBlock(block)
    }
  }
  if (buffer.trim()) dispatchBlock(buffer)
}

export interface OrderTrackingStreamCallbacks {
  onOpen?: () => void
  onError?: (err: unknown) => void
  onComplete?: () => void
}

export async function subscribeOrderTracking(
  token: string,
  orderRef: string,
  onUpdate: (track: OrderTrack) => void,
  signal: AbortSignal,
  callbacks?: OrderTrackingStreamCallbacks,
): Promise<void> {
  try {
    const resp = await fetch(`${API_BASE}/api/orders/${encodeURIComponent(orderRef)}/track/stream`, {
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'text/event-stream',
      },
      signal,
    })
    if (!resp.ok || !resp.body) {
      callbacks?.onError?.(new Error(`Unable to connect (${resp.status})`))
      return
    }
    callbacks?.onOpen?.()
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop() || ''
      for (const block of blocks) {
        const dataLine = block
          .split(/\r?\n/)
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).trim())
          .join('\n')
        if (!dataLine) continue
        try {
          onUpdate(JSON.parse(dataLine) as OrderTrack)
        } catch {
          /* ignore malformed frame */
        }
      }
    }
    callbacks?.onComplete?.()
  } catch (err) {
    if ((err as Error)?.name === 'AbortError' || signal.aborted) {
      return
    }
    callbacks?.onError?.(err)
  }
}
