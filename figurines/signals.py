from django.dispatch import Signal

# A custom figurine is approved and paid in full. Sent in the same transaction, with
# `custom_request` (its order's row locked).
ready_to_print = Signal()
