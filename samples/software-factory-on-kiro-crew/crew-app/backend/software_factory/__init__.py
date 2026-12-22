"""Software Factory app backend.

Modules:

- ``lines``: read and validate line definitions
- ``knowledge``: knowledge entries (proposed, approved, retired)
- ``synthetic``: the fixed-seed synthetic organization
- ``measures``: the seven measures, computed from run records
- ``records``: run records for real runs
- ``repo``: the example repository and the engine's own git work
- ``checks``: tests the engine runs itself, in a fresh checkout
- ``runner``: the agent runner (Kiro Crew's pooled agent tasks)
- ``engine``: the stage state machine
- ``service`` and ``http``: wiring and routes
"""

from . import http, service  # noqa: F401
