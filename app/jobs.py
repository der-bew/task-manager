import logging

from celery import Celery

from core.config import settings
from core.security import create_password_reset_token

logger = logging.getLogger(__name__)

celery_app = Celery("task_manager", broker=settings.CELERY_BROKER_URL)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_publish_retry=False,
    broker_transport_options={
        "visibility_timeout": 3600,
        "socket_connect_timeout": 2,
        "socket_timeout": 2,
    },
    timezone="UTC",
    beat_schedule={},
)


@celery_app.task(name="jobs.send_reset_email")
def send_reset_email(email: str, eligible: bool) -> None:
    if eligible:
        token = create_password_reset_token(email=email)
        # Placeholder until an email provider is configured.
        logger.info("Password reset token for %s: %s", email, token)


@celery_app.task(name="jobs.log_task_attachment")
def log_task_attachment(task_id: int, user_id: int, filename: str) -> None:
    logger.info("User %s attached %r to task %s", user_id, filename, task_id)
