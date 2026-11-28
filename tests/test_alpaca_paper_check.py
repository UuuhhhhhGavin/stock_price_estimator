import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from scripts import check_alpaca_paper


class PaperAccountCheckTests(unittest.TestCase):
    def run_check(self, account=None, status=200, credentials=True):
        env = {"ALPACA_API_KEY": "test-key", "ALPACA_SECRET_KEY": "test-secret"}
        if not credentials:
            env = {}
        output = io.StringIO()
        with patch.dict("os.environ", env, clear=True), \
             patch.object(check_alpaca_paper.http.client, "HTTPSConnection") as factory, \
             redirect_stdout(output), redirect_stderr(output):
            connection = factory.return_value
            response = connection.getresponse.return_value
            response.status = status
            response.read.return_value = json.dumps(account).encode()
            result = check_alpaca_paper.main()
        return result, factory, output.getvalue()

    def test_active_account_uses_only_paper_endpoint_and_get(self):
        result, factory, output = self.run_check({
            "status": "ACTIVE", "trading_blocked": False, "account_blocked": False,
        })
        self.assertEqual(result, 0)
        factory.assert_called_once_with("paper-api.alpaca.markets", timeout=15)
        factory.return_value.request.assert_called_once_with(
            "GET", "/v2/account",
            headers={"APCA-API-KEY-ID": "test-key", "APCA-API-SECRET-KEY": "test-secret"},
        )
        self.assertNotIn("test-secret", output)

    def test_missing_credentials_never_connect(self):
        result, factory, _ = self.run_check(credentials=False)
        self.assertEqual(result, 1)
        factory.assert_not_called()

    def test_failed_authentication(self):
        result, _, output = self.run_check(status=401)
        self.assertEqual(result, 1)
        self.assertIn("HTTP 401", output)
        self.assertNotIn("test-secret", output)

    def test_inactive_blocked_or_incomplete_account_fails(self):
        for account in (
            {"status": "INACTIVE", "trading_blocked": False, "account_blocked": False},
            {"status": "ACTIVE", "trading_blocked": True, "account_blocked": False},
            {"status": "ACTIVE", "trading_blocked": False, "account_blocked": True},
            {"status": "ACTIVE"},
            None,
        ):
            with self.subTest(account=account):
                result, _, _ = self.run_check(account=account)
                self.assertEqual(result, 1)


if __name__ == "__main__":
    unittest.main()
