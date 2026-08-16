"""Слой хранения на SQLite.

Здесь и только здесь бот ходит в базу. Модуль ничего не печатает, не знает
про Telegram и не ходит в сеть: он принимает числа и возвращает словари.

Схема из трёх таблиц:

* ``users``    — какое путешествие сейчас активно у пользователя;
* ``trips``    — страны, валюты, зафиксированный курс и стартовый бюджет;
* ``expenses`` — расходы в валюте страны пребывания.

Баланс отдельным полем не хранится: он всегда считается как «стартовая
сумма минус сумма расходов». Так значение не может разъехаться с историей.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime

# Курс хранится как «сколько единиц валюты назначения дают за 1 единицу
# домашней валюты». Например, для RUB → CNY это примерно 0.087.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    active_trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS trips (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    home_country    TEXT    NOT NULL,
    home_currency   TEXT    NOT NULL,
    dest_country    TEXT    NOT NULL,
    dest_currency   TEXT    NOT NULL,
    rate            REAL    NOT NULL,
    rate_source     TEXT    NOT NULL DEFAULT 'api',
    rate_updated_at TEXT    NOT NULL,
    initial_home    REAL    NOT NULL,
    initial_dest    REAL    NOT NULL,
    created_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id     INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    amount_dest REAL    NOT NULL,
    amount_home REAL    NOT NULL,
    rate_used   REAL    NOT NULL,
    comment     TEXT,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trips_user     ON trips(user_id);
CREATE INDEX IF NOT EXISTS idx_expenses_trip  ON expenses(trip_id);
"""


def _now() -> str:
    """Текущее время в ISO-формате с точностью до секунд."""
    return datetime.now().isoformat(sep=" ", timespec="seconds")


