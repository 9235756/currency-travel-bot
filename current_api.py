"""Единственный модуль, который ходит в сеть за курсами валют.

Поддерживает двух провайдеров и выбирает нужного автоматически:

* **api.exchangerate.host** — основной по заданию, требует ``CURRENCY_API_KEY``
  в ``.env``. Используется, как только ключ появился.
* **open.er-api.com** — резервный, работает без регистрации и ключа.
  Используется, пока ключа нет, чтобы бот был работоспособен сразу.

Наружу модуль отдаёт либо число, либо ``CurrencyApiError`` с текстом,
который не стыдно показать пользователю в чате. Функции ``get_current_rate``
и ``convert_currency`` сохранены в том виде, в каком описаны в задании:
при ошибке они возвращают ``None``, а не поднимают исключение.
"""

from __future__ import annotations

import os

import requests
from dotenv import load_dotenv

load_dotenv()

PROVIDER_EXCHANGERATE_HOST = "api.exchangerate.host"
PROVIDER_OPEN_ER = "open.er-api.com"

EXCHANGERATE_HOST_URL = "https://api.exchangerate.host/live"
OPEN_ER_URL = "https://open.er-api.com/v6/latest"

REQUEST_TIMEOUT_SECONDS = 10


class CurrencyApiError(Exception):
    """Ошибка получения курса с человеко-читаемым сообщением."""


def _api_key() -> str:
    """Вернуть ключ exchangerate.host или пустую строку.

    Значение-заглушка из ``.env.example`` считается отсутствующим ключом.
    """
    key = (os.getenv("CURRENCY_API_KEY") or "").strip()
    if not key or key.startswith("your_"):
        return ""
    return key


def active_provider() -> str:
    """Вернуть имя провайдера, который будет использован для следующего запроса."""
    return PROVIDER_EXCHANGERATE_HOST if _api_key() else PROVIDER_OPEN_ER


def _get_json(url: str, params: dict) -> dict:
    """Выполнить GET-запрос и вернуть разобранный JSON.

    Raises:
        CurrencyApiError: таймаут, недоступная сеть, код ответа не 200
            или тело, которое не разбирается как JSON.
    """
    try:
        response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.exceptions.Timeout:
        raise CurrencyApiError(
            f"Сервер курсов не ответил за {REQUEST_TIMEOUT_SECONDS} секунд. "
            "Попробуйте ещё раз через минуту."
        ) from None
    except requests.exceptions.RequestException:
        raise CurrencyApiError(
            "Не удалось связаться с сервером курсов. Проверьте интернет-соединение."
        ) from None

    if response.status_code != 200:
        raise CurrencyApiError(
            f"Сервер курсов вернул код {response.status_code}. Попробуйте позже."
        )

    try:
        return response.json()
    except ValueError:
        raise CurrencyApiError("Сервер курсов прислал неразборчивый ответ.") from None


def _pick(rates: dict, base: str, symbols: list[str]) -> dict[str, float]:
    """Оставить в ответе только запрошенные валюты.

    Raises:
        CurrencyApiError: какой-то из запрошенных валют нет в ответе.
    """
    result: dict[str, float] = {}
    for symbol in symbols:
        code = symbol.upper()
        if code not in rates:
            raise CurrencyApiError(
                f"Валюта {code} недоступна для базовой валюты {base}."
            )
        result[code] = float(rates[code])
    return result


def _fetch_open_er(base: str, symbols: list[str]) -> dict[str, float]:
    """Получить курсы с open.er-api.com (без ключа)."""
    data = _get_json(f"{OPEN_ER_URL}/{base.upper()}", {})

    if data.get("result") != "success":
        reason = data.get("error-type", "неизвестная ошибка")
        raise CurrencyApiError(f"Сервер курсов отказал: {reason}.")

    return _pick(data.get("rates") or {}, base, symbols)


