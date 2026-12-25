import React, { useEffect, useState } from 'react'
import { Clock, Plus, Search, ShieldAlert, Star, X } from 'lucide-react'
import { api, ApiError } from '../api'
import type { Dish, MenuResponse, RestaurantSummary, UserProfile } from '../types'
import { formatRupees, JainBadge, SpiceIndicator, VegIndicator } from './DietBadge'

const CITIES = ['', 'Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const CUISINES = ['', 'South Indian', 'North Indian', 'Biryani', 'Chinese', 'Street Food', 'Desserts', 'Healthy', 'Seafood']

interface Props {
  token: string
  user: UserProfile
  onAddDish: (dishId: string) => Promise<void>
}

export function DiscoverView({ token, user, onAddDish }: Props) {
  const [city, setCity] = useState(user.city || 'Bengaluru')
  const [cuisine, setCuisine] = useState('')
  const [query, setQuery] = useState('')
  const [openOnly, setOpenOnly] = useState(true)
  const [vegOnly, setVegOnly] = useState(user.diet === 'veg' || user.diet === 'jain')
  const [jainOnly, setJainOnly] = useState(user.diet === 'jain')
  const [maxPrice, setMaxPrice] = useState('')
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null)
  const [menuLoading, setMenuLoading] = useState(false)
  const [actionMsg, setActionMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  const fetchList = async () => {
    setLoading(true)
    try {
      const data = await api.searchRestaurants(token, {
        city: city || undefined,
        cuisine: cuisine || undefined,
        query: query.trim() || undefined,
        open_only: openOnly ? true : undefined,
        veg_only: vegOnly || undefined,
        jain_only: jainOnly || undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        limit: 40,
      })
      setRestaurants(data)
    } catch {
      setRestaurants([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchList()
  }, [city, cuisine, openOnly, vegOnly, jainOnly])

  const openMenu = async (rid: string) => {
    setMenuLoading(true)
    setActionMsg(null)
    try {
      const menu = await api.getMenu(token, rid)
      setSelectedMenu(menu)
    } finally {
      setMenuLoading(false)
    }
  }

  const handleAdd = async (dish: Dish) => {
    setActionMsg(null)
    try {
      await onAddDish(dish.id)
      setActionMsg({ type: 'ok', text: `Added ${dish.name} to your cart.` })
    } catch (err) {
      setActionMsg({
        type: 'err',
        text: err instanceof ApiError ? `[${err.code}] ${err.message}` : 'Could not add dish.',
      })
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="border-b border-stone-200 bg-white px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-extrabold text-stone-900">Discover Restaurants</h1>
            <p className="text-xs text-stone-500">
              Live seeded dataset (120 kitchens, 3,000 dishes) • Simulated Haversine delivery ETAs
            </p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              fetchList()
            }}
            className="flex items-center gap-2"
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-stone-400" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search dish or restaurant…"
                className="w-56 rounded-xl border border-stone-200 py-2 pl-9 pr-3 text-xs focus:border-saffron-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              className="rounded-xl bg-saffron-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-saffron-700"
            >
              Search
            </button>
          </form>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 font-medium text-stone-700"
          >
            {CITIES.map((c) => (
              <option key={c} value={c}>
                {c || 'All Cities'}
              </option>
            ))}
          </select>
          <select
            value={cuisine}
            onChange={(e) => setCuisine(e.target.value)}
            className="rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 font-medium text-stone-700"
          >
            {CUISINES.map((c) => (
              <option key={c} value={c}>
                {c || 'All Cuisines'}
              </option>
            ))}
          </select>
          <input
            type="number"
            min={50}
            placeholder="Max price ₹"
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
            onBlur={fetchList}
            className="w-28 rounded-lg border border-stone-200 px-2.5 py-1.5"
          />
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />
            Open only
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={vegOnly} onChange={(e) => setVegOnly(e.target.checked)} />
            Veg
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={jainOnly} onChange={(e) => setJainOnly(e.target.checked)} />
            Jain
          </label>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {loading ? (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-36 animate-pulse rounded-2xl bg-stone-200/70" />
            ))}
          </div>
        ) : restaurants.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center text-sm text-stone-500">
            No restaurants matched your filters. Try widening the city, cuisine, or price range.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {restaurants.map((r) => (
              <div
                key={r.id}
                onClick={() => openMenu(r.id)}
                className="cursor-pointer rounded-2xl border border-stone-200 bg-white p-4 shadow-sm transition hover:border-saffron-400 hover:shadow-md"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-extrabold text-stone-900">{r.name}</h3>
                      <span className="font-mono text-[10px] text-stone-400">{r.id}</span>
                    </div>
                    <p className="mt-0.5 text-xs font-medium text-stone-500">
                      {r.cuisine} • {r.city} • {'₹'.repeat(r.price_band)}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-0.5 text-xs font-bold text-white">
                      <Star className="h-3 w-3 fill-white" />
                      {r.rating}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        r.is_open ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {r.is_open ? r.open_hours : 'Closed'}
                    </span>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-stone-600">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3.5 w-3.5 text-saffron-600" />
                    {r.eta.total_minutes} min ({r.eta.distance_km} km)
                  </span>
                  <span>
                    {formatRupees(r.min_dish_price)}–{formatRupees(r.max_dish_price)}
                  </span>
                  <span className="text-emerald-700">{r.veg_dish_count} veg</span>
                  {r.jain_dish_count > 0 && <span className="text-emerald-800">{r.jain_dish_count} Jain</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Menu Modal */}
      {(selectedMenu || menuLoading) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl">
            {menuLoading || !selectedMenu ? (
              <div className="p-10 text-center text-sm text-stone-500">Loading menu…</div>
            ) : (
              <>
                <div className="flex items-start justify-between border-b border-stone-200 px-5 py-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-base font-extrabold text-stone-900">{selectedMenu.restaurant.name}</h2>
                      <span className="font-mono text-xs text-stone-400">{selectedMenu.restaurant.id}</span>
                      {!selectedMenu.restaurant.is_open && (
                        <span className="rounded-full bg-rose-100 px-2 py-0.5 text-xs font-bold text-rose-700">
                          Closed — Ordering disabled
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-xs text-stone-500">
                      {selectedMenu.restaurant.cuisine} • {selectedMenu.restaurant.city} • Est.{' '}
                      {selectedMenu.restaurant.eta.total_minutes} min (simulated)
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedMenu(null)}
                    className="rounded-lg p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-700"
                  >
                    <X className="h-5 w-5" />
                  </button>
                </div>

                {actionMsg && (
                  <div
                    className={`mx-5 mt-3 rounded-xl px-3.5 py-2 text-xs font-medium ${
                      actionMsg.type === 'ok'
                        ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                        : 'bg-rose-50 text-rose-800 border border-rose-200'
                    }`}
                  >
                    {actionMsg.text}
                  </div>
                )}

                <div className="flex-1 divide-y divide-stone-100 overflow-y-auto px-5 py-2">
                  {selectedMenu.dishes.map((dish) => (
                    <div key={dish.id} className="flex items-center justify-between gap-4 py-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <VegIndicator vegType={dish.veg_type} />
                          <span className="text-sm font-bold text-stone-900">{dish.name}</span>
                          <span className="font-mono text-[10px] text-stone-400">{dish.id}</span>
                          {dish.jain_friendly && <JainBadge />}
                          <SpiceIndicator level={dish.spice_level} />
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-stone-500">
                          <span className="font-semibold text-stone-800">{formatRupees(dish.price)}</span>
                          <span>• {dish.prep_minutes}m prep</span>
                          <span>• ★ {dish.rating}</span>
                          {dish.allergens && dish.allergens.length > 0 && (
                            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-600">
                              Allergens: {dish.allergens.join(', ')}
                            </span>
                          )}
                        </div>
                        {dish.compatible_with_profile === false && dish.incompatibility_reason && (
                          <div className="mt-1 flex items-center gap-1 text-[11px] font-medium text-rose-600">
                            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                            {dish.incompatibility_reason}
                          </div>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleAdd(dish)}
                        className={`inline-flex shrink-0 items-center gap-1 rounded-xl px-3 py-1.5 text-xs font-bold transition ${
                          dish.compatible_with_profile
                            ? 'bg-saffron-600 text-white hover:bg-saffron-700'
                            : 'border border-stone-200 bg-stone-50 text-stone-500 hover:bg-rose-50 hover:text-rose-700'
                        }`}
                      >
                        <Plus className="h-3.5 w-3.5" /> Add
                      </button>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
