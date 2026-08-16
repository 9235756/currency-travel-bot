"""Справочник стран и валют.

Единственное место, где заданы соответствия «страна → валюта». Ни сети,
ни базы данных здесь нет: только данные и функции их форматирования.
"""

from __future__ import annotations

# Порядок словаря определяет порядок кнопок в меню выбора страны.
# Ключ — код страны по ISO 3166-1 alpha-2, он же уходит в callback_data.
COUNTRIES: dict[str, dict[str, str]] = {
    "RU": {"name": "Россия", "flag": "🇷🇺", "currency": "RUB"},
    "CN": {"name": "Китай", "flag": "🇨🇳", "currency": "CNY"},
    "TR": {"name": "Турция", "flag": "🇹🇷", "currency": "TRY"},
    "TH": {"name": "Таиланд", "flag": "🇹🇭", "currency": "THB"},
    "AE": {"name": "ОАЭ", "flag": "🇦🇪", "currency": "AED"},
    "EG": {"name": "Египет", "flag": "🇪🇬", "currency": "EGP"},
    "KZ": {"name": "Казахстан", "flag": "🇰🇿", "currency": "KZT"},
    "GE": {"name": "Грузия", "flag": "🇬🇪", "currency": "GEL"},
    "AM": {"name": "Армения", "flag": "🇦🇲", "currency": "AMD"},
    "BY": {"name": "Беларусь", "flag": "🇧🇾", "currency": "BYN"},
    "RS": {"name": "Сербия", "flag": "🇷🇸", "currency": "RSD"},
    "IT": {"name": "Италия", "flag": "🇮🇹", "currency": "EUR"},
    "ES": {"name": "Испания", "flag": "🇪🇸", "currency": "EUR"},
    "FR": {"name": "Франция", "flag": "🇫🇷", "currency": "EUR"},
    "DE": {"name": "Германия", "flag": "🇩🇪", "currency": "EUR"},
    "GB": {"name": "Великобритания", "flag": "🇬🇧", "currency": "GBP"},
    "CH": {"name": "Швейцария", "flag": "🇨🇭", "currency": "CHF"},
    "US": {"name": "США", "flag": "🇺🇸", "currency": "USD"},
    "JP": {"name": "Япония", "flag": "🇯🇵", "currency": "JPY"},
    "KR": {"name": "Южная Корея", "flag": "🇰🇷", "currency": "KRW"},
    "IN": {"name": "Индия", "flag": "🇮🇳", "currency": "INR"},
    "VN": {"name": "Вьетнам", "flag": "🇻🇳", "currency": "VND"},
    "IL": {"name": "Израиль", "flag": "🇮🇱", "currency": "ILS"},
    "ID": {"name": "Индонезия", "flag": "🇮🇩", "currency": "IDR"},
}

# Валюты, у которых нет дробной части: показывать копейки в них бессмысленно.
ZERO_DECIMAL_CURRENCIES: frozenset[str] = frozenset(
    {"JPY", "KRW", "VND", "IDR", "CLP", "ISK", "HUF"}
)

# Валюты, которые бот принимает при ручном вводе кода. Помимо валют
# справочника сюда добавлены популярные соседи, которых нет в списке стран.
_EXTRA_CURRENCIES: frozenset[str] = frozenset(
    {
        "AUD", "AZN", "BGN", "BRL", "CAD", "CZK", "DKK", "HKD", "HUF",
        "KGS", "MDL", "MXN", "MYR", "NOK", "NZD", "PLN", "QAR", "RON",
        "SAR", "SEK", "SGD", "UAH", "UZS", "ZAR",
    }
)

SUPPORTED_CURRENCIES: frozenset[str] = frozenset(
    info["currency"] for info in COUNTRIES.values()
) | _EXTRA_CURRENCIES


def currency_of(country_code: str) -> str:
    """Вернуть код валюты страны.

    Args:
        country_code: код страны по ISO 3166-1 alpha-2, например "RU".

    Returns:
        Код валюты по ISO 4217, например "RUB".

    Raises:
        KeyError: страны нет в справочнике.
    """
    return COUNTRIES[country_code.upper()]["currency"]


def title_of(country_code: str) -> str:
    """Вернуть подпись страны для кнопки: флаг, название и код валюты."""
    info = COUNTRIES[country_code.upper()]
    return f"{info['flag']} {info['name']} ({info['currency']})"


def name_of(country_code: str) -> str:
    """Вернуть флаг и название страны без кода валюты."""
    info = COUNTRIES[country_code.upper()]
    return f"{info['flag']} {info['name']}"


def is_supported_currency(currency: str) -> bool:
    """Проверить, знает ли бот такой код валюты."""
    return currency.strip().upper() in SUPPORTED_CURRENCIES


def format_amount(amount: float, currency: str) -> str:
    """Отформатировать сумму под конкретную валюту.

    Тысячи разделяются неразрывным по смыслу пробелом, дробная часть —
    точкой. Для валют без копеек (иена, вона, донг) дробь отбрасывается.

    Args:
        amount: сумма.
        currency: код валюты по ISO 4217.

    Returns:
        Строка вида "1 234.50 RUB" или "15 001 JPY".
    """
    code = currency.upper()
    digits = 0 if code in ZERO_DECIMAL_CURRENCIES else 2
    number = f"{amount:,.{digits}f}".replace(",", " ")
    return f"{number} {code}"
