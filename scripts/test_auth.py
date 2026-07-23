"""Direct test of authenticate_member — no LLM or pipeline involved."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.db import init_db
from app.auth import authenticate_member

init_db()

tests = [
    ("MEM001", "Alice Johnson", "exact match — should pass"),
    ("MEM001", "Alise Jonson", "misspelled — should still pass via fuzzy match"),
    ("MEM999", "Nobody Here", "wrong ID — should fail"),
    ("MEM002", "Alice Johnson", "correct ID, wrong name — should fail"),
    ("MEM003", "carol williams", "lowercase — should pass (case-insensitive)"),
]

for mid, name, desc in tests:
    result = authenticate_member(mid, name)
    status = "PASS" if result["success"] else "FAIL"
    print(f"[{status}] {desc}")
    print(f"  authenticate_member({mid!r}, {name!r})")
    print(f"  -> {result}\n")
