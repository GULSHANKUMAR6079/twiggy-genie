import type { ForwardOrderStage, TimelineStageState } from './orderUi'

const ORDERED_FORWARD_STAGES: readonly ForwardOrderStage[] = [
  'PLACED',
  'ACCEPTED',
  'PREPARING',
  'OUT_FOR_DELIVERY',
  'DELIVERED',
] as const

export const TWIGGY_MOMENT_ANIMATION_MS = 600

export interface TwiggyMomentDefinition {
  status: ForwardOrderStage
  headline: string
  imageSrc: string
  alt: string
  animationClass: string
  accentTone: 'saffron' | 'emerald'
}

export const TWIGGY_MOMENT_BY_STATUS: Readonly<Record<ForwardOrderStage, TwiggyMomentDefinition>> = {
  PLACED: {
    status: 'PLACED',
    headline: 'Yay! Your order is confirmed!',
    imageSrc: '/moments/order-placed.svg',
    alt: 'Friendly character celebrating your confirmed order',
    animationClass: 'twiggy-moment-anim-placed',
    accentTone: 'saffron',
  },
  ACCEPTED: {
    status: 'ACCEPTED',
    headline: 'The kitchen says hello!',
    imageSrc: '/moments/order-accepted.svg',
    alt: 'Friendly character waving hello from the kitchen',
    animationClass: 'twiggy-moment-anim-accepted',
    accentTone: 'saffron',
  },
  PREPARING: {
    status: 'PREPARING',
    headline: 'Something delicious is cooking!',
    imageSrc: '/moments/order-preparing.svg',
    alt: 'Delicious steaming bowl of food being prepared',
    animationClass: 'twiggy-moment-anim-preparing',
    accentTone: 'saffron',
  },
  OUT_FOR_DELIVERY: {
    status: 'OUT_FOR_DELIVERY',
    headline: 'Your happiness is on the way!',
    imageSrc: '/moments/order-out-for-delivery.svg',
    alt: 'Delivery rider on a scooter with a food delivery bag',
    animationClass: 'twiggy-moment-anim-delivery',
    accentTone: 'saffron',
  },
  DELIVERED: {
    status: 'DELIVERED',
    headline: 'Enjoy every bite! Hope to see you again!',
    imageSrc: '/moments/order-delivered.svg',
    alt: 'Happy character smiling and waving upon delivery',
    animationClass: 'twiggy-moment-anim-delivered',
    accentTone: 'emerald',
  },
} as const

export type MilestoneVisualState = 'animating' | 'static' | 'upcoming'

export interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem?(key: string): void
}

export interface OrderMomentRecord {
  lastStatus: string
  playedStatuses: ForwardOrderStage[]
}

export interface MomentTransitionDecision {
  shouldAnimate: boolean
  animatingStage: ForwardOrderStage | null
  activeMoment: TwiggyMomentDefinition | null
}

const FORWARD_STAGE_SET = new Set<string>(ORDERED_FORWARD_STAGES)
const STORAGE_KEY = 'twiggy_moments_seen_v1'
const MAX_PERSISTED_ORDERS = 100
const CHECKOUT_PENDING_STATUS = '__CHECKOUT_PLACED__'

export function isForwardOrderStage(status: string | null | undefined): status is ForwardOrderStage {
  if (!status) return false
  return FORWARD_STAGE_SET.has(status.trim().toUpperCase())
}

export function getTwiggyMoment(status: string | null | undefined): TwiggyMomentDefinition | null {
  if (!status) return null
  const normalized = status.trim().toUpperCase()
  if (!isForwardOrderStage(normalized)) return null
  return TWIGGY_MOMENT_BY_STATUS[normalized]
}

export function getMilestoneVisualState(
  stage: ForwardOrderStage,
  stageTimelineState: TimelineStageState,
  animatingStage: ForwardOrderStage | null,
): MilestoneVisualState {
  if (animatingStage === stage) {
    return 'animating'
  }
  if (stageTimelineState === 'completed' || stageTimelineState === 'current') {
    return 'static'
  }
  return 'upcoming'
}

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

function getDefaultSessionStorage(): StorageLike | null {
  if (typeof window === 'undefined') return null
  try {
    return window.sessionStorage ?? null
  } catch {
    return null
  }
}

function stagesThrough(stage: ForwardOrderStage): ForwardOrderStage[] {
  const idx = ORDERED_FORWARD_STAGES.indexOf(stage)
  if (idx < 0) return [stage]
  return ORDERED_FORWARD_STAGES.slice(0, idx + 1)
}

/**
 * Authoritative client-side tracker for Twiggy Moments milestone transitions.
 *
 * Guarantees:
 * - Initial render / page refresh / navigation return / SSE reconnect / repeated status never replays animation.
 * - Genuine backend transition to a new forward milestone plays once for 600ms (unless reduced motion is enabled).
 * - Previous milestones stay static; cancelled or unknown statuses never trigger forward milestone animations.
 */
export class TwiggyMomentsTracker {
  private readonly records = new Map<string, OrderMomentRecord>()
  private readonly storageKey: string
  private readonly storageProvider: () => StorageLike | null
  private hydrated = false

