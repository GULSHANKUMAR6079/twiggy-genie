import React, { useState } from 'react'
import { Check, Copy, MapPin, Save, Shield, Sliders } from 'lucide-react'
import { api, ApiError, getApiBase } from '../api'
import type { DietType, UserProfile } from '../types'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const ALLERGENS = ['peanut', 'tree_nut', 'dairy', 'egg', 'gluten', 'shellfish', 'soy']
const DIETS: DietType[] = ['veg', 'jain', 'eggetarian', 'nonveg']

interface Props {
  token: string
  user: UserProfile
  onUserUpdated: (user: UserProfile) => void
}

export function ProfileView({ token, user, onUserUpdated }: Props) {
  const [fullName, setFullName] = useState(user.full_name)
  const [city, setCity] = useState(user.city)
  const [diet, setDiet] = useState<DietType>(user.diet)
  const [allergens, setAllergens] = useState<string[]>(user.allergens)
  const [budget, setBudget] = useState(user.default_budget ?? '')
  const [saving, setSaving] = useState(false)
  const [statusMsg, setStatusMsg] = useState<string | null>(null)

  const [prefKey, setPrefKey] = useState('spice_preference')
  const [prefVal, setPrefVal] = useState('')
  const [addrLabel, setAddrLabel] = useState('Work')
  const [addrLine, setAddrLine] = useState('')
  const [copied, setCopied] = useState(false)

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]))
  }

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setStatusMsg(null)
    try {
      const updated = await api.updateMe(token, {
        full_name: fullName,
        city,
        diet,
        allergens,
        default_budget: budget.trim() ? Number(budget) : null,
        clear_budget: !budget.trim(),
      })
      onUserUpdated(updated)
      setStatusMsg('Profile saved. Backend guardrails immediately enforce these settings.')
    } catch (err) {
      setStatusMsg(err instanceof ApiError ? err.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const handleSavePref = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!prefKey.trim() || !prefVal.trim()) return
    await api.upsertPreference(token, { key: prefKey.trim(), value: prefVal.trim() })
    const fresh = await api.getMe(token)
    onUserUpdated(fresh)
    setPrefVal('')
  }

  const handleAddAddress = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!addrLine.trim()) return
    await api.addAddress(token, { label: addrLabel || 'Home', line1: addrLine.trim(), city, is_default: true })
    const fresh = await api.getMe(token)
    onUserUpdated(fresh)
    setAddrLine('')
  }

  const mcpEndpoint = `${getApiBase() || window.location.origin}/mcp`

  const copyToken = async () => {
    await navigator.clipboard.writeText(token)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-2xl space-y-6">
        <div>
          <h1 className="text-lg font-extrabold text-stone-900">Profile, Safety Guardrails & MCP Access</h1>
          <p className="text-xs text-stone-500">
            Changes here are enforced deterministically by the backend policy engine across both Genie and remote MCP clients.
          </p>
        </div>

        <form onSubmit={handleSaveProfile} className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-bold text-stone-900">
            <Shield className="h-4 w-4 text-saffron-600" /> Dietary & Allergen Profile
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">Full Name</label>
              <input
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">City</label>
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="w-full rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">Diet</label>
              <div className="grid grid-cols-2 gap-1.5">
                {DIETS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setDiet(d)}
                    className={`rounded-xl border px-3 py-2 text-xs font-bold capitalize ${
                      diet === d
                        ? 'border-saffron-600 bg-saffron-50 text-saffron-800'
                        : 'border-stone-200 text-stone-600'
                    }`}
                  >
                    {d}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-stone-600">Default Budget (₹)</label>
              <input
                type="number"
                min={0}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                placeholder="Optional e.g. 500"
                className="w-full rounded-xl border border-stone-200 px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-semibold text-stone-600">Allergens</label>
            <div className="flex flex-wrap gap-1.5">
              {ALLERGENS.map((a) => (
                <button
                  key={a}
                  type="button"
                  onClick={() => toggleAllergen(a)}
                  className={`rounded-full px-3 py-1 text-xs font-semibold ${
                    allergens.includes(a) ? 'bg-rose-600 text-white' : 'bg-stone-100 text-stone-600'
                  }`}
                >
                  {a.replace('_', ' ')}
                </button>
              ))}
            </div>
          </div>

          {statusMsg && (
            <div className="rounded-xl bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">{statusMsg}</div>
          )}

          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-saffron-600 px-4 py-2 text-xs font-bold text-white hover:bg-saffron-700"
          >
            <Save className="h-3.5 w-3.5" /> {saving ? 'Saving…' : 'Save Profile'}
          </button>
        </form>

        {/* Addresses */}
        <div className="space-y-3 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-bold text-stone-900">
            <MapPin className="h-4 w-4 text-saffron-600" /> Delivery Addresses
          </div>
          <div className="space-y-2">
            {user.addresses.map((a) => (
              <div key={a.id} className="flex items-center justify-between rounded-xl bg-stone-50 px-3 py-2 text-xs">
                <div>
                  <span className="font-bold text-stone-900">{a.label}</span>
                  <span className="mx-1.5 text-stone-400">•</span>
                  <span className="text-stone-600">
                    {a.line1}, {a.city}
                  </span>
                </div>
                {a.is_default && (
                  <span className="rounded-full bg-saffron-100 px-2 py-0.5 text-[10px] font-bold text-saffron-700">
                    Default
                  </span>
                )}
              </div>
            ))}
          </div>
          <form onSubmit={handleAddAddress} className="flex flex-wrap gap-2 pt-1">
            <input
              type="text"
              value={addrLabel}
              onChange={(e) => setAddrLabel(e.target.value)}
              placeholder="Label"
              className="w-24 rounded-xl border border-stone-200 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              value={addrLine}
              onChange={(e) => setAddrLine(e.target.value)}
              placeholder="Street / Locality"
              className="flex-1 rounded-xl border border-stone-200 px-3 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="rounded-xl bg-stone-900 px-3 py-1.5 text-xs font-bold text-white hover:bg-stone-800"
            >
              Add Default
            </button>
          </form>
        </div>

        {/* Explicit Preferences */}
        <div className="space-y-3 rounded-2xl border border-stone-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-bold text-stone-900">
            <Sliders className="h-4 w-4 text-saffron-600" /> Saved Preferences
          </div>
          {user.preferences.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {user.preferences.map((p) => (
                <span key={p.key} className="rounded-full bg-stone-100 px-3 py-1 text-xs text-stone-700">
                  <strong>{p.key}:</strong> {p.value}{' '}
                  <span className="text-[10px] text-stone-400">({p.source})</span>
                </span>
              ))}
            </div>
          ) : (
            <p className="text-xs text-stone-400">No explicit preferences saved yet.</p>
          )}
          <form onSubmit={handleSavePref} className="flex flex-wrap gap-2">
            <input
              type="text"
              value={prefKey}
              onChange={(e) => setPrefKey(e.target.value)}
              placeholder="Preference key"
              className="w-40 rounded-xl border border-stone-200 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              value={prefVal}
              onChange={(e) => setPrefVal(e.target.value)}
              placeholder="Value (e.g. medium spicy)"
              className="flex-1 rounded-xl border border-stone-200 px-3 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="rounded-xl bg-stone-900 px-3 py-1.5 text-xs font-bold text-white hover:bg-stone-800"
            >
              Save
            </button>
          </form>
        </div>

        {/* MCP Connection Info */}
        <div className="space-y-2 rounded-2xl border border-stone-200 bg-stone-900 p-5 text-xs text-stone-200">
          <div className="flex items-center justify-between">
            <span className="font-bold text-white">Connect External MCP Client (Streamable HTTP)</span>
            <button
              type="button"
              onClick={copyToken}
              className="inline-flex items-center gap-1 rounded-lg bg-stone-800 px-2.5 py-1 text-[11px] font-semibold text-saffron-400 hover:bg-stone-700"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied Bearer Token' : 'Copy Session Bearer Token'}
            </button>
          </div>
          <p className="text-stone-400">
            Endpoint: <code className="font-mono text-saffron-300">{mcpEndpoint}</code>
          </p>
          <p className="text-stone-400">
            Header: <code className="font-mono text-stone-300">Authorization: Bearer &lt;your-session-token&gt;</code>
          </p>
        </div>
      </div>
    </div>
  )
}