def _fetch_exchangerate_host(base: str, symbols: list[str], key: str) -> dict[str, float]:
    """Получить курсы с api.exchangerate.host (нужен ключ).

    Тариф этого провайдера отдаёт курсы относительно USD и подписывает
    ключи как ``USDCNY``, поэтому ответ приводится к обычному виду
    ``{"CNY": 0.087}`` относительно запрошенной базовой валюты.
    """
    data = _get_json(
        EXCHANGERATE_HOST_URL,
        {
            "source": base.upper(),
            "currencies": ",".join(code.upper() for code in symbols),
            "access_key": key,
        },
    )

    if not data.get("success"):
        error = data.get("error") or {}
        reason = error.get("type") or error.get("info") or "неизвестная ошибка"
        raise CurrencyApiError(f"Сервер курсов отказал: {reason}.")

    raw = data.get("quotes") or data.get("rates") or {}
    source = (data.get("source") or base).upper()
    normalised = {
        code[len(source):] if code.startswith(source) and len(code) > 3 else code: value
        for code, value in raw.items()
    }
    return _pick(normalised, base, symbols)


def _fetch_rates(base: str, symbols: list[str]) -> dict[str, float]:
    """Получить курсы у активного провайдера."""
    key = _api_key()
    if key:
        return _fetch_exchangerate_host(base, symbols, key)
    return _fetch_open_er(base, symbols)


def get_rate(from_currency: str, to_currency: str) -> float:
    """Вернуть курс: сколько единиц ``to_currency`` дают за одну ``from_currency``.

    Именно эту функцию использует бот — в отличие от функций из задания,
    она сообщает об ошибке исключением, а не молчаливым ``None``.

    Args:
        from_currency: исходная валюта (ISO 4217).
        to_currency: целевая валюта (ISO 4217).

    Returns:
        Положительное число — курс обмена.

    Raises:
        CurrencyApiError: провайдер недоступен, отказал или прислал
            бессмысленный курс.
    """
    base = from_currency.strip().upper()
    target = to_currency.strip().upper()

    if base == target:
        return 1.0

    rate = _fetch_rates(base, [target])[target]
    if rate <= 0:
        raise CurrencyApiError(f"Сервер прислал некорректный курс {base}/{target}.")
    return rate


# ----------------------------------------------------------------------
# Интерфейс из задания: при ошибке возвращают None
# ----------------------------------------------------------------------


def get_current_rate(
    default: str = "USD", currencies: list[str] | None = None
) -> dict | None:
    """Получить текущие курсы валют относительно базовой.

    Args:
        default: базовая валюта (ISO 4217), например "USD".
        currencies: список целевых валют. По умолчанию EUR, GBP, RUB.

    Returns:
        Словарь ``{"EUR": 0.92, ...}`` или ``None`` при любой ошибке.
    """
    if currencies is None:
        currencies = ["EUR", "GBP", "RUB"]

    try:
        return _fetch_rates(default, currencies)
    except CurrencyApiError as error:
        print(f"Ошибка получения курсов: {error}")
        return None


def convert_currency(amount: float, from_currency: str, to_currency: str) -> float | None:
    """Конвертировать сумму из одной валюты в другую.

    Args:
        amount: сумма для конвертации.
        from_currency: исходная валюта (ISO 4217).
        to_currency: целевая валюта (ISO 4217).

    Returns:
        Сконвертированная сумма или ``None`` при ошибке.
    """
    try:
        return amount * get_rate(from_currency, to_currency)
    except CurrencyApiError as error:
        print(f"Ошибка конвертации: {error}")
        return None


# Самопроверка модуля: python current_api.py
if __name__ == "__main__":
    print(f"Провайдер курсов: {active_provider()}")

    print("\n=== Текущие курсы USD ===")
    print(get_current_rate("USD", ["EUR", "RUB", "CNY", "GBP"]))

    print("\n=== Конвертация: 1000 RUB → CNY ===")
    result = convert_currency(1000, "RUB", "CNY")
    if result is not None:
        print(f"1000 RUB = {result:.2f} CNY")

    print("\n=== Конвертация: 100 USD → EUR ===")
    result = convert_currency(100, "USD", "EUR")
    if result is not None:
        print(f"100 USD = {result:.2f} EUR")