  constructor(options?: { storage?: StorageLike | null; storageKey?: string }) {
    this.storageKey = options?.storageKey ?? STORAGE_KEY
    this.storageProvider =
      options && 'storage' in options ? () => options.storage ?? null : getDefaultSessionStorage
  }

  private ensureHydrated(): void {
    if (this.hydrated) return
    this.hydrated = true
    const storage = this.storageProvider()
    if (!storage) return
    try {
      const raw = storage.getItem(this.storageKey)
      if (!raw) return
      const parsed = JSON.parse(raw) as Record<string, Partial<OrderMomentRecord>>
      if (!parsed || typeof parsed !== 'object') return
      for (const [orderId, rec] of Object.entries(parsed)) {
        if (!orderId || !rec || typeof rec.lastStatus !== 'string') continue
        const played = Array.isArray(rec.playedStatuses)
          ? rec.playedStatuses.filter((s): s is ForwardOrderStage => isForwardOrderStage(String(s)))
          : []
        this.records.set(orderId, { lastStatus: rec.lastStatus, playedStatuses: played })
      }
    } catch {
      /* ignore corrupted or unavailable sessionStorage */
    }
  }

  private persist(): void {
    const storage = this.storageProvider()
    if (!storage) return
    try {
      // Keep insertion order bounded so sessionStorage stays tiny
      while (this.records.size > MAX_PERSISTED_ORDERS) {
        const oldestKey = this.records.keys().next().value
        if (!oldestKey) break
        this.records.delete(oldestKey)
      }
      const payload: Record<string, OrderMomentRecord> = {}
      for (const [orderId, rec] of this.records.entries()) {
        payload[orderId] = rec
      }
      storage.setItem(this.storageKey, JSON.stringify(payload))
    } catch {
      /* ignore quota or private-mode errors */
    }
  }

  /**
   * Mark a brand-new order just returned from checkout placement so its first PLACED render
   * can play the 600ms celebration once without replaying on later refreshes or returns.
   */
  markOrderJustPlaced(orderId: string): void {
    const id = (orderId || '').trim()
    if (!id) return
    this.ensureHydrated()
    if (this.records.has(id)) return
    this.records.set(id, { lastStatus: CHECKOUT_PENDING_STATUS, playedStatuses: [] })
    this.persist()
  }

  observeOrderStatus(
    orderId: string,
    rawStatus: string | null | undefined,
    options?: { reducedMotion?: boolean },
  ): MomentTransitionDecision {
    const id = (orderId || '').trim()
    const normalized = (rawStatus || '').trim().toUpperCase()
    if (!id || !normalized) {
      return { shouldAnimate: false, animatingStage: null, activeMoment: null }
    }

    this.ensureHydrated()

    if (normalized === 'CANCELLED') {
      const existing = this.records.get(id)
      this.records.set(id, {
        lastStatus: 'CANCELLED',
        playedStatuses: existing ? [...existing.playedStatuses] : [],
      })
      this.persist()
      return { shouldAnimate: false, animatingStage: null, activeMoment: null }
    }

    if (!isForwardOrderStage(normalized)) {
      return { shouldAnimate: false, animatingStage: null, activeMoment: null }
    }

    const stage: ForwardOrderStage = normalized
    const activeMoment = TWIGGY_MOMENT_BY_STATUS[stage]
    const existing = this.records.get(id)

    // First time seeing this existing order (cold load / refresh without sessionStorage):
    // Establish baseline statically without replaying historical animations.
    if (!existing) {
      this.records.set(id, {
        lastStatus: stage,
        playedStatuses: stagesThrough(stage),
      })
      this.persist()
      return { shouldAnimate: false, animatingStage: null, activeMoment }
    }

    // Repeated status (refresh, route return, SSE reconnect, component re-render)
    if (existing.lastStatus === stage) {
      return { shouldAnimate: false, animatingStage: null, activeMoment }
    }

    // Already played this stage previously (e.g. out-of-order replay)
    if (existing.playedStatuses.includes(stage)) {
      this.records.set(id, {
        lastStatus: stage,
        playedStatuses: existing.playedStatuses,
      })
      this.persist()
      return { shouldAnimate: false, animatingStage: null, activeMoment }
    }

    // Genuine transition to a newly reached forward milestone
    const mergedPlayed = Array.from(new Set<ForwardOrderStage>([...existing.playedStatuses, ...stagesThrough(stage)]))
    this.records.set(id, {
      lastStatus: stage,
      playedStatuses: mergedPlayed,
    })
    this.persist()

    if (options?.reducedMotion) {
      return { shouldAnimate: false, animatingStage: null, activeMoment }
    }

    return {
      shouldAnimate: true,
      animatingStage: stage,
      activeMoment,
    }
  }

  reset(): void {
    this.records.clear()
    this.hydrated = false
    const storage = this.storageProvider()
    try {
      storage?.removeItem?.(this.storageKey)
    } catch {
      /* ignore */
    }
  }
}

export const twiggyMomentsTracker = new TwiggyMomentsTracker()
