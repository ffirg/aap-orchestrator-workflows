"""No-op Alembic environment for the removed audit database.

The audit database has been removed (AAP-78347). This stub exists so that
``alembic -c alembic_audit.ini upgrade head`` exits successfully while
aap-dev still invokes it.  Remove once aap-dev PR #712 lands.
"""

from alembic import context

target_metadata = None


def run_migrations_online() -> None:
    """No migrations to run — the versions directory is empty."""


def run_migrations_offline() -> None:
    """No migrations to run — the versions directory is empty."""


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
