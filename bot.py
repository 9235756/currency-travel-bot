"""Telegram-бот «миникошелёк путешественника».

Считает расходы в валюте страны пребывания и держит баланс сразу в двух
валютах. Курс запрашивается один раз при создании путешествия и хранится
в базе — дальше все траты пересчитываются локально, без обращений к сети.

Запуск: ``python bot.py`` (нужен заполненный ``.env``).
"""

from __future__ import annotations

import html
import logging
import os
import re
import sys

import requests
import telebot
from dotenv import load_dotenv

import countries
import current_api
import keyboards
from current_api import CurrencyApiError
from database import Database

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("travel-bot")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "travel_bot.db").strip() or "travel_bot.db"

if not TELEGRAM_BOT_TOKEN or TELEGRAM_BOT_TOKEN.startswith("your_"):
    sys.exit(
        "Не задан TELEGRAM_BOT_TOKEN.\n"
        "Скопируйте .env.example в .env и впишите токен от @BotFather."
    )

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN, parse_mode="HTML")
db = Database(DATABASE_PATH)

# Незавершённые диалоги: user_id → {"step": ..., ...}. Живут в памяти,
# после перезапуска бота теряются — в отличие от путешествий и расходов.
STATE_CHOOSE_DEST = "choose_dest"
STATE_WAIT_AMOUNT = "wait_amount"
STATE_WAIT_RATE = "wait_rate"

dialogs: dict[int, dict] = {}

# Число с необязательным комментарием: "1500", "12,5 кофе", "3.20 метро".
AMOUNT_PATTERN = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(.*)$", re.DOTALL)


# ----------------------------------------------------------------------
# Вспомогательные функции
# ----------------------------------------------------------------------


def parse_amount(text: str) -> tuple[float, str | None] | None:
    """Разобрать сообщение вида «100» или «100 кофе».

    Args:
        text: текст сообщения пользователя.

    Returns:
        Пара (сумма, комментарий) или None, если сообщение не начинается
        с числа. Комментарий равен None, если его не было.
    """
    match = AMOUNT_PATTERN.match(text)
    if not match:
        return None

    amount = float(match.group(1).replace(",", "."))
    comment = match.group(2).strip() or None
    return amount, comment


def trip_title(trip: dict) -> str:
    """Заголовок путешествия: «🇷🇺 Россия → 🇨🇳 Китай»."""
    return (
        f"{countries.name_of(trip['home_country'])} → "
        f"{countries.name_of(trip['dest_country'])}"
    )


def rate_line(trip: dict) -> str:
    """Строка с курсом в обе стороны и пометкой источника."""
    rate = trip["rate"]
    source = "введён вручную" if trip["rate_source"] == "manual" else "курс из интернета"
    return (
        f"1 {trip['home_currency']} = {rate:.4f} {trip['dest_currency']}\n"
        f"1 {trip['dest_currency']} = {1 / rate:.2f} {trip['home_currency']}  "
        f"<i>({source}, {trip['rate_updated_at']})</i>"
    )


def balance_text(trip: dict) -> str:
    """Собрать сообщение о балансе активного путешествия."""
    balance = db.get_balance(trip["id"])
    warning = ""
    if balance["left_dest"] < 0:
        warning = "\n\n⚠️ Бюджет превышен — вы в минусе."
    elif trip["initial_dest"] and balance["left_dest"] < trip["initial_dest"] * 0.1:
        warning = "\n\n⚠️ Осталось меньше 10% бюджета."

    return (
        f"💰 <b>{trip_title(trip)}</b>\n\n"
        f"Бюджет: {countries.format_amount(trip['initial_dest'], trip['dest_currency'])}"
        f" / {countries.format_amount(trip['initial_home'], trip['home_currency'])}\n"
        f"Потрачено ({balance['expenses_count']} шт.): "
        f"{countries.format_amount(balance['spent_dest'], trip['dest_currency'])}"
        f" / {countries.format_amount(balance['spent_home'], trip['home_currency'])}\n\n"
        f"<b>Остаток: "
        f"{countries.format_amount(balance['left_dest'], trip['dest_currency'])}"
        f" / {countries.format_amount(balance['left_home'], trip['home_currency'])}</b>\n\n"
        f"{rate_line(trip)}{warning}"
    )


