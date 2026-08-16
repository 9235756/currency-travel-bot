"""Inline-клавиатуры бота.

Модуль собирает только разметку кнопок — ни базы, ни сети, ни логики.
Формат callback_data: ``раздел:действие[:аргумент]``, например
``country:dest:CN`` или ``trip:switch:7``.
"""

from __future__ import annotations

from telebot import types

import countries

# Сколько кнопок стран помещать в один ряд.
COUNTRIES_PER_ROW = 2


def main_menu() -> types.InlineKeyboardMarkup:
    """Главное меню бота."""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🧳 Создать путешествие", callback_data="menu:newtrip"),
        types.InlineKeyboardButton("🗺 Мои путешествия", callback_data="menu:trips"),
    )
    markup.add(
        types.InlineKeyboardButton("💰 Баланс", callback_data="menu:balance"),
        types.InlineKeyboardButton("📜 История расходов", callback_data="menu:history"),
    )
    markup.add(
        types.InlineKeyboardButton("🔄 Изменить курс", callback_data="menu:rate"),
    )
    return markup


def back_to_menu(extra_text: str = "⬅️ В меню") -> types.InlineKeyboardMarkup:
    """Одна кнопка возврата в главное меню."""
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton(extra_text, callback_data="menu:main"))
    return markup


def countries_menu(stage: str) -> types.InlineKeyboardMarkup:
    """Клавиатура выбора страны.

    Args:
        stage: ``home`` — страна выезда, ``dest`` — страна назначения.
    """
    markup = types.InlineKeyboardMarkup(row_width=COUNTRIES_PER_ROW)
    buttons = [
        types.InlineKeyboardButton(
            countries.title_of(code), callback_data=f"country:{stage}:{code}"
        )
        for code in countries.COUNTRIES
    ]
    for index in range(0, len(buttons), COUNTRIES_PER_ROW):
        markup.add(*buttons[index : index + COUNTRIES_PER_ROW])
    markup.add(types.InlineKeyboardButton("✖️ Отмена", callback_data="menu:main"))
    return markup


def trips_menu(trips: list[dict], active_trip_id: int | None) -> types.InlineKeyboardMarkup:
    """Список путешествий пользователя с пометкой активного."""
    markup = types.InlineKeyboardMarkup(row_width=1)
    for trip in trips:
        mark = "✅ " if trip["id"] == active_trip_id else ""
        title = (
            f"{mark}{countries.name_of(trip['home_country'])} → "
            f"{countries.name_of(trip['dest_country'])}"
        )
        markup.add(
            types.InlineKeyboardButton(title, callback_data=f"trip:switch:{trip['id']}")
        )
    markup.add(
        types.InlineKeyboardButton("🧳 Новое путешествие", callback_data="menu:newtrip"),
        types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"),
    )
    return markup


def rate_menu() -> types.InlineKeyboardMarkup:
    """Меню изменения курса активного путешествия."""
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton("🌐 Обновить из интернета", callback_data="rate:api"),
        types.InlineKeyboardButton("✍️ Ввести вручную", callback_data="rate:manual"),
        types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"),
    )
    return markup


def after_expense_menu() -> types.InlineKeyboardMarkup:
    """Кнопки под сообщением о записанном расходе."""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("↩️ Отменить расход", callback_data="expense:undo"),
        types.InlineKeyboardButton("📜 История", callback_data="menu:history"),
    )
    markup.add(types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"))
    return markup


def trip_actions_menu(trip_id: int) -> types.InlineKeyboardMarkup:
    """Действия над конкретным путешествием."""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("💰 Баланс", callback_data="menu:balance"),
        types.InlineKeyboardButton("📜 История", callback_data="menu:history"),
    )
    markup.add(
        types.InlineKeyboardButton("🗑 Удалить", callback_data=f"trip:delete:{trip_id}"),
        types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"),
    )
    return markup


def confirm_delete_menu(trip_id: int) -> types.InlineKeyboardMarkup:
    """Подтверждение удаления путешествия."""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🗑 Да, удалить", callback_data=f"trip:confirm:{trip_id}"),
        types.InlineKeyboardButton("Отмена", callback_data="menu:trips"),
    )
    return markup
