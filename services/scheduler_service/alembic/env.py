import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.db import SchedulerBase

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SchedulerBase.metadata


def _get_database_url() -> str:
    return os.getenv("DATABASE_URL") or get_scheduler_settings().database_url


def run_migrations_offline() -> None:
    url = _get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        version_table="alembic_version_scheduler",
        literal_binds=True,
        render_as_batch=url.startswith("sqlite"),
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _get_database_url()
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = url
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table="alembic_version_scheduler",
            render_as_batch=url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