def history_text(trip: dict) -> str:
    """Собрать сообщение с историей расходов."""
    expenses = db.list_expenses(trip["id"], limit=15)
    if not expenses:
        return (
            f"📜 <b>{trip_title(trip)}</b>\n\n"
            "Расходов пока нет. Отправьте число в чат — например <code>50</code>, — "
            f"и бот запишет трату в {trip['dest_currency']}."
        )

    lines = [f"📜 <b>{trip_title(trip)}</b>\n"]
    for expense in expenses:
        date = expense["created_at"][5:16]  # «08-16 14:30»
        comment = f" — {html.escape(expense['comment'])}" if expense["comment"] else ""
        lines.append(
            f"<code>{date}</code>  "
            f"{countries.format_amount(expense['amount_dest'], trip['dest_currency'])}"
            f" ({countries.format_amount(expense['amount_home'], trip['home_currency'])})"
            f"{comment}"
        )

    balance = db.get_balance(trip["id"])
    lines.append(
        f"\nИтого потрачено: "
        f"<b>{countries.format_amount(balance['spent_dest'], trip['dest_currency'])}</b>"
    )
    if balance["expenses_count"] > len(expenses):
        lines.append(f"<i>Показаны последние {len(expenses)} из {balance['expenses_count']}.</i>")
    return "\n".join(lines)


def require_active_trip(chat_id: int, user_id: int) -> dict | None:
    """Вернуть активное путешествие или подсказать, что его нет."""
    trip = db.get_active_trip(user_id)
    if trip is None:
        bot.send_message(
            chat_id,
            "У вас пока нет активного путешествия.\n"
            "Нажмите «Создать путешествие» или отправьте /newtrip.",
            reply_markup=keyboards.main_menu(),
        )
    return trip


def show(chat_id: int, text: str, markup=None, message_id: int | None = None) -> None:
    """Отправить сообщение или отредактировать существующее.

    Telegram отвечает ошибкой, если текст не изменился, — такой случай
    считаем нормальным и просто игнорируем.
    """
    if message_id is None:
        bot.send_message(chat_id, text, reply_markup=markup)
        return

    try:
        bot.edit_message_text(text, chat_id, message_id, reply_markup=markup)
    except telebot.apihelper.ApiTelegramException as error:
        if "message is not modified" not in str(error):
            bot.send_message(chat_id, text, reply_markup=markup)


# ----------------------------------------------------------------------
# Экраны
# ----------------------------------------------------------------------


