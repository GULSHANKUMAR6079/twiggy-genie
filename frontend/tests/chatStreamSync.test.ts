import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { describe, it } from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  appendOrReplaceAssistantMessage,
  needsOrdersRefreshFromTraces,
  reconcileUserMessageId,
  upsertConversationSummaryFromTurn,
  upsertOrderInList,
} from '../src/chatSync.ts'
import type { ChatMessage, ConversationSummary, Order, ToolTrace } from '../src/types.ts'

const __dirname = dirname(fileURLToPath(import.meta.url))

function makeMsg(id: string, role: 'user' | 'assistant', content: string): ChatMessage {
  return {
    id,
    role,
    content,
    tool_traces: [],
    preview: null,
    created_at: '2026-12-26T10:00:00Z',
  }
}

function makeOrder(id: string, orderNumber: string): Order {
  return {
    id,
    order_number: orderNumber,
    confirmation_id: 'cnf_1',
    restaurant_id: 'R001',
    restaurant_name: 'South Spice 1',
    status: 'PLACED',
    status_label: 'Order Placed',
    subtotal: '240.00',
    delivery_fee: '35.00',
    total_amount: '275.00',
    eta_minutes: 28,
    delivery_address: { label: 'Home', line1: 'Indiranagar', city: 'Bengaluru' },
    placed_at: '2026-12-26T10:01:00Z',
    estimated_delivery_at: '2026-12-26T10:29:00Z',
    updated_at: '2026-12-26T10:01:00Z',
    cancelled_at: null,
    cancellation_reason: null,
    items: [],
    events: [],
    can_cancel: true,
  }
}

