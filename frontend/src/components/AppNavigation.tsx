import React from 'react'
import {
  Compass,
  LogOut,
  Menu,
  MessageSquare,
  Package,
  Plus,
  ShoppingCart,
  User as UserIcon,
  UtensilsCrossed,
  X,
} from 'lucide-react'
import type { Cart, ConversationSummary, UserProfile } from '../types'

export type NavTab = 'chat' | 'discover' | 'cart' | 'orders' | 'profile'

export interface PrimaryNavItem {
  id: NavTab
  label: string
}

export const PRIMARY_NAV_ITEMS: readonly PrimaryNavItem[] = [
  { id: 'chat', label: 'Genie Assistant' },
  { id: 'discover', label: 'Discover Restaurants' },
  { id: 'cart', label: 'Cart' },
  { id: 'orders', label: 'Orders' },
  { id: 'profile', label: 'Profile & Preferences' },
] as const

const VALID_NAV_TABS = new Set<string>(PRIMARY_NAV_ITEMS.map((item) => item.id))

export function parseNavTabFromHash(hash?: string): NavTab {
  if (!hash) return 'chat'
  const cleaned = hash.replace(/^#\/?/, '').trim().toLowerCase()
  return VALID_NAV_TABS.has(cleaned) ? (cleaned as NavTab) : 'chat'
}

export function getNavTabTitle(tab: NavTab): string {
  switch (tab) {
    case 'chat':
      return 'Genie Assistant'
    case 'discover':
      return 'Discover Restaurants'
    case 'cart':
      return 'Cart'
    case 'orders':
      return 'Orders'
    case 'profile':
      return 'Profile & Preferences'
  }
}

interface NavListProps {
  activeTab: NavTab
  cartCount: number
  ordersCount: number
  idPrefix: 'sidebar' | 'mobile-drawer'
  onSelectTab: (tab: NavTab) => void
}

function PrimaryNavList({
  activeTab,
  cartCount,
  ordersCount,
  idPrefix,
  onSelectTab,
}: NavListProps) {
  const renderIcon = (id: NavTab) => {
    switch (id) {
      case 'chat':
        return <MessageSquare className="h-4 w-4 shrink-0" aria-hidden="true" />
      case 'discover':
        return <Compass className="h-4 w-4 shrink-0" aria-hidden="true" />
      case 'cart':
        return <ShoppingCart className="h-4 w-4 shrink-0" aria-hidden="true" />
      case 'orders':
        return <Package className="h-4 w-4 shrink-0" aria-hidden="true" />
      case 'profile':
        return <UserIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
    }
  }

  return (
    <nav aria-label="Primary navigation" className="space-y-0.5 px-2 text-xs font-semibold">
      {PRIMARY_NAV_ITEMS.map((item) => {
        const isActive = activeTab === item.id
        const displayLabel = item.id === 'orders' ? `Orders (${ordersCount})` : item.label

        return (
          <button
            key={item.id}
            type="button"
            data-testid={`${idPrefix}-nav-${item.id}`}
            aria-current={isActive ? 'page' : undefined}
            aria-label={
              item.id === 'cart'
                ? `Cart (${cartCount} ${cartCount === 1 ? 'item' : 'items'})`
                : displayLabel
            }
            onClick={() => onSelectTab(item.id)}
            className={`flex w-full items-center justify-between gap-2 rounded-xl px-3 py-2 text-left transition ${
              isActive
                ? 'bg-saffron-50 text-saffron-700'
                : 'text-stone-600 hover:bg-stone-50 hover:text-stone-900'
            }`}
          >
            <span className="flex min-w-0 items-center gap-2.5">
              {renderIcon(item.id)}
              <span className="truncate">{displayLabel}</span>
            </span>
            {item.id === 'cart' && (
              <span
                data-testid={`${idPrefix}-cart-badge`}
                className={`rounded-full px-2 py-0.5 text-[11px] font-bold tabular-nums ${
                  cartCount > 0
                    ? 'bg-saffron-600 text-white'
                    : 'bg-stone-100 text-stone-500'
                }`}
              >
                {cartCount}
              </span>
            )}
          </button>
        )
      })}
    </nav>
  )
}

export interface SidebarSharedProps {
  user: UserProfile
  activeTab: NavTab
  cart: Cart | null
  ordersCount: number
  conversations: ConversationSummary[]
  activeConvId: string | null
  onSelectTab: (tab: NavTab) => void
  onNewChat: () => void
  onOpenConversation: (convId: string) => void
  onLogout: () => void
}

export function DesktopSidebar({
  user,
  activeTab,
  cart,
  ordersCount,
  conversations,
  activeConvId,
  onSelectTab,
  onNewChat,
  onOpenConversation,
  onLogout,
}: SidebarSharedProps) {
  const cartCount = cart?.item_count ?? 0

  return (
    <aside
      data-testid="desktop-sidebar"
      className="hidden w-64 shrink-0 flex-col border-r border-stone-200 bg-white lg:flex"
    >
      <div className="flex items-center gap-2.5 border-b border-stone-200 px-4 py-3.5">
        <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-saffron-600 text-white">
          <UtensilsCrossed className="h-4 w-4" aria-hidden="true" />
        </div>
        <div>
          <p className="text-sm font-extrabold leading-tight text-stone-900">Twiggy Genie</p>
          <p className="text-[10px] font-medium text-stone-400">MCP Commerce Platform</p>
        </div>
      </div>

      <div className="p-3">
        <button
          type="button"
          onClick={onNewChat}
          className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-saffron-600 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700"
        >
          <Plus className="h-4 w-4" aria-hidden="true" /> New Order Chat
        </button>
      </div>

      <PrimaryNavList
        activeTab={activeTab}
        cartCount={cartCount}
        ordersCount={ordersCount}
        idPrefix="sidebar"
        onSelectTab={onSelectTab}
      />

      <div className="mt-4 flex-1 overflow-y-auto border-t border-stone-100 px-2 pt-3">
        <p className="px-3 pb-1.5 text-[10px] font-bold uppercase tracking-wider text-stone-400">
          Recent Conversations
        </p>
        <div className="space-y-0.5">
          {conversations.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => onOpenConversation(c.id)}
              className={`w-full truncate rounded-lg px-3 py-1.5 text-left text-xs transition ${
                activeConvId === c.id && activeTab === 'chat'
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
            onClick={onLogout}
            title="Sign out"
            aria-label="Sign out"
            className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100 hover:text-rose-600"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>
    </aside>
  )
}

export interface MobileHeaderProps {
  activeTab: NavTab
  cart: Cart | null
  isMenuOpen: boolean
  onOpenMenu: () => void
  onSelectCart: () => void
}

export function MobileHeader({
  activeTab,
  cart,
  isMenuOpen,
  onOpenMenu,
  onSelectCart,
}: MobileHeaderProps) {
  const cartCount = cart?.item_count ?? 0

  return (
    <header
      data-testid="mobile-header"
      className="flex items-center justify-between border-b border-stone-200 bg-white px-3 py-2.5 lg:hidden"
    >
      <div className="flex min-w-0 items-center gap-2">
        <button
          type="button"
          data-testid="mobile-menu-button"
          aria-label="Open navigation menu"
          aria-expanded={isMenuOpen}
          onClick={onOpenMenu}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-stone-200 text-stone-700 transition hover:bg-stone-50"
        >
          <Menu className="h-4 w-4" aria-hidden="true" />
        </button>
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-saffron-600 text-white">
          <UtensilsCrossed className="h-3.5 w-3.5" aria-hidden="true" />
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-extrabold leading-tight text-stone-900">Twiggy Genie</p>
          <p className="truncate text-[10px] font-medium text-stone-400">{getNavTabTitle(activeTab)}</p>
        </div>
      </div>

      <button
        type="button"
        data-testid="mobile-cart-button"
        aria-label={`Cart (${cartCount} ${cartCount === 1 ? 'item' : 'items'})`}
        aria-current={activeTab === 'cart' ? 'page' : undefined}
        onClick={onSelectCart}
        className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-bold transition ${
          cartCount > 0 || activeTab === 'cart'
            ? 'bg-saffron-600 text-white hover:bg-saffron-700'
            : 'border border-stone-200 bg-stone-50 text-stone-700 hover:bg-stone-100'
        }`}
      >
        <ShoppingCart className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Cart</span>
        <span
          data-testid="mobile-header-cart-badge"
          className={`rounded-full px-1.5 py-0.5 text-[11px] font-extrabold leading-none tabular-nums ${
            cartCount > 0 || activeTab === 'cart'
              ? 'bg-white text-saffron-700'
              : 'bg-stone-200 text-stone-700'
          }`}
        >
          {cartCount}
        </span>
      </button>
    </header>
  )
}

export interface MobileNavDrawerProps extends SidebarSharedProps {
  isOpen: boolean
  onClose: () => void
}

export function MobileNavDrawer({
  isOpen,
  onClose,
  user,
  activeTab,
  cart,
  ordersCount,
  conversations,
  activeConvId,
  onSelectTab,
  onNewChat,
  onOpenConversation,
  onLogout,
}: MobileNavDrawerProps) {
  if (!isOpen) return null
  const cartCount = cart?.item_count ?? 0

  return (
    <div
      data-testid="mobile-nav-drawer-backdrop"
      className="fixed inset-0 z-50 flex bg-black/40 lg:hidden"
      onClick={onClose}
    >
      <aside
        data-testid="mobile-nav-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="Navigation menu"
        className="flex h-full w-72 max-w-[85vw] flex-col bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-stone-200 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-saffron-600 text-white">
              <UtensilsCrossed className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm font-extrabold leading-tight text-stone-900">Twiggy Genie</p>
              <p className="text-[10px] font-medium text-stone-400">MCP Commerce Platform</p>
            </div>
          </div>
          <button
            type="button"
            data-testid="close-mobile-nav-button"
            aria-label="Close navigation menu"
            onClick={onClose}
            className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100 hover:text-stone-700"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="p-3">
          <button
            type="button"
            onClick={() => {
              onNewChat()
              onClose()
            }}
            className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-saffron-600 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700"
          >
            <Plus className="h-4 w-4" aria-hidden="true" /> New Order Chat
          </button>
        </div>

        <PrimaryNavList
          activeTab={activeTab}
          cartCount={cartCount}
          ordersCount={ordersCount}
          idPrefix="mobile-drawer"
          onSelectTab={(nextTab) => {
            onSelectTab(nextTab)
            onClose()
          }}
        />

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
                  onOpenConversation(c.id)
                  onClose()
                }}
                className={`w-full truncate rounded-lg px-3 py-1.5 text-left text-xs transition ${
                  activeConvId === c.id && activeTab === 'chat'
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
              onClick={() => {
                onClose()
                onLogout()
              }}
              title="Sign out"
              aria-label="Sign out"
              className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100 hover:text-rose-600"
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </aside>
    </div>
  )
}
