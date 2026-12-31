"""The user's view of the dictionaries: display order, enabled state, groups."""

from __future__ import annotations

from .dicts import Dictionary, Registry
from .store import Store
from .i18n import ApiError


class Catalog:
    def __init__(self, registry: Registry, store: Store):
        self.registry = registry
        self.store = store

    def ordered(self, include_disabled: bool = False) -> list[Dictionary]:
        s = self.store.settings()
        rank = {did: i for i, did in enumerate(s["dict_order"])}
        disabled = set(s["dict_disabled"])
        ds = sorted(self.registry.dicts.values(), key=lambda d: (rank.get(d.id, 10 ** 6), d.name.lower()))
        return ds if include_disabled else [d for d in ds if d.id not in disabled]

    def ready(self, group: int | None = None) -> list[Dictionary]:
        """Enabled dictionaries that can be queried, in display order."""
        return [d for d in self.select(group) if d.ready]

    def select(self, group: int | None = None, ids: str | None = None) -> list[Dictionary]:
        """Enabled dictionaries restricted to a group or an explicit id list."""
        ds = self.ordered()
        if ids:
            wanted = set(ids.split(","))
            return [d for d in ds if d.id in wanted]
        if group:
            g = next((g for g in self.store.groups() if g["id"] == group), None)
            if not g:
                raise ApiError(404, "group_not_found")
            wanted = set(g["dicts"])
            return [d for d in ds if d.id in wanted]
        return ds

    def get_ready(self, did: str) -> Dictionary | None:
        d = self.registry.get(did)
        return d if d is not None and d.ready else None

    def names(self) -> dict[str, str]:
        return {d.id: d.name for d in self.registry.dicts.values()}

    def loading(self) -> bool:
        return self.registry.loading or any(d.status in ("pending", "indexing") for d in self.registry.dicts.values())
