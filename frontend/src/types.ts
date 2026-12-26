export type DietType = 'veg' | 'jain' | 'eggetarian' | 'nonveg'

export interface Address {
  id: string
  label: string
  line1: string
  city: string
  lat: number
  lng: number
  is_default: boolean
}

export interface UserPreference {
  key: string
  value: string
  source: 'explicit' | 'inferred_history'
  updated_at: string
}

export interface UserProfile {
  id: string
  email: string
  full_name: string
  is_eval_user: boolean
  diet: DietType
  allergens: string[]
  default_budget: string | null
  city: string
  addresses: Address[]
  preferences: UserPreference[]
  created_at: string
}

export interface AuthResponse {
  token: string
  token_type: 'bearer'
  expires_at: string
  user: UserProfile
}

export interface EtaInfo {
  prep_minutes: number
  travel_minutes: number
  handoff_minutes: number
  distance_km: number
  total_minutes: number
  simulated: boolean
  method: string
}

export interface Dish {
  id: string
  restaurant_id: string
  name: string
  cuisine: string
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean | null
  jain_known: boolean
  spice_level: number
  allergens: string[] | null
  allergens_known: boolean
  price: string
  prep_minutes: number
  rating: string
  is_available: boolean
  compatible_with_profile: boolean | null
  incompatibility_reason: string | null
}

export interface RestaurantSummary {
  id: string
  name: string
  city: string
  cuisine: string
  description: string
  lat: number
  lng: number
  rating: string
  open_hours: string
  is_open: boolean
  price_band: number
  eta: EtaInfo
  min_dish_price: string | null
  max_dish_price: string | null
  veg_dish_count: number
  jain_dish_count: number
  matching_dishes: Dish[]
}

export interface MenuResponse {
  restaurant: RestaurantSummary
  dishes: Dish[]
  total_dishes: number
}

export interface CartItem {
  id: string
  dish_id: string
  dish_name: string
  veg_type: string
  jain_friendly: boolean | null
  jain_known?: boolean
  spice_level: number
  allergens: string[] | null
  unit_price: string
  quantity: number
  line_total: string
  prep_minutes: number
}

export interface PolicyWarning {
  code: string
  message: string
  [key: string]: unknown
}

export interface Cart {
  cart_id: string
  restaurant_id: string | null
  restaurant_name: string | null
  restaurant_is_open: boolean | null
  version: number
  items: CartItem[]
  item_count: number
  subtotal: string
  delivery_fee: string
  total_amount: string
  eta: EtaInfo | null
  warnings: PolicyWarning[]
}

export interface OrderPreview {
  confirmation_id: string
  restaurant_id: string
  restaurant_name: string
  cart_version: number
  items: CartItem[]
  subtotal: string
  delivery_fee: string
  total_amount: string
  eta: EtaInfo
  delivery_address: {
    label: string
    line1: string
    city: string
  }
  requires_high_value_reconfirm: boolean
  warnings: PolicyWarning[]
  expires_at: string
}

export interface OrderItem {
  id: string
  dish_id: string
  dish_name: string
  veg_type: string
  jain_friendly: boolean | null
  unit_price: string
  quantity: number
  line_total: string
}

export interface OrderStatusEvent {
  from_status: string | null
  to_status: string
  status_label?: string
  note: string | null
  occurred_at: string
}

export interface Order {
  id: string
  order_number: string
  confirmation_id?: string | null
  restaurant_id: string
  restaurant_name: string
  restaurant_cuisine?: string | null
  status: 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'
  status_label?: string
  subtotal: string
  delivery_fee: string
  total_amount: string
  eta_minutes: number
  delivery_address: {
    label?: string
    line1?: string
    city?: string
  }
  placed_at: string
  estimated_delivery_at: string
  updated_at: string
  cancelled_at: string | null
  cancellation_reason: string | null
  items: OrderItem[]
  events: OrderStatusEvent[]
  can_cancel: boolean
}

export interface OrderTrack {
  order_id: string
  order_number: string
  restaurant_id: string
  restaurant_name: string
  current_status: Order['status']
  status_label?: string
  events: OrderStatusEvent[]
  eta_minutes: number
  estimated_delivery_at: string
  latest_update_at: string
  can_cancel: boolean
  simulated_lifecycle: boolean
}

export interface ToolTrace {
  step_id: string
  tool_name: string
  label: string
  arguments: Record<string, unknown>
  status: 'pending' | 'success' | 'error'
  duration_ms: number | null
  summary: string | null
  error_code: string | null
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'tool'
  content: string
  tool_traces: ToolTrace[]
  preview: OrderPreview | null
  created_at: string
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

export interface ConversationDetail {
  id: string
  title: string
  state: Record<string, unknown>
  created_at: string
  updated_at: string
  messages: ChatMessage[]
}

export interface TokenUsage {
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
}

export interface AgentTurnResult {
  conversation_id: string
  assistant_message: ChatMessage
  tool_traces: ToolTrace[]
  cart: Cart | null
  preview: OrderPreview | null
  order: Order | null
  provider: string
  model: string
  llm_latency_ms: number
  tool_latency_ms: number
  total_latency_ms: number
  usage: TokenUsage | null
}
