"""Every eval suite by name, the packs that judge the other categories."""

from __future__ import annotations

from .hard_tasks import HARD_TASKS
from .packs.automation import AUTOMATION
from .packs.coding import CODING
from .packs.design import DESIGN
from .packs.docs import DOCS
from .packs.security import SECURITY
from .tasks import TASKS, Task

PACKS: dict[str, list[Task]] = {"docs": DOCS, "coding": CODING, "security": SECURITY, "design": DESIGN,
                                "automation": AUTOMATION}
# their checks run code the agent wrote, only inside the OS sandbox: without one every decision is INCONCLUSIVE
NEED_SANDBOX = frozenset({"coding", "security", "automation"})
SUITES: dict[str, list[Task]] = {"base": TASKS, "hard": HARD_TASKS, **PACKS}


def category_of(task_ids: list[str]) -> str:
    """The category a recorded run belongs to (excel for the workbook suites)."""
    for name, ts in PACKS.items():
        if task_ids and task_ids[0] in {t.id for t in ts}:
            return name
    return "excel"


def all_tasks() -> list[Task]:
    return [t for ts in SUITES.values() for t in ts]