def screen_main(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """Главное меню."""
    trip = db.get_active_trip(user_id)
    if trip:
        balance = db.get_balance(trip["id"])
        subtitle = (
            f"Активное путешествие: <b>{trip_title(trip)}</b>\n"
            f"Остаток: "
            f"{countries.format_amount(balance['left_dest'], trip['dest_currency'])}"
            f" / {countries.format_amount(balance['left_home'], trip['home_currency'])}\n\n"
            f"Отправьте число — запишу расход в {trip['dest_currency']}."
        )
    else:
        subtitle = (
            "Активного путешествия нет.\n"
            "Начните с кнопки «Создать путешествие»."
        )

    show(chat_id, f"🌍 <b>Кошелёк путешественника</b>\n\n{subtitle}",
         keyboards.main_menu(), message_id)


def screen_new_trip(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """Первый шаг мастера: выбор страны выезда."""
    dialogs.pop(user_id, None)
    show(
        chat_id,
        "🧳 <b>Новое путешествие</b>\n\nШаг 1 из 3. Откуда выезжаете?",
        keyboards.countries_menu("home"),
        message_id,
    )


def screen_trips(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """Список путешествий пользователя."""
    trips = db.list_trips(user_id)
    if not trips:
        show(
            chat_id,
            "🗺 Путешествий пока нет.\n\nСоздайте первое — это займёт три шага.",
            keyboards.main_menu(),
            message_id,
        )
        return

    active = db.get_active_trip(user_id)
    active_id = active["id"] if active else None
    show(
        chat_id,
        "🗺 <b>Мои путешествия</b>\n\nНажмите на путешествие, чтобы сделать его активным.",
        keyboards.trips_menu(trips, active_id),
        message_id,
    )


def screen_balance(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """Баланс активного путешествия."""
    trip = db.get_active_trip(user_id)
    if trip is None:
        screen_main(chat_id, user_id, message_id)
        return
    show(chat_id, balance_text(trip), keyboards.back_to_menu(), message_id)


def screen_history(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """История расходов активного путешествия."""
    trip = db.get_active_trip(user_id)
    if trip is None:
        screen_main(chat_id, user_id, message_id)
        return
    show(chat_id, history_text(trip), keyboards.back_to_menu(), message_id)


def screen_rate(chat_id: int, user_id: int, message_id: int | None = None) -> None:
    """Меню изменения курса."""
    trip = db.get_active_trip(user_id)
    if trip is None:
        screen_main(chat_id, user_id, message_id)
        return
    show(
        chat_id,
        f"🔄 <b>Курс путешествия</b>\n\n{rate_line(trip)}\n\nЧто сделать?",
        keyboards.rate_menu(),
        message_id,
    )


# ----------------------------------------------------------------------
# Команды
# ----------------------------------------------------------------------


@bot.message_handler(commands=["start"])
def handle_start(message: telebot.types.Message) -> None:
    """Приветствие и главное меню."""
    bot.send_message(
        message.chat.id,
        "🌍 <b>Кошелёк путешественника</b>\n\n"
        "Я держу бюджет поездки сразу в двух валютах: домашней и той, "
        "что в кармане на месте.\n\n"
        "Как это работает:\n"
        "1. Создаёте путешествие и вводите бюджет в своей валюте.\n"
        "2. Я узнаю курс и пересчитываю бюджет в валюту страны.\n"
        "3. Дальше просто пишите числа в чат — каждое станет расходом.\n\n"
        "Команды: /newtrip, /switch, /balance, /history, /setrate, /help",
        reply_markup=keyboards.main_menu(),
    )


@bot.message_handler(commands=["help"])
def handle_help(message: telebot.types.Message) -> None:
    """Справка по командам."""
    bot.send_message(
        message.chat.id,
        "<b>Что я умею</b>\n\n"
        "/newtrip — создать путешествие\n"
        "/switch — переключиться между путешествиями\n"
        "/balance — остаток бюджета\n"
        "/history — последние расходы\n"
        "/setrate — обновить или задать курс вручную\n"
        "/cancel — прервать текущий диалог\n\n"
        "Любое число в чате — это расход в валюте страны пребывания. "
        "Можно с подписью: <code>250 ужин</code>.\n\n"
        f"Источник курсов: <code>{current_api.active_provider()}</code>",
        reply_markup=keyboards.main_menu(),
    )


@bot.message_handler(commands=["newtrip"])
def handle_newtrip(message: telebot.types.Message) -> None:
    """Запустить мастер создания путешествия."""
    screen_new_trip(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["switch"])
def handle_switch(message: telebot.types.Message) -> None:
    """Показать список путешествий для переключения."""
    screen_trips(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["balance"])
def handle_balance(message: telebot.types.Message) -> None:
    """Показать баланс."""
    if require_active_trip(message.chat.id, message.from_user.id):
        screen_balance(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["history"])
def handle_history(message: telebot.types.Message) -> None:
    """Показать историю расходов."""
    if require_active_trip(message.chat.id, message.from_user.id):
        screen_history(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["setrate"])
def handle_setrate(message: telebot.types.Message) -> None:
    """Показать меню изменения курса."""
    if require_active_trip(message.chat.id, message.from_user.id):
        screen_rate(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["cancel"])
def handle_cancel(message: telebot.types.Message) -> None:
    """Прервать незавершённый диалог."""
    had_dialog = dialogs.pop(message.from_user.id, None) is not None
    bot.send_message(
        message.chat.id,
        "Отменено." if had_dialog else "Нечего отменять.",
        reply_markup=keyboards.main_menu(),
    )


# ----------------------------------------------------------------------
# Кнопки
# ----------------------------------------------------------------------


@bot.callback_query_handler(func=lambda call: call.data.startswith("menu:"))
def handle_menu_buttons(call: telebot.types.CallbackQuery) -> None:
    """Переходы по главному меню."""
    bot.answer_callback_query(call.id)
    action = call.data.split(":", 1)[1]
    chat_id, user_id, message_id = call.message.chat.id, call.from_user.id, call.message.message_id

    if action == "main":
        screen_main(chat_id, user_id, message_id)
    elif action == "newtrip":
        screen_new_trip(chat_id, user_id, message_id)
    elif action == "trips":
        screen_trips(chat_id, user_id, message_id)
    elif action == "balance":
        screen_balance(chat_id, user_id, message_id)
    elif action == "history":
        screen_history(chat_id, user_id, message_id)
    elif action == "rate":
        screen_rate(chat_id, user_id, message_id)


@bot.callback_query_handler(func=lambda call: call.data.startswith("country:"))
def handle_country_choice(call: telebot.types.CallbackQuery) -> None:
    """Выбор страны выезда и страны назначения."""
    bot.answer_callback_query(call.id)
    _, stage, country_code = call.data.split(":")
    chat_id, user_id, message_id = call.message.chat.id, call.from_user.id, call.message.message_id

    if stage == "home":
        dialogs[user_id] = {"step": STATE_CHOOSE_DEST, "home": country_code}
        show(
            chat_id,
            f"🧳 <b>Новое путешествие</b>\n\n"
            f"Откуда: {countries.title_of(country_code)}\n\n"
            f"Шаг 2 из 3. Куда едете?",
            keyboards.countries_menu("dest"),
            message_id,
        )
        return

    dialog = dialogs.get(user_id)
    if not dialog or dialog.get("step") != STATE_CHOOSE_DEST:
        screen_new_trip(chat_id, user_id, message_id)
        return

    home_code = dialog["home"]
    if countries.currency_of(home_code) == countries.currency_of(country_code):
        show(
            chat_id,
            f"🧳 <b>Новое путешествие</b>\n\n"
            f"В {countries.name_of(home_code)} и {countries.name_of(country_code)} "
            f"одна валюта — конвертировать нечего.\n\nВыберите другую страну назначения.",
            keyboards.countries_menu("dest"),
            message_id,
        )
        return

    dialogs[user_id] = {"step": STATE_WAIT_AMOUNT, "home": home_code, "dest": country_code}
    home_currency = countries.currency_of(home_code)
    show(
        chat_id,
        f"🧳 <b>Новое путешествие</b>\n\n"
        f"{countries.title_of(home_code)} → {countries.title_of(country_code)}\n\n"
        f"Шаг 3 из 3. Сколько берёте с собой? "
        f"Введите сумму в <b>{home_currency}</b> — например <code>4000</code>.",
        keyboards.back_to_menu("✖️ Отмена"),
        message_id,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("trip:"))
def handle_trip_buttons(call: telebot.types.CallbackQuery) -> None:
    """Переключение, удаление и подтверждение удаления путешествия."""
    _, action, raw_id = call.data.split(":")
    trip_id = int(raw_id)
    chat_id, user_id, message_id = call.message.chat.id, call.from_user.id, call.message.message_id

    if action == "switch":
        try:
            db.set_active_trip(user_id, trip_id)
        except ValueError:
            bot.answer_callback_query(call.id, "Путешествие не найдено", show_alert=True)
            screen_trips(chat_id, user_id, message_id)
            return

        bot.answer_callback_query(call.id, "Путешествие активно")
        trip = db.get_trip(trip_id)
        show(chat_id, balance_text(trip), keyboards.trip_actions_menu(trip_id), message_id)

    elif action == "delete":
        bot.answer_callback_query(call.id)
        show(
            chat_id,
            "🗑 Удалить путешествие вместе со всеми расходами?\n\nОтменить это будет нельзя.",
            keyboards.confirm_delete_menu(trip_id),
            message_id,
        )

    elif action == "confirm":
        try:
            db.delete_trip(user_id, trip_id)
        except ValueError:
            bot.answer_callback_query(call.id, "Путешествие не найдено", show_alert=True)
        else:
            bot.answer_callback_query(call.id, "Удалено")
        screen_trips(chat_id, user_id, message_id)


@bot.callback_query_handler(func=lambda call: call.data.startswith("rate:"))
def handle_rate_buttons(call: telebot.types.CallbackQuery) -> None:
    """Обновление курса из интернета или переход к ручному вводу."""
    bot.answer_callback_query(call.id)
    action = call.data.split(":", 1)[1]
    chat_id, user_id, message_id = call.message.chat.id, call.from_user.id, call.message.message_id

    trip = db.get_active_trip(user_id)
    if trip is None:
        screen_main(chat_id, user_id, message_id)
        return

    if action == "manual":
        dialogs[user_id] = {"step": STATE_WAIT_RATE, "trip_id": trip["id"]}
        show(
            chat_id,
            f"✍️ Введите курс: сколько {trip['dest_currency']} дают "
            f"за 1 {trip['home_currency']}.\n\n"
            f"Сейчас: <code>{trip['rate']:.4f}</code>",
            keyboards.back_to_menu("✖️ Отмена"),
            message_id,
        )
        return

    try:
        rate = current_api.get_rate(trip["home_currency"], trip["dest_currency"])
    except CurrencyApiError as error:
        show(
            chat_id,
            f"⚠️ {error}\n\nСтарый курс оставлен без изменений.",
            keyboards.rate_menu(),
            message_id,
        )
        return

    db.update_rate(trip["id"], rate, source="api")
    show(chat_id, balance_text(db.get_trip(trip["id"])), keyboards.back_to_menu(), message_id)


@bot.callback_query_handler(func=lambda call: call.data == "expense:undo")
def handle_expense_undo(call: telebot.types.CallbackQuery) -> None:
    """Откатить последний записанный расход."""
    chat_id, user_id, message_id = call.message.chat.id, call.from_user.id, call.message.message_id

    trip = db.get_active_trip(user_id)
    if trip is None:
        bot.answer_callback_query(call.id)
        screen_main(chat_id, user_id, message_id)
        return

    removed = db.delete_last_expense(trip["id"])
    if removed is None:
        bot.answer_callback_query(call.id, "Отменять нечего", show_alert=True)
        return

    bot.answer_callback_query(call.id, "Расход отменён")
    amount = countries.format_amount(removed["amount_dest"], trip["dest_currency"])
    show(
        chat_id,
        f"↩️ Расход {amount} отменён.\n\n{balance_text(trip)}",
        keyboards.back_to_menu(),
        message_id,
    )


# ----------------------------------------------------------------------
# Текстовые сообщения
# ----------------------------------------------------------------------


def finish_trip_creation(chat_id: int, user_id: int, dialog: dict, amount: float) -> None:
    """Создать путешествие: запросить курс и записать всё в базу."""
    home_code, dest_code = dialog["home"], dialog["dest"]
    home_currency = countries.currency_of(home_code)
    dest_currency = countries.currency_of(dest_code)

    waiting = bot.send_message(chat_id, "⏳ Узнаю актуальный курс…")

    try:
        rate = current_api.get_rate(home_currency, dest_currency)
    except CurrencyApiError as error:
        bot.edit_message_text(
            f"⚠️ {error}\n\nПутешествие не создано. Попробуйте ещё раз: /newtrip",
            chat_id,
            waiting.message_id,
            reply_markup=keyboards.main_menu(),
        )
        dialogs.pop(user_id, None)
        return

    trip_id = db.create_trip(
        user_id=user_id,
        home_country=home_code,
        home_currency=home_currency,
        dest_country=dest_code,
        dest_currency=dest_currency,
        rate=rate,
        initial_home=amount,
        rate_source="api",
    )
    dialogs.pop(user_id, None)

    trip = db.get_trip(trip_id)
    bot.edit_message_text(
        f"✅ <b>Путешествие создано</b>\n\n{balance_text(trip)}\n\n"
        f"Теперь просто отправляйте числа — каждое станет расходом в {dest_currency}.",
        chat_id,
        waiting.message_id,
        reply_markup=keyboards.main_menu(),
    )
    logger.info("Пользователь %s создал путешествие %s→%s", user_id, home_code, dest_code)


def apply_manual_rate(chat_id: int, user_id: int, dialog: dict, rate: float) -> None:
    """Записать курс, введённый вручную."""
    try:
        db.update_rate(dialog["trip_id"], rate, source="manual")
    except ValueError as error:
        bot.send_message(chat_id, f"⚠️ {error}", reply_markup=keyboards.main_menu())
        dialogs.pop(user_id, None)
        return

    dialogs.pop(user_id, None)
    trip = db.get_trip(dialog["trip_id"])
    bot.send_message(chat_id, balance_text(trip), reply_markup=keyboards.main_menu())


def record_expense(chat_id: int, user_id: int, amount: float, comment: str | None) -> None:
    """Записать расход в валюте страны пребывания и показать остаток."""
    trip = require_active_trip(chat_id, user_id)
    if trip is None:
        return

    expense = db.add_expense(trip["id"], amount, comment)
    balance = db.get_balance(trip["id"])

    note = f"\n<i>{html.escape(comment)}</i>" if comment else ""
    warning = "\n\n⚠️ Бюджет превышен." if balance["left_dest"] < 0 else ""

    bot.send_message(
        chat_id,
        f"💸 {countries.format_amount(expense['amount_dest'], trip['dest_currency'])}"
        f" = {countries.format_amount(expense['amount_home'], trip['home_currency'])}"
        f"{note}\n\n"
        f"Остаток: <b>"
        f"{countries.format_amount(balance['left_dest'], trip['dest_currency'])}"
        f" / {countries.format_amount(balance['left_home'], trip['home_currency'])}</b>"
        f"{warning}",
        reply_markup=keyboards.after_expense_menu(),
    )


@bot.message_handler(content_types=["text"])
def handle_text(message: telebot.types.Message) -> None:
    """Разобрать обычное сообщение.

    Если пользователь в середине диалога — это ответ мастеру. Иначе любое
    число считается расходом в валюте страны пребывания.
    """
    chat_id, user_id = message.chat.id, message.from_user.id
    parsed = parse_amount(message.text)
    dialog = dialogs.get(user_id)

    if dialog and dialog["step"] == STATE_WAIT_AMOUNT:
        if parsed is None or parsed[0] <= 0:
            bot.send_message(
                chat_id,
                "Нужна сумма числом, например <code>4000</code>.\n"
                "Прервать создание — /cancel",
            )
            return
        finish_trip_creation(chat_id, user_id, dialog, parsed[0])
        return

    if dialog and dialog["step"] == STATE_WAIT_RATE:
        if parsed is None or parsed[0] <= 0:
            bot.send_message(
                chat_id,
                "Курс должен быть положительным числом, например <code>0.0812</code>.\n"
                "Прервать — /cancel",
            )
            return
        apply_manual_rate(chat_id, user_id, dialog, parsed[0])
        return

    if parsed is None:
        bot.send_message(
            chat_id,
            "Не понял сообщение.\n\n"
            "Отправьте число, чтобы записать расход, или выберите пункт меню.",
            reply_markup=keyboards.main_menu(),
        )
        return

    amount, comment = parsed
    if amount <= 0:
        bot.send_message(chat_id, "Сумма расхода должна быть больше нуля.")
        return

    record_expense(chat_id, user_id, amount, comment)


def main() -> None:
    """Точка входа: проверить токен и запустить опрос Telegram."""
    try:
        me = bot.get_me()
    except telebot.apihelper.ApiTelegramException:
        sys.exit(
            "Telegram отклонил токен. Проверьте TELEGRAM_BOT_TOKEN в .env — "
            "он должен быть скопирован от @BotFather целиком."
        )
    except requests.exceptions.RequestException:
        sys.exit("Нет связи с Telegram. Проверьте интернет-соединение.")

    logger.info("База данных: %s", DATABASE_PATH)
    logger.info("Источник курсов: %s", current_api.active_provider())
    logger.info("Бот запущен: @%s. Остановить — Ctrl+C", me.username)

    try:
        bot.infinity_polling(skip_pending=True, timeout=30)
    except KeyboardInterrupt:
        logger.info("Бот остановлен")


if __name__ == "__main__":
    main()
