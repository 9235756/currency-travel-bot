"""Тесты модуля курсов. Сеть не используется: ответы провайдеров подменяются."""

import contextlib
import io
import unittest
from unittest.mock import patch

import requests

import current_api


class FakeResponse:
    """Минимальная замена requests.Response."""

    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


OPEN_ER_OK = {
    "result": "success",
    "base_code": "RUB",
    "time_last_update_utc": "Sun, 16 Aug 2026 00:02:31 +0000",
    "rates": {"RUB": 1, "CNY": 0.0872, "USD": 0.0122, "EUR": 0.0105},
}

EXCHANGERATE_HOST_OK = {
    "success": True,
    "base": "RUB",
    "date": "2026-08-16",
    "rates": {"CNY": 0.0872, "USD": 0.0122},
}


class TestProviderSelection(unittest.TestCase):
    """Какой провайдер выбирается в зависимости от наличия ключа."""

    def test_without_key_uses_open_er_api(self):
        with patch.dict("os.environ", {"CURRENCY_API_KEY": ""}, clear=False):
            self.assertEqual(current_api.active_provider(), current_api.PROVIDER_OPEN_ER)

    def test_with_key_uses_exchangerate_host(self):
        with patch.dict("os.environ", {"CURRENCY_API_KEY": "secret"}, clear=False):
            self.assertEqual(
                current_api.active_provider(), current_api.PROVIDER_EXCHANGERATE_HOST
            )

    def test_placeholder_key_is_treated_as_empty(self):
        placeholder = "your_exchangerate_api_key_here"
        with patch.dict("os.environ", {"CURRENCY_API_KEY": placeholder}, clear=False):
            self.assertEqual(current_api.active_provider(), current_api.PROVIDER_OPEN_ER)


class TestOpenErApiParsing(unittest.TestCase):
    """Разбор ответа open.er-api.com."""

    def test_rates_are_returned(self):
        with patch("current_api.requests.get", return_value=FakeResponse(OPEN_ER_OK)):
            rates = current_api._fetch_open_er("RUB", ["CNY", "USD"])
        self.assertAlmostEqual(rates["CNY"], 0.0872)

    def test_only_requested_currencies_are_returned(self):
        with patch("current_api.requests.get", return_value=FakeResponse(OPEN_ER_OK)):
            rates = current_api._fetch_open_er("RUB", ["CNY"])
        self.assertEqual(list(rates), ["CNY"])

    def test_missing_currency_raises(self):
        with patch("current_api.requests.get", return_value=FakeResponse(OPEN_ER_OK)):
            with self.assertRaises(current_api.CurrencyApiError):
                current_api._fetch_open_er("RUB", ["XYZ"])

    def test_error_result_raises(self):
        payload = {"result": "error", "error-type": "unsupported-code"}
        with patch("current_api.requests.get", return_value=FakeResponse(payload)):
            with self.assertRaises(current_api.CurrencyApiError):
                current_api._fetch_open_er("XXX", ["CNY"])


class TestExchangerateHostParsing(unittest.TestCase):
    """Разбор ответа api.exchangerate.host."""

    def test_rates_are_returned(self):
        with patch(
            "current_api.requests.get", return_value=FakeResponse(EXCHANGERATE_HOST_OK)
        ):
            rates = current_api._fetch_exchangerate_host("RUB", ["CNY"], "key")
        self.assertAlmostEqual(rates["CNY"], 0.0872)

    def test_api_error_raises_with_readable_message(self):
        payload = {
            "success": False,
            "error": {"code": 101, "type": "invalid_access_key", "info": "bad key"},
        }
        with patch("current_api.requests.get", return_value=FakeResponse(payload)):
            with self.assertRaises(current_api.CurrencyApiError) as context:
                current_api._fetch_exchangerate_host("RUB", ["CNY"], "key")
        self.assertIn("invalid_access_key", str(context.exception))


