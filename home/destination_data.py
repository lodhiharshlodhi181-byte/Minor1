import re


DESTINATION_ALIASES = {
    "katra jammu": "Katra",
    "lanavla": "Lonavala",
    "masori": "Mussoorie",
    "mathiran": "Matheran",
    "mount aabu": "Mount Abu",
    "nanital": "Nainital",
    "varanashi": "Varanasi",
}


def normalize_destination(value):
    normalized = re.sub(r"[_\s]+", " ", str(value or "")).strip()
    return DESTINATION_ALIASES.get(normalized.casefold(), normalized)


def destination_candidates(value):
    candidates = []
    for part in str(value or "").split(","):
        candidate = normalize_destination(part)
        if candidate and candidate.casefold() not in {
            existing.casefold() for existing in candidates
        }:
            candidates.append(candidate)
    return candidates
