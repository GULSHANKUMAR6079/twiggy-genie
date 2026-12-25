import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  applyOrderPlaceFailure,
  applyOrderPlaced,
  getPreviewCardStatus,
  mergePlacedFromOrders,
  resolvePlacedConfirmationId,
} from '../src/previewSync.ts'

describe('previewSync — inline preview card synchronization', () => {
  const futureIso = '2099-01-01T00:00:00Z'
  const pastIso = '2020-01-01T00:00:00Z'

  it('resolves confirmation_id across turns during chat-text confirmation when livePreview is null', () => {
    // Turn 1 showed preview cnf_turn1; Turn 2 confirms in chat ("Yes, place the order.")
    // so livePreview is null, and backend emits order_placed with confirmation_id.
    const cid = resolvePlacedConfirmationId(
      { id: 'ord_101', confirmation_id: 'cnf_turn1' },
      [],
    )
    assert.equal(cid, 'cnf_turn1')

    const { placed, invalidated } = applyOrderPlaced({}, {}, cid, 'ord_101')
    const status = getPreviewCardStatus(
      { confirmation_id: 'cnf_turn1', cart_version: 2, expires_at: futureIso },
      {
        placedByConfirmation: placed,
        invalidatedByConfirmation: invalidated,
        // After order placement cart is emptied and cart version increments to 3
        cart: { version: 3, items: [] },
      },
    )
    assert.deepEqual(status, { kind: 'placed', orderId: 'ord_101' })
  })

  it('falls back to succeeded place_order tool trace only, ignoring failed traces', () => {
    const failedOnly = resolvePlacedConfirmationId(
      { id: 'ord_x', confirmation_id: null },
      [{ tool_name: 'place_order', status: 'error', arguments: { confirmation_id: 'cnf_failed' } }],
    )
    assert.equal(failedOnly, null)

    const succeeded = resolvePlacedConfirmationId(
      { id: 'ord_202', confirmation_id: null },
      [
        { tool_name: 'place_order', status: 'error', arguments: { confirmation_id: 'cnf_old' } },
        { tool_name: 'place_order', status: 'success', arguments: { confirmation_id: 'cnf_good' } },
      ],
    )
    assert.equal(succeeded, 'cnf_good')
  })

  it('never falsely marks a failed or rejected order placement as completed', () => {
    // High-value second confirmation required -> card must stay unplaced
    const hv = applyOrderPlaceFailure(
      {},
      {},
      'cnf_hv',
      'HIGH_VALUE_CONFIRMATION_REQUIRED',
      'Second confirmation required above ₹2,000',
    )
    assert.deepEqual(hv.placed, {})
    assert.deepEqual(hv.invalidated, {})
    assert.equal(hv.shouldClearActivePreview, false)

    // Expired confirmation -> marked invalidated, NEVER placed
    const exp = applyOrderPlaceFailure(
      {},
      {},
      'cnf_exp',
      'CONFIRMATION_EXPIRED',
      'This order confirmation has expired.',
    )
    assert.deepEqual(exp.placed, {})
    assert.equal(exp.invalidated['cnf_exp'], 'This order confirmation has expired.')
    assert.equal(exp.shouldClearActivePreview, true)

    const status = getPreviewCardStatus(
      { confirmation_id: 'cnf_exp', cart_version: 2, expires_at: futureIso },
      { placedByConfirmation: exp.placed, invalidatedByConfirmation: exp.invalidated },
    )
    assert.equal(status.kind, 'invalidated')
  })

  it('reconciles placed state from backend orders after page reload or conversation switch', () => {
    const merged = mergePlacedFromOrders({}, [
      { id: 'ord_303', confirmation_id: 'cnf_303' },
      { id: 'ord_304', confirmation_id: null },
    ])
    assert.deepEqual(merged, { cnf_303: 'ord_303' })

    const status = getPreviewCardStatus(
      { confirmation_id: 'cnf_303', cart_version: 1, expires_at: pastIso },
      { placedByConfirmation: merged },
    )
    // Placed status wins even after expiry timestamp passes
    assert.deepEqual(status, { kind: 'placed', orderId: 'ord_303' })
  })

  it('prevents reuse of expired, superseded, or cart-modified confirmations', () => {
    const expiredStatus = getPreviewCardStatus(
      { confirmation_id: 'cnf_old_time', cart_version: 2, expires_at: pastIso },
      { placedByConfirmation: {}, nowMs: Date.parse('2026-12-26T00:00:00Z') },
    )
    assert.equal(expiredStatus.kind, 'expired')

    const cartModifiedStatus = getPreviewCardStatus(
      { confirmation_id: 'cnf_v2', cart_version: 2, expires_at: futureIso },
      { placedByConfirmation: {}, cart: { version: 3, items: [] } },
    )
    assert.equal(cartModifiedStatus.kind, 'superseded')

    const newerPreviewStatus = getPreviewCardStatus(
      { confirmation_id: 'cnf_first', cart_version: 2, expires_at: futureIso },
      {
        placedByConfirmation: {},
        cart: { version: 2, items: [] },
        latestPreviewConfirmationId: 'cnf_second',
      },
    )
    assert.equal(newerPreviewStatus.kind, 'superseded')
  })

  it('reconciles CONFIRMATION_ALREADY_USED only when backend supplies authoritative order_id', () => {
    const withOrder = applyOrderPlaceFailure(
      {},
      {},
      'cnf_replay',
      'CONFIRMATION_ALREADY_USED',
      'Already used',
      { order_id: 'ord_real_99' },
    )
    assert.deepEqual(withOrder.placed, { cnf_replay: 'ord_real_99' })

    const withoutOrder = applyOrderPlaceFailure(
      {},
      {},
      'cnf_replay2',
      'CONFIRMATION_ALREADY_USED',
      'Already used',
    )
    assert.deepEqual(withoutOrder.placed, {})
    assert.equal(withoutOrder.invalidated['cnf_replay2'], 'Already used')
  })
})
