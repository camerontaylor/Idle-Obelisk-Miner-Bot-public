# features/policy/__init__.py - the policy layer of the redesign
"""Policy objects that answer "which mode are we in?" and, in later phases,
"what should happen next?" (docs/archive/ARCHITECTURE_PROPOSAL.md sections 5 to 7).

Phase 1 adds only `strategy.py`, an adapter that builds one frozen record
from today's settings and workflow toggles.
"""
