"""Stock categories. The calculators, kits and pickers look for solar_panels, inverters, batteries … — goods that come in from
Odoo or a spreadsheet as "Solar Panel", "Lithium Battery" or "Module" belong in the same places."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

MAIN = ("solar_panels", "inverters", "batteries", "mounting_structures", "cables_accessories", "pumps", "bos")
NOT_GOODS = ("services", "deliveries", "expenses")

ALIASES: Dict[str, str] = {  # hand-picked synonyms → slug (keys are norm_key'd)
    "panel": "solar_panels", "solarpanel": "solar_panels", "module": "solar_panels", "pvmodule": "solar_panels", "solarmodule": "solar_panels", "solarpvmodule": "solar_panels",
    "inverter": "inverters", "microinverter": "inverters", "solarinverter": "inverters", "hybridinverter": "inverters", "ongridinverter": "inverters", "offgridinverter": "inverters",
    "battery": "batteries", "storage": "batteries", "lithiumbattery": "batteries", "solarbattery": "batteries", "leadacidbattery": "batteries", "energystorage": "batteries",
    "structure": "mounting_structures", "mounting": "mounting_structures", "mountingstructure": "mounting_structures", "racking": "mounting_structures", "modulemountingstructure": "mounting_structures",
    "cable": "cables_accessories", "wire": "cables_accessories", "accessory": "cables_accessories", "cableaccessory": "cables_accessories", "consumable": "cables_accessories", "connector": "cables_accessories",
    "pump": "pumps", "solarpump": "pumps", "bo": "bos", "balanceofsystem": "bos",
    "service": "services", "delivery": "deliveries", "expense": "expenses",
}
# words in a product's name, most telling first ("solar inverter with inbuilt lithium battery" is an inverter)
NAME_WORDS = (
    ("cables_accessories", r"\b(cable|wire|mc4|connector|acdb|dcdb|lug|gland|conduit)\b"), ("mounting_structures", r"\b(rail|clamp|structure|purlin|fastener|l[ -]?patti)s?\b"),
    ("pumps", r"\b(pump set|pumpset|submersible)\b"), ("inverters", r"\b(inverter|inventer|pcu|ongrid|off[ -]?grid|hybrid)\b"), ("batteries", r"\b(battery|batteries|lifepo4|li-?ion)\b"),
    ("solar_panels", r"\b(panel|module|topcon|monoperc|bifacial|dcr|ndcr)\b"))


def norm_key(v: Any) -> str:
    """Loose key for matching: lowercase, no separators, singular."""
    k = re.sub(r"[^a-z0-9]", "", str(v or "").lower())
    for suffix in ("ies", "es", "s"):
        if k.endswith(suffix) and len(k) > len(suffix) + 2:
            return k[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return k


def canonical(category: Any) -> str:
    """The usual slug for a category, or the category itself as a slug when it is one of its own."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(category or "").strip().lower()).strip("_")
    return ALIASES.get(norm_key(category)) or slug or "other"


def guess(name: Any) -> Optional[str]:
    """Which main category a product belongs in, by its name; None when nothing in it says."""
    n = str(name or "").lower()
    return next((slug for slug, words in NAME_WORDS if re.search(words, n)), None)
