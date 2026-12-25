import type { Cart, OrderPreview } from './types'

export const DESKTOP_DOCK_BREAKPOINT_PX = 1280

export interface CartUiState {
  cart: Cart | null
  activePreview: OrderPreview | null
  isCartOpen: boolean
}

export interface CartBadgeInfo {
  itemCount: number
  hasItems: boolean
  totalAmount: string | null
  ariaLabel: string
}

/**
 * Wide desktop (>= 1280px) starts with the docked CartPanel open;
 * smaller laptops (1024-1279px), tablets, and mobile start closed and open on demand.
 */
export function getInitialCartOpen(viewportWidth?: number): boolean {
  if (typeof viewportWidth !== 'number' || Number.isNaN(viewportWidth)) {
    return false
  }
  return viewportWidth >= DESKTOP_DOCK_BREAKPOINT_PX
}

/**
 * Derive authoritative display metadata for the visible Cart button in the chat header.
 */
export function getCartBadgeInfo(cart: Cart | null): CartBadgeInfo {
  const itemCount = cart?.item_count ?? 0
  const hasItems = itemCount > 0 && Boolean(cart?.items?.length)
  const totalAmount = hasItems && cart ? cart.total_amount : null
  const itemWord = itemCount === 1 ? 'item' : 'items'
  const ariaLabel = hasItems
    ? `Cart (${itemCount} ${itemWord}, total ₹${totalAmount})`
    : 'Cart (empty)'
  return {
    itemCount,
    hasItems,
    totalAmount,
    ariaLabel,
  }
}

export function openCart(state: CartUiState): CartUiState {
  return state.isCartOpen ? state : { ...state, isCartOpen: true }
}

export function closeCart(state: CartUiState): CartUiState {
  return state.isCartOpen ? { ...state, isCartOpen: false } : state
}

export function toggleCart(state: CartUiState): CartUiState {
  return { ...state, isCartOpen: !state.isCartOpen }
}

/**
 * Synchronize the single frontend cart state with an authoritative Cart payload
 * emitted by MCP `add_to_cart` / `view_cart` (`cart_update` SSE event) or Cart REST APIs.
 * Invalidates any active checkout preview whose cart_version no longer matches.
 */
export function syncCartUpdate(state: CartUiState, updatedCart: Cart): CartUiState {
  const keepPreview =
    state.activePreview !== null && state.activePreview.cart_version === updatedCart.version
  return {
    ...state,
    cart: updatedCart,
    activePreview: keepPreview ? state.activePreview : null,
  }
}
