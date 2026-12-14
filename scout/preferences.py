"""Only an explicitly chosen pay currency persists across search threads."""
import os
from contextlib import contextmanager
from pathlib import Path

from langgraph.store.sqlite import SqliteStore

from .compensation import CURRENCIES

OPTIONS = sorted(set(CURRENCIES.values()))


@contextmanager
def open_store():
    root = Path(os.getenv("SCOUT_DATA_DIR") or Path.home() / ".scout")
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    with SqliteStore.from_conn_string(str(root / "preferences.sqlite")) as store:
        store.setup()
        yield store


def currency_preference(store, profile, choice=None):
    if not profile or store is None:
        return None
    namespace = ("preferences", profile)
    if choice == "auto":
        store.delete(namespace, "currency")
        return None
    if choice is not None:
        if choice not in OPTIONS:
            raise ValueError("Unsupported salary currency.")
        store.put(namespace, "currency", {"code": choice})
        return choice
    item = store.get(namespace, "currency")
    return item.value["code"] if item else None
