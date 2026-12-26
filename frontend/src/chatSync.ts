import type { ChatMessage, ConversationSummary, Order, ToolTrace } from './types'

export function reconcileUserMessageId(
  messages: ChatMessage[],
  tempId: string,
  persistedId: string,
): ChatMessage[] {
  const cleaned = (persistedId || '').trim()
  if (!cleaned) return messages
  if (messages.some((m) => m.id === cleaned)) {
    return messages.filter((m) => m.id !== tempId)
  }
  let changed = false
  const next = messages.map((m) => {
    if (m.id === tempId) {
      changed = true
      return { ...m, id: cleaned }
    }
    return m
  })
  return changed ? next : messages
}

export function appendOrReplaceAssistantMessage(
  messages: ChatMessage[],
  assistantMsg: ChatMessage,
): ChatMessage[] {
  const idx = messages.findIndex((m) => m.id === assistantMsg.id)
  if (idx >= 0) {
    const next = [...messages]
    next[idx] = assistantMsg
    return next
  }
  return [...messages, assistantMsg]
}

export function upsertConversationSummaryFromTurn(
  conversations: ConversationSummary[],
  params: {
    id: string
    userMessage: string
    createdAt?: string
    updatedAt: string
    messageDelta?: number
  },
): ConversationSummary[] {
  const delta = params.messageDelta ?? 2
  const trimmedTitle = params.userMessage.trim().slice(0, 72)
  const existing = conversations.find((c) => c.id === params.id)
  const updated: ConversationSummary = existing
    ? {
        ...existing,
        title: existing.title === 'New order chat' && trimmedTitle ? trimmedTitle : existing.title,
        updated_at: params.updatedAt,
        message_count: Math.max(0, existing.message_count + delta),
      }
    : {
        id: params.id,
        title: trimmedTitle || 'New order chat',
        created_at: params.createdAt || params.updatedAt,
        updated_at: params.updatedAt,
        message_count: Math.max(0, delta),
      }
  return [updated, ...conversations.filter((c) => c.id !== params.id)]
}

export function upsertOrderInList(orders: Order[], order: Order): Order[] {
  const idx = orders.findIndex((o) => o.id === order.id)
  if (idx >= 0) {
    const next = [...orders]
    next[idx] = order
    return next
  }
  return [order, ...orders]
}

export function needsOrdersRefreshFromTraces(traces: ToolTrace[]): boolean {
  return traces.some((t) => t.tool_name === 'cancel_order' && t.status === 'success')
}
