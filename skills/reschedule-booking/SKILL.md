---
name: reschedule-booking
description: >-
  Handle repetitive customer date-change / session-reschedule requests end to
  end: resolve customer identity in CRM (including work/personal email aliases),
  check target slot availability and 48h/VIP waiver policy deterministically,
  preview and commit the booking update with two-step confirmation, and save a
  properly threaded Gmail reply draft.
---

# Skill: Reschedule Booking (Change Date)

> Adapts automatically across business packs (`workshop` = change cohort date; `saas_starter` = change billing/onboarding date; `consulting_starter` = reschedule call; `ecommerce_starter` = change delivery date).

## Procedure
1. **Inspect Context**:
   - Call `gmail:get_thread` on the customer's request to extract the `order_id` and requested target date/item.
   - Call `opc:lookup_customer` using the sender's email (automatically resolves aliases, e.g., work email -> personal account) to inspect VIP tier and `manual_notes`.
   - Call `gmail:list_drafts` to make sure no draft already exists for this `thread_id`.
2. **Evaluate Deterministically (Policy-as-Code)**:
   - Call `opc:evaluate_reschedule(order_id, target_item_id)`.
   - Review the returned `decision`:
     - **`eligible_free`**: Advance notice >= free window (`48h` in workshop pack) and seat available.
     - **`eligible_vip_waived`**: Within late window, but CRM confirmed `tier == VIP` -> late fee automatically waived! Mention this warm VIP perk in the reply draft.
     - **`eligible_with_fee`**: Within late window for non-VIP -> inform customer clearly of the late fee before charging, or preview transfer per owner preference.
     - **`target_full`**: Do NOT commit a reschedule; use the returned `alternatives` list to draft a helpful reply offering the closest open dates (`templates/reschedule_target_full.txt`).
3. **Mandatory Two-Step Write Guardrail**:
   - For eligible transfers, call `opc:reschedule_order(order_id, target_item_id, ticket_id, confirm=false)` first and show the owner the exact **Before -> After** diff (old slot -> new slot, capacity delta, fee/waiver).
   - Call with `confirm=true` ONLY after explicit owner approval (or in automated test/demo verification).
4. **Create Threaded Gmail Draft (Never Auto-Send)**:
   - Use `gmail:create_draft(to=sender_email, thread_id=thread_id, body=...)` following the business pack template (`templates/reschedule_confirmed.txt` or `templates/reschedule_target_full.txt`).
5. **Refresh Console**:
   - Call `opc:rebuild_dashboard` so the updated capacity, customer timeline, and draft appear in `dashboard/index.html`.