describe('chatSync — optimistic user message & zero-reload SSE done hydration', () => {
  it('reconciles temporary optimistic user message ID with persisted server ID from SSE meta', () => {
    const initial = [makeMsg('temp_1', 'user', 'Show me veg South Indian spots')]
    const reconciled = reconcileUserMessageId(initial, 'temp_1', 'msg_server_1')
    assert.equal(reconciled.length, 1)
    assert.equal(reconciled[0].id, 'msg_server_1')
    assert.equal(reconciled[0].content, 'Show me veg South Indian spots')

    // Deduplicates cleanly if persisted ID is already present
    const dup = [makeMsg('temp_1', 'user', 'Hi'), makeMsg('msg_server_1', 'user', 'Hi')]
    const deduped = reconcileUserMessageId(dup, 'temp_1', 'msg_server_1')
    assert.deepEqual(
      deduped.map((m) => m.id),
      ['msg_server_1'],
    )
  })

  it('appends canonical assistant message once from SSE done without duplicating on repeat', () => {
    const msgs = [makeMsg('msg_u1', 'user', 'Hi')]
    const assistant = makeMsg('msg_a1', 'assistant', 'Here are top South Indian restaurants.')
    const afterAppend = appendOrReplaceAssistantMessage(msgs, assistant)
    assert.equal(afterAppend.length, 2)
    assert.equal(afterAppend[1].id, 'msg_a1')

    const updatedAssistant = { ...assistant, content: 'Updated canonical text' }
    const afterReplace = appendOrReplaceAssistantMessage(afterAppend, updatedAssistant)
    assert.equal(afterReplace.length, 2)
    assert.equal(afterReplace[1].content, 'Updated canonical text')
  })

  it('upserts sidebar conversation summary for both brand-new and existing chats', () => {
    // Brand-new conversation hydrated right after first turn
    const created = upsertConversationSummaryFromTurn([], {
      id: 'conv_1',
      userMessage: 'Show me top rated South Indian veg restaurants in Bengaluru',
      createdAt: '2026-12-26T10:00:00Z',
      updatedAt: '2026-12-26T10:00:05Z',
      messageDelta: 2,
    })
    assert.equal(created.length, 1)
    assert.equal(created[0].id, 'conv_1')
    assert.equal(created[0].message_count, 2)
    assert.equal(created[0].title, 'Show me top rated South Indian veg restaurants in Bengaluru')

    // Existing 'New order chat' promotes title and moves to index 0
    const existing: ConversationSummary[] = [
      {
        id: 'conv_old',
        title: 'Older chat',
        created_at: '2026-12-26T09:00:00Z',
        updated_at: '2026-12-26T09:05:00Z',
        message_count: 4,
      },
      {
        id: 'conv_new',
        title: 'New order chat',
        created_at: '2026-12-26T09:50:00Z',
        updated_at: '2026-12-26T09:50:00Z',
        message_count: 0,
      },
    ]
    const promoted = upsertConversationSummaryFromTurn(existing, {
      id: 'conv_new',
      userMessage: 'Order paneer dosa',
      updatedAt: '2026-12-26T10:01:00Z',
      messageDelta: 2,
    })
    assert.equal(promoted[0].id, 'conv_new')
    assert.equal(promoted[0].title, 'Order paneer dosa')
    assert.equal(promoted[0].message_count, 2)
    assert.equal(promoted[1].id, 'conv_old')
  })

  it('upserts placed orders from SSE events without duplication', () => {
    const o1 = makeOrder('ord_1', 'TG-10001')
    const o2 = makeOrder('ord_2', 'TG-10002')
    const list1 = upsertOrderInList([o1], o2)
    assert.deepEqual(
      list1.map((o) => o.id),
      ['ord_2', 'ord_1'],
    )
    // Repeating from both order_placed and done.order updates in place without duplicating
    const list2 = upsertOrderInList(list1, { ...o2, status_label: 'Order Placed' })
    assert.deepEqual(
      list2.map((o) => o.id),
      ['ord_2', 'ord_1'],
    )
  })

  it('only requests orders REST refresh when cancel_order succeeded', () => {
    const mkTrace = (tool_name: string, status: ToolTrace['status']): ToolTrace => ({
      step_id: 's1',
      tool_name,
      label: tool_name,
      arguments: {},
      status,
      duration_ms: 10,
      summary: 'ok',
      error_code: null,
    })
    assert.equal(needsOrdersRefreshFromTraces([mkTrace('search_restaurants', 'success')]), false)
    assert.equal(needsOrdersRefreshFromTraces([mkTrace('place_order', 'success')]), false)
    assert.equal(needsOrdersRefreshFromTraces([mkTrace('cancel_order', 'error')]), false)
    assert.equal(needsOrdersRefreshFromTraces([mkTrace('cancel_order', 'success')]), true)
  })

  it('renders user bubble before createConversation and eliminates post-stream 4-way REST fanout in App.tsx', () => {
    const appSrc = readFileSync(resolve(__dirname, '../src/App.tsx'), 'utf8')
    const chatSrc = readFileSync(resolve(__dirname, '../src/components/ChatView.tsx'), 'utf8')

    const sendFnStart = appSrc.indexOf('const handleSendMessage = async')
    assert.ok(sendFnStart > 0)
    const sendFnBody = appSrc.slice(sendFnStart, appSrc.indexOf('const handleConfirmPlace', sendFnStart))

    const optimisticAppendIdx = sendFnBody.indexOf('setMessages((prev) => [...prev, tempUserMsg])')
    const createConvIdx = sendFnBody.indexOf('await api.createConversation(')
    assert.ok(optimisticAppendIdx > 0 && createConvIdx > optimisticAppendIdx, 'User bubble must render before createConversation')

    assert.ok(sendFnBody.includes('onMeta:'), 'App must wire SSE onMeta handler')
    assert.ok(sendFnBody.includes('onDone:'), 'App must wire SSE onDone handler')
    assert.ok(
      !sendFnBody.includes('openConversation(token, convId),\n        refreshConversations(token)'),
      'Redundant 4-way post-stream REST reload must be eliminated',
    )
    assert.ok(
      chatSrc.includes("behavior: isStreaming ? 'auto' : 'smooth'"),
      'ChatView must avoid smooth-scroll animation thrashing during token streaming',
    )
  })
})
