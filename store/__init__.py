"""Append-only storage for evidence, events, and forecasts."""
from store.sqlite import Store, StoreError

__all__ = ["Store", "StoreError"]
