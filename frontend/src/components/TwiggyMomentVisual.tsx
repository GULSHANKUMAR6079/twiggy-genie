import React, { useState } from 'react'
import type { ForwardOrderStage } from '../orderUi'
import {
  TWIGGY_MOMENT_ANIMATION_MS,
  TWIGGY_MOMENT_BY_STATUS,
  type MilestoneVisualState,
} from '../twiggyMoments'

export interface TwiggyMomentVisualProps {
  stage: ForwardOrderStage
  visualState: MilestoneVisualState
  isCurrent?: boolean
  size?: 'desktop' | 'mobile'
  forceFallback?: boolean
}

function MilestoneFallbackSvg({ stage, alt }: { stage: ForwardOrderStage; alt: string }) {
  const roleProps = alt ? { role: 'img' as const, 'aria-label': alt } : { 'aria-hidden': true as const }
  switch (stage) {
    case 'PLACED':
      return (
        <svg viewBox="0 0 64 64" className="h-full w-full p-1.5" {...roleProps}>
          <circle cx="32" cy="24" r="10" fill="#F6BC8C" />
          <path d="M14 20 L24 32 M50 20 L40 32" stroke="#EA580C" strokeWidth="5" strokeLinecap="round" />
          <rect x="22" y="32" width="20" height="20" rx="8" fill="#EA580C" />
          <circle cx="48" cy="14" r="3" fill="#16A34A" />
          <circle cx="16" cy="14" r="3" fill="#F59E0B" />
        </svg>
      )
    case 'ACCEPTED':
      return (
        <svg viewBox="0 0 64 64" className="h-full w-full p-1.5" {...roleProps}>
          <circle cx="30" cy="26" r="10" fill="#F6BC8C" />
          <path d="M22 17 Q30 10 38 17" fill="#FFF7ED" stroke="#DDD2C1" strokeWidth="2" />
          <path d="M40 32 L50 20" stroke="#EA580C" strokeWidth="5" strokeLinecap="round" />
          <rect x="20" y="34" width="20" height="18" rx="7" fill="#FFFDF8" stroke="#EA580C" strokeWidth="2" />
          <circle cx="30" cy="43" r="4" fill="#16A34A" />
        </svg>
      )
    case 'PREPARING':
      return (
        <svg viewBox="0 0 64 64" className="h-full w-full p-1.5" {...roleProps}>
          <path d="M24 22 C21 17 27 14 24 9 M32 20 C29 15 35 12 32 7 M40 22 C37 17 43 14 40 9" fill="none" stroke="#F59E0B" strokeWidth="2.5" strokeLinecap="round" />
          <path d="M12 32 C12 46 20 52 32 52 C44 52 52 46 52 32 Z" fill="#EA580C" />
          <ellipse cx="32" cy="32" rx="20" ry="6" fill="#FCD34D" stroke="#FFF7ED" strokeWidth="2" />
          <ellipse cx="32" cy="30" rx="6" ry="2.5" fill="#16A34A" />
        </svg>
      )
    case 'OUT_FOR_DELIVERY':
      return (
        <svg viewBox="0 0 64 64" className="h-full w-full p-1.5" {...roleProps}>
          <rect x="10" y="24" width="14" height="14" rx="3" fill="#16A34A" />
          <path d="M16 44 L48 44 L44 30 L34 30 L30 38 L16 38 Z" fill="#EA580C" />
          <circle cx="20" cy="48" r="6" fill="#292524" />
          <circle cx="46" cy="48" r="6" fill="#292524" />
          <circle cx="36" cy="20" r="6" fill="#F6BC8C" />
        </svg>
      )
    case 'DELIVERED':
    default:
      return (
        <svg viewBox="0 0 64 64" className="h-full w-full p-1.5" {...roleProps}>
          <circle cx="32" cy="24" r="10" fill="#F6BC8C" />
          <path d="M42 32 L52 20" stroke="#EA580C" strokeWidth="5" strokeLinecap="round" />
          <rect x="22" y="32" width="20" height="20" rx="8" fill="#EA580C" />
          <rect x="10" y="38" width="12" height="14" rx="2.5" fill="#E5B97C" />
          <circle cx="16" cy="45" r="4" fill="#16A34A" />
        </svg>
      )
  }
}

