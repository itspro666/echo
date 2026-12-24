"""Celery application: background memory work, embeddings, exports."""

from celery import Celery

from app.core.config import settings

celery = Celery(
    "echo",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=300,
    task_soft_time_limit=240,
    broker_connection_retry_on_startup=True,
    task_routes={
        "app.workers.tasks.embed_memory": {"queue": "embeddings"},
        "app.workers.tasks.dispatch_memory_embedding_outbox": {"queue": "memory"},
        "app.workers.tasks.dispatch_memory_extraction_outbox": {"queue": "memory"},
        "app.workers.tasks.extract_memories": {"queue": "memory"},
        "app.workers.tasks.consolidate_memories": {"queue": "memory"},
        "app.workers.tasks.build_user_export": {"queue": "memory"},
        "app.workers.tasks.dispatch_user_export_outbox": {"queue": "memory"},
        "app.workers.tasks.purge_expired_exports": {"queue": "memory"},
        "app.workers.tasks.dispatch_account_purge_outbox": {"queue": "memory"},
        "app.workers.tasks.purge_account": {"queue": "memory"},
    },
    beat_schedule={
        "dispatch-memory-embedding-outbox": {
            "task": "app.workers.tasks.dispatch_memory_embedding_outbox",
            "schedule": 30.0,
        },
        "dispatch-memory-extraction-outbox": {
            "task": "app.workers.tasks.dispatch_memory_extraction_outbox",
            "schedule": 30.0,
        },
        "consolidate-memories": {
            "task": "app.workers.tasks.consolidate_memories",
            "schedule": 60 * 60 * 6,
        },
        "dispatch-user-export-outbox": {
            "task": "app.workers.tasks.dispatch_user_export_outbox",
            "schedule": 30.0,
        },
        "purge-expired-exports": {
            "task": "app.workers.tasks.purge_expired_exports",
            "schedule": 60 * 60,
        },
        "dispatch-account-purge-outbox": {
            "task": "app.workers.tasks.dispatch_account_purge_outbox",
            "schedule": 30.0,
        },
        "purge-expired-tokens": {
            "task": "app.workers.tasks.purge_expired_tokens",
            "schedule": 60 * 60 * 24,
        },
    },
)
