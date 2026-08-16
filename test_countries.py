"""Тесты справочника стран и форматирования сумм."""

import unittest

import countries


class TestCountryLookup(unittest.TestCase):
    """Поиск страны по коду."""

    def test_russia_has_ruble(self):
        self.assertEqual(countries.currency_of("RU"), "RUB")

    def test_china_has_yuan(self):
        self.assertEqual(countries.currency_of("CN"), "CNY")

    def test_italy_has_euro(self):
        self.assertEqual(countries.currency_of("IT"), "EUR")

    def test_unknown_country_raises(self):
        with self.assertRaises(KeyError):
            countries.currency_of("XX")

    def test_country_title_includes_flag_and_name(self):
        title = countries.title_of("RU")
        self.assertIn("Россия", title)

    def test_all_countries_have_three_letter_currency(self):
        for code, info in countries.COUNTRIES.items():
            self.assertEqual(
                len(info["currency"]), 3,
                f"У страны {code} код валюты не по ISO 4217",
            )


class TestFormatAmount(unittest.TestCase):
    """Форматирование сумм под конкретную валюту."""

    def test_regular_currency_keeps_two_decimals(self):
        self.assertEqual(countries.format_amount(1234.5, "RUB"), "1 234.50 RUB")

    def test_zero_decimal_currency_is_rounded(self):
        self.assertEqual(countries.format_amount(15000.7, "JPY"), "15 001 JPY")

    def test_thousands_separated_by_space(self):
        self.assertEqual(countries.format_amount(1000000, "USD"), "1 000 000.00 USD")

    def test_small_amount_without_separator(self):
        self.assertEqual(countries.format_amount(50, "CNY"), "50.00 CNY")

    def test_negative_amount_keeps_sign(self):
        self.assertEqual(countries.format_amount(-120.5, "EUR"), "-120.50 EUR")


class TestCurrencyValidation(unittest.TestCase):
    """Проверка кодов валют, введённых пользователем вручную."""

    def test_known_currency_is_accepted(self):
        self.assertTrue(countries.is_supported_currency("USD"))

    def test_lowercase_currency_is_accepted(self):
        self.assertTrue(countries.is_supported_currency("usd"))

    def test_garbage_is_rejected(self):
        self.assertFalse(countries.is_supported_currency("ЙЦУ"))


if __name__ == "__main__":
    unittest.main()
