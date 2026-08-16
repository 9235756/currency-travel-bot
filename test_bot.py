"""Тесты разбора сообщений и текстовых заготовок бота.

Telegram здесь не поднимается: проверяются только чистые функции.
Токен и путь к базе подставляются до импорта модуля.
"""

import os
import tempfile
import unittest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:TEST")
os.environ["DATABASE_PATH"] = os.path.join(tempfile.gettempdir(), "travel_bot_test.db")

import bot  # noqa: E402  (импорт после подготовки окружения)


TRIP = {
    "id": 1,
    "home_country": "RU",
    "home_currency": "RUB",
    "dest_country": "CN",
    "dest_currency": "CNY",
    "rate": 0.0812,
    "rate_source": "api",
    "rate_updated_at": "2026-08-16 12:00:00",
    "initial_home": 4000.0,
    "initial_dest": 324.8,
}


class TestParseAmount(unittest.TestCase):
    """Разбор пользовательского сообщения с суммой."""

    def test_plain_number(self):
        self.assertEqual(bot.parse_amount("100"), (100.0, None))

    def test_number_with_dot(self):
        self.assertEqual(bot.parse_amount("100.50"), (100.5, None))

    def test_number_with_comma(self):
        self.assertEqual(bot.parse_amount("12,5"), (12.5, None))

    def test_number_with_comment(self):
        self.assertEqual(bot.parse_amount("250 ужин в порту"), (250.0, "ужин в порту"))

    def test_surrounding_spaces_are_ignored(self):
        self.assertEqual(bot.parse_amount("  75  "), (75.0, None))

    def test_zero_is_parsed_but_not_filtered_here(self):
        self.assertEqual(bot.parse_amount("0"), (0.0, None))

    def test_text_without_number_is_rejected(self):
        self.assertIsNone(bot.parse_amount("привет"))

    def test_number_after_text_is_rejected(self):
        self.assertIsNone(bot.parse_amount("кофе 250"))

    def test_negative_number_is_rejected(self):
        self.assertIsNone(bot.parse_amount("-50"))

    def test_empty_message_is_rejected(self):
        self.assertIsNone(bot.parse_amount(""))


class TestTripTexts(unittest.TestCase):
    """Заголовок путешествия и строка курса."""

    def test_title_contains_both_countries(self):
        title = bot.trip_title(TRIP)
        self.assertIn("Россия", title)
        self.assertIn("Китай", title)

    def test_rate_line_shows_both_directions(self):
        line = bot.rate_line(TRIP)
        self.assertIn("1 RUB = 0.0812 CNY", line)
        self.assertIn("1 CNY = 12.32 RUB", line)

    def test_rate_line_marks_manual_source(self):
        manual = dict(TRIP, rate_source="manual")
        self.assertIn("вручную", bot.rate_line(manual))

    def test_rate_line_marks_api_source(self):
        self.assertIn("из интернета", bot.rate_line(TRIP))


if __name__ == "__main__":
    unittest.main()
