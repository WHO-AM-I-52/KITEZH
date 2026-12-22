import unittest
from types import SimpleNamespace

from services.investmap_rf_card_removal import remove_card_not_found_in_api
from services.investmap_rf_client import (
    InvestmapRfClientError,
    InvestmapRfNotFoundError,
)


def _parse(code, text=None):
    if code not in {"sale", "rent", "other"}:
        raise ValueError("Укажите причину снятия.")
    description = {"sale": "Продажа", "rent": "Аренда"}.get(code, f"Другое: {text}")
    return SimpleNamespace(code=code, text=text, description=description)


class RemoveCardTest(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def _remove(self, fetch, *, code="sale", text=None, log_ok=True, deactivate_error=None):
        def deactivate(conn, *, global_id, changed_by_user_id):
            self.calls.append(("deactivate", global_id, changed_by_user_id))
            if deactivate_error:
                raise deactivate_error
            return {"global_id": global_id}

        def apply_reason(conn, *, global_id, event_type, reason):
            self.calls.append(("reason", global_id, event_type, reason.code))

        def write_log(conn, user_id, name, detail=None):
            self.calls.append(("log", user_id, name, detail))
            return log_ok

        def tracked_fetch(global_id):
            self.calls.append(("fetch", global_id))
            return fetch(global_id)

        return remove_card_not_found_in_api(
            object(),
            101,
            7,
            code,
            text,
            fetch=tracked_fetch,
            parse_reason=_parse,
            deactivate=deactivate,
            apply_reason=apply_reason,
            write_log=write_log,
        )

    @staticmethod
    def _not_found(global_id):
        raise InvestmapRfNotFoundError("404")

    def test_api_404_removes_card_with_reason(self):
        result = self._remove(self._not_found, code="rent")

        self.assertEqual(result["global_id"], 101)
        self.assertEqual(result["reason"], "Аренда")
        self.assertIn("HTTP 404", result["message"])
        names = [call[0] for call in self.calls]
        self.assertEqual(names, ["fetch", "deactivate", "reason", "log"])
        self.assertEqual(self.calls[2][2:], ("deactivated_api_not_found", "rent"))
        self.assertEqual(self.calls[3][1:3], (7, "investmap_rf_registry_deactivate_api_not_found"))

    def test_other_reason_keeps_text(self):
        result = self._remove(self._not_found, code="other", text="Снят с торгов")
        self.assertEqual(result["reason"], "Другое: Снят с торгов")

    def test_card_found_in_api_is_not_removed(self):
        with self.assertRaises(ValueError):
            self._remove(lambda global_id: SimpleNamespace())

        self.assertEqual([c[0] for c in self.calls], ["fetch"])

    def test_api_error_is_reported_and_card_kept(self):
        def failing(global_id):
            raise InvestmapRfClientError("сеть")

        with self.assertRaises(RuntimeError):
            self._remove(failing)

        self.assertEqual([c[0] for c in self.calls], ["fetch"])

    def test_invalid_reason_is_rejected_before_api_call(self):
        with self.assertRaises(ValueError):
            self._remove(self._not_found, code="")

        self.assertEqual(self.calls, [])

    def test_log_failure_raises(self):
        with self.assertRaises(RuntimeError):
            self._remove(self._not_found, log_ok=False)

    def test_deactivate_error_propagates(self):
        with self.assertRaises(ValueError):
            self._remove(self._not_found, deactivate_error=ValueError("уже снята"))

    def test_invalid_global_id(self):
        with self.assertRaises(ValueError):
            remove_card_not_found_in_api(object(), 0, 1, "sale", fetch=lambda g: None)


if __name__ == "__main__":
    unittest.main()