class Database:
    """Хранилище путешествий и расходов.

    Соединение не держится открытым: каждая операция открывает его заново.
    Для бота с десятками сообщений в минуту этого более чем достаточно,
    зато нет проблем с потоками pyTelegramBotAPI.
    """

    def __init__(self, path: str = "travel_bot.db") -> None:
        """Открыть (и при необходимости создать) базу по указанному пути."""
        self.path = path
        with self._connect() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        """Соединение с включёнными внешними ключами и доступом по имени поля."""
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    # ------------------------------------------------------------------
    # Путешествия
    # ------------------------------------------------------------------

    def create_trip(
        self,
        user_id: int,
        home_country: str,
        home_currency: str,
        dest_country: str,
        dest_currency: str,
        rate: float,
        initial_home: float,
        rate_source: str = "api",
    ) -> int:
        """Создать путешествие и сразу сделать его активным.

        Args:
            user_id: Telegram ID путешественника.
            home_country: код страны выезда (ISO 3166-1 alpha-2).
            home_currency: код домашней валюты (ISO 4217).
            dest_country: код страны назначения.
            dest_currency: код валюты страны назначения.
            rate: сколько единиц валюты назначения дают за 1 домашнюю.
            initial_home: стартовый бюджет в домашней валюте.
            rate_source: откуда взят курс — "api" или "manual".

        Returns:
            Идентификатор созданного путешествия.

        Raises:
            ValueError: курс или бюджет не положительные.
        """
        if rate <= 0:
            raise ValueError("Курс должен быть больше нуля")
        if initial_home <= 0:
            raise ValueError("Стартовая сумма должна быть больше нуля")

        timestamp = _now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO trips (
                    user_id, home_country, home_currency,
                    dest_country, dest_currency,
                    rate, rate_source, rate_updated_at,
                    initial_home, initial_dest, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    home_country.upper(),
                    home_currency.upper(),
                    dest_country.upper(),
                    dest_currency.upper(),
                    rate,
                    rate_source,
                    timestamp,
                    initial_home,
                    initial_home * rate,
                    timestamp,
                ),
            )
            trip_id = cursor.lastrowid
            connection.execute(
                """
                INSERT INTO users (user_id, active_trip_id) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET active_trip_id = excluded.active_trip_id
                """,
                (user_id, trip_id),
            )
        return trip_id

    def get_trip(self, trip_id: int) -> dict | None:
        """Вернуть путешествие по идентификатору или None, если его нет."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM trips WHERE id = ?", (trip_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_trips(self, user_id: int) -> list[dict]:
        """Вернуть все путешествия пользователя, новые сверху."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM trips WHERE user_id = ? ORDER BY id DESC", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_active_trip(self, user_id: int) -> dict | None:
        """Вернуть активное путешествие пользователя или None."""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT trips.* FROM users
                JOIN trips ON trips.id = users.active_trip_id
                WHERE users.user_id = ?
                """,
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def set_active_trip(self, user_id: int, trip_id: int) -> None:
        """Сделать путешествие активным.

        Raises:
            ValueError: путешествия нет или оно принадлежит другому человеку.
        """
        trip = self.get_trip(trip_id)
        if trip is None or trip["user_id"] != user_id:
            raise ValueError("Путешествие не найдено")

        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users (user_id, active_trip_id) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET active_trip_id = excluded.active_trip_id
                """,
                (user_id, trip_id),
            )

    def delete_trip(self, user_id: int, trip_id: int) -> None:
        """Удалить путешествие вместе с его расходами.

        Raises:
            ValueError: путешествия нет или оно чужое.
        """
        trip = self.get_trip(trip_id)
        if trip is None or trip["user_id"] != user_id:
            raise ValueError("Путешествие не найдено")

        with self._connect() as connection:
            connection.execute("DELETE FROM expenses WHERE trip_id = ?", (trip_id,))
            connection.execute(
                "UPDATE users SET active_trip_id = NULL WHERE active_trip_id = ?",
                (trip_id,),
            )
            connection.execute("DELETE FROM trips WHERE id = ?", (trip_id,))

    def update_rate(self, trip_id: int, rate: float, source: str = "api") -> None:
        """Заменить курс путешествия.

        Уже записанные расходы не пересчитываются: они хранят курс, по
        которому были совершены.

        Raises:
            ValueError: курс не положительный или путешествия нет.
        """
        if rate <= 0:
            raise ValueError("Курс должен быть больше нуля")
        if self.get_trip(trip_id) is None:
            raise ValueError("Путешествие не найдено")

        with self._connect() as connection:
            connection.execute(
                "UPDATE trips SET rate = ?, rate_source = ?, rate_updated_at = ? WHERE id = ?",
                (rate, source, _now(), trip_id),
            )

    # ------------------------------------------------------------------
    # Расходы
    # ------------------------------------------------------------------

    def add_expense(
        self, trip_id: int, amount_dest: float, comment: str | None = None
    ) -> dict:
        """Записать расход в валюте страны пребывания.

        Args:
            trip_id: путешествие, к которому относится расход.
            amount_dest: сумма в валюте страны назначения.
            comment: необязательная заметка.

        Returns:
            Словарь с полями записанного расхода, включая сумму в домашней
            валюте и курс, по которому она посчитана.

        Raises:
            ValueError: сумма не положительная или путешествия нет.
        """
        if amount_dest <= 0:
            raise ValueError("Сумма расхода должна быть больше нуля")

        trip = self.get_trip(trip_id)
        if trip is None:
            raise ValueError("Путешествие не найдено")

        rate = trip["rate"]
        amount_home = amount_dest / rate
        timestamp = _now()

        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO expenses (trip_id, amount_dest, amount_home, rate_used, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (trip_id, amount_dest, amount_home, rate, comment, timestamp),
            )
            expense_id = cursor.lastrowid

        return {
            "id": expense_id,
            "trip_id": trip_id,
            "amount_dest": amount_dest,
            "amount_home": amount_home,
            "rate_used": rate,
            "comment": comment,
            "created_at": timestamp,
        }

    def list_expenses(self, trip_id: int, limit: int = 20) -> list[dict]:
        """Вернуть последние расходы путешествия, новые сверху."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM expenses WHERE trip_id = ? ORDER BY id DESC LIMIT ?",
                (trip_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_last_expense(self, trip_id: int) -> dict | None:
        """Удалить последний расход путешествия.

        Returns:
            Удалённая запись или None, если история пуста.
        """
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM expenses WHERE trip_id = ? ORDER BY id DESC LIMIT 1",
                (trip_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute("DELETE FROM expenses WHERE id = ?", (row["id"],))
        return dict(row)

    def get_balance(self, trip_id: int) -> dict:
        """Посчитать остаток по путешествию.

        Returns:
            Словарь с ключами ``spent_dest``, ``spent_home``, ``left_dest``,
            ``left_home`` и ``expenses_count``. Остаток может быть
            отрицательным — бот не запрещает перерасход, только предупреждает.

        Raises:
            ValueError: путешествия нет.
        """
        trip = self.get_trip(trip_id)
        if trip is None:
            raise ValueError("Путешествие не найдено")

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    COALESCE(SUM(amount_dest), 0) AS spent_dest,
                    COALESCE(SUM(amount_home), 0) AS spent_home,
                    COUNT(*)                      AS expenses_count
                FROM expenses WHERE trip_id = ?
                """,
                (trip_id,),
            ).fetchone()

        return {
            "spent_dest": row["spent_dest"],
            "spent_home": row["spent_home"],
            "left_dest": trip["initial_dest"] - row["spent_dest"],
            "left_home": trip["initial_home"] - row["spent_home"],
            "expenses_count": row["expenses_count"],
        }