function MomentAnimationAccent({ stage }: { stage: ForwardOrderStage }) {
  if (stage === 'PREPARING') {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 84 84"
        className="twiggy-moment-steam-burst pointer-events-none absolute inset-0 h-full w-full"
      >
        <path
          d="M32 34 C29 27 35 23 32 16 M42 31 C39 24 45 20 42 12 M52 34 C49 27 55 23 52 16"
          fill="none"
          stroke="#F59E0B"
          strokeWidth="2.4"
          strokeLinecap="round"
          opacity="0.7"
        />
      </svg>
    )
  }
  if (stage === 'OUT_FOR_DELIVERY') {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 84 84"
        className="twiggy-moment-speed-burst pointer-events-none absolute inset-0 h-full w-full"
      >
        <line x1="6" y1="36" x2="18" y2="36" stroke="#F59E0B" strokeWidth="2.2" strokeLinecap="round" />
        <line x1="4" y1="45" x2="15" y2="45" stroke="#16A34A" strokeWidth="2" strokeLinecap="round" />
      </svg>
    )
  }
  if (stage === 'PLACED' || stage === 'DELIVERED') {
    return (
      <span
        aria-hidden="true"
        className={`twiggy-moment-celebrate-ring pointer-events-none absolute inset-1 rounded-2xl border-2 ${
          stage === 'DELIVERED' ? 'border-emerald-400/80' : 'border-saffron-500/75'
        }`}
      />
    )
  }
  return null
}

export const TwiggyMomentVisual = React.memo(function TwiggyMomentVisual({
  stage,
  visualState,
  isCurrent = false,
  size = 'desktop',
  forceFallback = false,
}: TwiggyMomentVisualProps) {
  const [imgFailed, setImgFailed] = useState(false)
  const moment = TWIGGY_MOMENT_BY_STATUS[stage]
  const isAnimating = visualState === 'animating'
  const isUpcoming = visualState === 'upcoming'
  const showFallback = forceFallback || imgFailed

  const dimensionClasses =
    size === 'mobile'
      ? 'h-12 w-12 rounded-xl'
      : 'h-[72px] w-[72px] md:h-[84px] md:w-[84px] rounded-2xl'
  const imgPixels = size === 'mobile' ? 48 : 84

  const frameStyleClasses = isUpcoming
    ? 'bg-stone-100/75 ring-1 ring-stone-200/70 opacity-30 grayscale'
    : isCurrent || isAnimating
      ? moment.accentTone === 'emerald'
        ? 'bg-[#FBF9F5] ring-2 ring-emerald-300/90 shadow-sm opacity-100'
        : 'bg-[#FBF9F5] ring-2 ring-orange-300/90 shadow-sm opacity-100'
      : 'bg-[#FBF9F5] ring-1 ring-emerald-200/80 opacity-100'

  return (
    <div
      data-testid={size === 'mobile' ? `twiggy-moment-mobile-${stage}` : `twiggy-moment-${stage}`}
      data-moment-state={visualState}
      data-moment-src={moment.imageSrc}
      data-moment-duration-ms={isAnimating ? String(TWIGGY_MOMENT_ANIMATION_MS) : '0'}
      aria-hidden={isUpcoming ? true : undefined}
      className={`relative flex shrink-0 items-center justify-center overflow-visible transition-opacity duration-300 ${dimensionClasses} ${frameStyleClasses}`}
    >
      {isAnimating && <MomentAnimationAccent stage={stage} />}
      <div
        className={`flex h-full w-full items-center justify-center p-0.5 ${
          isAnimating ? moment.animationClass : ''
        }`}
      >
        {showFallback ? (
          <div data-testid={`twiggy-moment-fallback-${stage}`} className="h-full w-full">
            <MilestoneFallbackSvg stage={stage} alt={isUpcoming ? '' : moment.alt} />
          </div>
        ) : (
          <img
            src={moment.imageSrc}
            alt={isUpcoming ? '' : moment.alt}
            width={imgPixels}
            height={imgPixels}
            loading="lazy"
            decoding="async"
            draggable={false}
            onError={() => setImgFailed(true)}
            className="h-full w-full select-none object-contain"
          />
        )}
      </div>
    </div>
  )
})
