import React, { useState } from 'react'
import { ShieldCheck, Sparkles, UtensilsCrossed } from 'lucide-react'
import { api, ApiError } from '../api'
import type { DietType, UserProfile } from '../types'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const ALLERGENS = ['peanut', 'tree_nut', 'dairy', 'egg', 'gluten', 'shellfish', 'soy']
const DIETS: { value: DietType; label: string }[] = [
  { value: 'veg', label: 'Vegetarian' },
  { value: 'jain', label: 'Jain' },
  { value: 'eggetarian', label: 'Eggetarian' },
  { value: 'nonveg', label: 'Non-Veg' },
]

interface Props {
  onAuthenticated: (token: string, user: UserProfile) => void
}

export function AuthView({ onAuthenticated }: Props) {
  const [mode, setMode] = useState<'eval' | 'login' | 'signup'>('eval')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [city, setCity] = useState('Bengaluru')
  const [diet, setDiet] = useState<DietType>('veg')
  const [allergens, setAllergens] = useState<string[]>(['peanut'])
  const [budget, setBudget] = useState('500')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const budgetNum = budget.trim() ? Number(budget) : null
      if (mode === 'login') {
        const res = await api.login({ email, password })
        onAuthenticated(res.token, res.user)
      } else if (mode === 'signup') {
        const res = await api.signup({
          email,
          password,
          full_name: fullName || 'Twiggy Diner',
          diet,
          allergens,
          city,
          budget: budgetNum,
        })
        onAuthenticated(res.token, res.user)
      } else {
        const { token } = await api.createEvalToken({
          diet,
          allergens,
          city,
          budget: budgetNum,
        })
        const user = await api.getMe(token)
        onAuthenticated(token, user)
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Authentication failed. Is the backend running?')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#FAF9F6] px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-saffron-600 text-white shadow-sm">
            <UtensilsCrossed className="h-6 w-6" />
          </div>
          <h1 className="text-2xl font-extrabold tracking-tight text-stone-900">Twiggy Genie</h1>
          <p className="mt-1 text-sm text-stone-500">
            MCP-powered AI food ordering across 120 kitchens & 3,000 verified dishes
          </p>
        </div>

        <div className="overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm">
          <div className="grid grid-cols-3 border-b border-stone-200 bg-stone-50 text-xs font-semibold">
            {(
              [
                ['eval', 'Quick Demo'],
                ['login', 'Sign In'],
                ['signup', 'Create Account'],
              ] as const
            ).map(([tab, label]) => (
              <button
                key={tab}
                type="button"
                onClick={() => {
                  setMode(tab)
                  setError(null)
                }}
                className={`py-3 transition ${
                  mode === tab
                    ? 'border-b-2 border-saffron-600 bg-white text-saffron-700'
                    : 'text-stone-500 hover:text-stone-800'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmit} className="space-y-4 p-6">
            {mode === 'eval' && (
              <div className="rounded-xl bg-saffron-50/70 px-3.5 py-2.5 text-xs text-saffron-900">
                <div className="flex items-center gap-1.5 font-semibold">
                  <Sparkles className="h-3.5 w-3.5 text-saffron-600" />
                  Instant isolated session via <code className="font-mono">/api/eval/token</code>
                </div>
                <p className="mt-1 text-stone-600">
                  Creates a fresh per-user account and Bearer token usable in both Genie and MCP Inspector.
                </p>
              </div>
            )}

            {mode === 'signup' && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-700">Full Name</label>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Priya Sharma"
                  className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm focus:border-saffron-500 focus:outline-none"
                />
              </div>
            )}

            {mode !== 'eval' && (
              <>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-700">Email</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm focus:border-saffron-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-700">Password</label>
                  <input
                    type="password"
                    required
                    minLength={mode === 'signup' ? 8 : 1}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={mode === 'signup' ? 'At least 8 characters' : '••••••••'}
                    className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm focus:border-saffron-500 focus:outline-none"
                  />
                </div>
              </>
            )}

            {mode !== 'login' && (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-stone-700">City</label>
                    <select
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm focus:border-saffron-500 focus:outline-none"
                    >
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-stone-700">Budget (₹)</label>
                    <input
                      type="number"
                      min={0}
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                      placeholder="500"
                      className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm focus:border-saffron-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-stone-700">Dietary Profile</label>
                  <div className="grid grid-cols-4 gap-1.5">
                    {DIETS.map((d) => (
                      <button
                        key={d.value}
                        type="button"
                        onClick={() => setDiet(d.value)}
                        className={`rounded-xl border px-2 py-2 text-xs font-semibold transition ${
                          diet === d.value
                            ? 'border-saffron-600 bg-saffron-50 text-saffron-800'
                            : 'border-stone-200 text-stone-600 hover:bg-stone-50'
                        }`}
                      >
                        {d.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-stone-700">
                    Allergens (strictly enforced server-side)
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {ALLERGENS.map((a) => {
                      const active = allergens.includes(a)
                      return (
                        <button
                          key={a}
                          type="button"
                          onClick={() => toggleAllergen(a)}
                          className={`rounded-full px-2.5 py-1 text-xs font-medium transition ${
                            active
                              ? 'bg-rose-600 text-white'
                              : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                          }`}
                        >
                          {a.replace('_', ' ')}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </>
            )}

            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-xl bg-saffron-600 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-saffron-700 disabled:opacity-50"
            >
              {loading
                ? 'Starting session…'
                : mode === 'eval'
                  ? 'Launch Isolated Genie Session'
                  : mode === 'login'
                    ? 'Sign In'
                    : 'Create Account'}
            </button>

            <div className="flex items-center justify-center gap-1.5 text-[11px] text-stone-400">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
              Backend policy engine enforces diet, allergens & order confirmation
            </div>
          </form>
        </div>
      </div>
    </div>
  )
}