class TestHttpErrors(unittest.TestCase):
    """Сетевые сбои превращаются в понятные сообщения."""

    def test_timeout_raises_currency_error(self):
        with patch("current_api.requests.get", side_effect=requests.exceptions.Timeout):
            with self.assertRaises(current_api.CurrencyApiError) as context:
                current_api._fetch_open_er("RUB", ["CNY"])
        self.assertIn("не ответил", str(context.exception))

    def test_connection_error_raises_currency_error(self):
        with patch(
            "current_api.requests.get",
            side_effect=requests.exceptions.ConnectionError,
        ):
            with self.assertRaises(current_api.CurrencyApiError):
                current_api._fetch_open_er("RUB", ["CNY"])

    def test_http_500_raises_currency_error(self):
        with patch(
            "current_api.requests.get", return_value=FakeResponse({}, status_code=500)
        ):
            with self.assertRaises(current_api.CurrencyApiError) as context:
                current_api._fetch_open_er("RUB", ["CNY"])
        self.assertIn("500", str(context.exception))

    def test_broken_json_raises_currency_error(self):
        broken = FakeResponse(ValueError("no json"))
        with patch("current_api.requests.get", return_value=broken):
            with self.assertRaises(current_api.CurrencyApiError):
                current_api._fetch_open_er("RUB", ["CNY"])


class TestGetRate(unittest.TestCase):
    """Публичная функция получения одного курса."""

    def test_same_currency_returns_one_without_network(self):
        with patch("current_api.requests.get", side_effect=AssertionError("сеть!")):
            self.assertEqual(current_api.get_rate("RUB", "RUB"), 1.0)

    def test_rate_is_returned(self):
        with patch("current_api._fetch_rates", return_value={"CNY": 0.0872}):
            self.assertAlmostEqual(current_api.get_rate("RUB", "CNY"), 0.0872)

    def test_lowercase_codes_are_normalised(self):
        with patch("current_api._fetch_rates", return_value={"CNY": 0.0872}) as fetch:
            current_api.get_rate("rub", "cny")
        fetch.assert_called_once_with("RUB", ["CNY"])

    def test_zero_rate_is_rejected(self):
        with patch("current_api._fetch_rates", return_value={"CNY": 0}):
            with self.assertRaises(current_api.CurrencyApiError):
                current_api.get_rate("RUB", "CNY")


class TestLegacyInterface(unittest.TestCase):
    """Функции из задания: при ошибке возвращают None вместо исключения.

    Эти функции печатают причину ошибки в консоль, поэтому в тестах
    stdout перехватывается — вывод прогона должен оставаться чистым.
    """

    def setUp(self):
        self._stdout = contextlib.redirect_stdout(io.StringIO())
        self._stdout.__enter__()
        self.addCleanup(self._stdout.__exit__, None, None, None)

    def test_get_current_rate_returns_dict(self):
        with patch("current_api._fetch_rates", return_value={"CNY": 0.0872}):
            self.assertEqual(current_api.get_current_rate("RUB", ["CNY"]), {"CNY": 0.0872})

    def test_get_current_rate_returns_none_on_error(self):
        with patch(
            "current_api._fetch_rates",
            side_effect=current_api.CurrencyApiError("сломалось"),
        ):
            self.assertIsNone(current_api.get_current_rate("RUB", ["CNY"]))

    def test_convert_currency_multiplies_amount(self):
        with patch("current_api._fetch_rates", return_value={"CNY": 0.0872}):
            self.assertAlmostEqual(current_api.convert_currency(1000, "RUB", "CNY"), 87.2)

    def test_convert_currency_returns_none_on_error(self):
        with patch(
            "current_api._fetch_rates",
            side_effect=current_api.CurrencyApiError("сломалось"),
        ):
            self.assertIsNone(current_api.convert_currency(1000, "RUB", "CNY"))


if __name__ == "__main__":
    unittest.main()
