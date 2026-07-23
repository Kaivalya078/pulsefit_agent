from dataclasses import dataclass, field
from rapidfuzz import fuzz
from app.db import get_member

# Threshold chosen by testing against common misspellings (e.g. "Alise" for "Alice").
# 85 catches typos and phonetic variations while rejecting clearly wrong names.
FUZZY_THRESHOLD = 85
MAX_AUTH_ATTEMPTS = 2


@dataclass
class CallSession:
    membership_id: str | None = None
    verified: bool = False
    attempts: int = 0
    caller_first_name: str | None = None


def authenticate_member(membership_id: str, full_name: str) -> dict:
    """Look up member by ID and fuzzy-match the provided name.

    Returns a dict with 'success' bool and 'reason' string so the LLM
    can relay the exact outcome to the caller.
    """
    member = get_member(membership_id)
    if not member:
        return {"success": False, "reason": "Membership ID not found."}

    stored_name = member["full_name"]
    score = fuzz.token_sort_ratio(full_name.lower(), stored_name.lower())

    if score >= FUZZY_THRESHOLD:
        first_name = stored_name.split()[0]
        return {"success": True, "first_name": first_name, "score": score}

    return {"success": False, "reason": "Name does not match our records.", "score": score}


# Standalone test: python -m app.auth
if __name__ == "__main__":
    from app.db import init_db
    init_db()

    tests = [
        ("MEM001", "Alice Johnson", "exact match"),
        ("MEM001", "Alise Jonson", "misspelled name"),
        ("MEM999", "Nobody Here", "wrong ID"),
        ("MEM002", "Alice Johnson", "wrong name for ID"),
    ]
    for mid, name, desc in tests:
        result = authenticate_member(mid, name)
        print(f"{desc}: authenticate_member({mid!r}, {name!r})")
        print(f"  -> {result}\n")
