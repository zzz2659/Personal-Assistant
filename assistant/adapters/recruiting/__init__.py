"""One independent public-list adapter per supported employer."""
from . import bytedance, sensetime, united

ADAPTERS = {a.name: a for a in (sensetime, bytedance, united)}
