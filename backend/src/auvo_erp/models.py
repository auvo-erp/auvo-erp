"""Zentrale Stelle, an der alle Tabellen des Kerns registriert werden (für Alembic)."""


def load_all_models() -> None:
    from .access import models as _access  # noqa: F401
    from .audit import models as _audit  # noqa: F401
    from .auth import models as _auth  # noqa: F401
    from .dashboards import models as _dashboards  # noqa: F401
    from .documents import models as _documents  # noqa: F401
    from .fields import models as _fields  # noqa: F401
    from .files import models as _files  # noqa: F401
    from .flow_models import HiddenOpenEnd as _hidden  # noqa: F401
    from .imports import models as _imports  # noqa: F401
    from .letters import models as _letters  # noqa: F401
    from .mail import models as _mail  # noqa: F401
    from .modules import models as _modules  # noqa: F401
    from .parties import models as _parties  # noqa: F401
    from .preferences import models as _preferences  # noqa: F401
    from .privacy import models as _privacy  # noqa: F401
    from .tenants import models as _tenants  # noqa: F401
