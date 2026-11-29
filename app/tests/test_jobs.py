import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, UploadFile
from kombu.exceptions import OperationalError

from api.v1.auth import forgot_password
from api.v1.task import upload_task_attachment
from jobs import send_reset_email
from models.user import User
from schemas.auth import ForgotPasswordRequest


class BackgroundJobTests(unittest.IsolatedAsyncioTestCase):
    async def test_password_reset_queues_known_and_unknown_accounts(self):
        payload = ForgotPasswordRequest(email="user@example.com")
        for user, eligible in ((SimpleNamespace(is_active=True), True), (None, False)):
            with self.subTest(eligible=eligible):
                result = MagicMock()
                result.scalar_one_or_none.return_value = user
                db = MagicMock(execute=AsyncMock(return_value=result))
                with patch("api.v1.auth.send_reset_email.delay") as enqueue:
                    response = await forgot_password(payload, db)
                enqueue.assert_called_once_with("user@example.com", eligible)
                self.assertIn("If that email is registered", response["message"])

    async def test_password_reset_reports_broker_failure_for_all_accounts(self):
        payload = ForgotPasswordRequest(email="user@example.com")
        for user in (None, SimpleNamespace(is_active=True)):
            with self.subTest(user=user):
                result = MagicMock()
                result.scalar_one_or_none.return_value = user
                db = MagicMock(execute=AsyncMock(return_value=result))
                with (
                    patch("api.v1.auth.send_reset_email.delay", side_effect=OperationalError("down")),
                    self.assertLogs("api.v1.auth", level="ERROR"),
                    self.assertRaises(HTTPException) as error,
                ):
                    await forgot_password(payload, db)
                self.assertEqual(error.exception.status_code, 503)

    async def test_attachment_reports_enqueue_failure_after_saving(self):
        task = SimpleNamespace(id=1, owner_id=2, attachment_url=None)
        result = MagicMock()
        result.scalar_one_or_none.return_value = task
        db = MagicMock(execute=AsyncMock(return_value=result), commit=AsyncMock(), refresh=AsyncMock())
        user = User(id=2, email="user@example.com", hashed_password="hash", is_admin=False)
        with tempfile.TemporaryDirectory() as directory:
            file = UploadFile(file=io.BytesIO(b"contents"), filename="document.txt")
            with (
                patch("api.v1.task.settings.UPLOAD_DIR", Path(directory)),
                patch("api.v1.task.log_task_attachment.delay", side_effect=OperationalError("down")),
                self.assertLogs("api.v1.task", level="ERROR"),
                self.assertRaises(HTTPException) as error,
            ):
                await upload_task_attachment(1, file, db, user)
            self.assertEqual(error.exception.status_code, 503)
            self.assertIn("Attachment saved", error.exception.detail)
            self.assertEqual((Path(directory) / Path(task.attachment_url).name).read_bytes(), b"contents")
            db.commit.assert_awaited_once()

    def test_reset_job_generates_token_only_for_eligible_account(self):
        with patch("jobs.create_password_reset_token", return_value="token") as create:
            send_reset_email.run("user@example.com", False)
            create.assert_not_called()
            with self.assertLogs("jobs", level="INFO"):
                send_reset_email.run("user@example.com", True)
            create.assert_called_once_with(email="user@example.com")
