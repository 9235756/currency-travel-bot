"""Тесты слоя хранения. Работают на временном файле БД, сеть не трогают."""

import os
import tempfile
import unittest

from database import Database


class DatabaseTestCase(unittest.TestCase):
    """Общая подготовка: свежая база в temp-файле на каждый тест."""

    def setUp(self):
        handle, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        os.unlink(self.db_path)
        self.db = Database(self.db_path)

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _make_trip(self, rate=0.0872, initial_home=4000.0):
        """Создать типовое путешествие Россия → Китай."""
        return self.db.create_trip(
            user_id=1,
            home_country="RU",
            home_currency="RUB",
            dest_country="CN",
            dest_currency="CNY",
            rate=rate,
            initial_home=initial_home,
            rate_source="api",
        )


class TestSchema(DatabaseTestCase):
    """Создание базы."""

    def test_database_file_is_created(self):
        self.assertTrue(os.path.exists(self.db_path))

    def test_second_init_does_not_wipe_data(self):
        trip_id = self._make_trip()
        Database(self.db_path)
        self.assertIsNotNone(self.db.get_trip(trip_id))


class TestTrips(DatabaseTestCase):
    """Создание путешествий и переключение активного."""

    def test_create_trip_returns_id(self):
        self.assertIsInstance(self._make_trip(), int)

    def test_created_trip_stores_currencies(self):
        trip = self.db.get_trip(self._make_trip())
        self.assertEqual(trip["home_currency"], "RUB")
        self.assertEqual(trip["dest_currency"], "CNY")

    def test_initial_destination_amount_is_converted_by_rate(self):
        trip = self.db.get_trip(self._make_trip(rate=0.0872, initial_home=4000.0))
        self.assertAlmostEqual(trip["initial_dest"], 348.8, places=4)

    def test_new_trip_becomes_active(self):
        trip_id = self._make_trip()
        self.assertEqual(self.db.get_active_trip(1)["id"], trip_id)

    def test_creating_second_trip_switches_active(self):
        self._make_trip()
        second_id = self._make_trip()
        self.assertEqual(self.db.get_active_trip(1)["id"], second_id)

    def test_switch_active_trip_back(self):
        first_id = self._make_trip()
        self._make_trip()
        self.db.set_active_trip(1, first_id)
        self.assertEqual(self.db.get_active_trip(1)["id"], first_id)

    def test_no_active_trip_for_unknown_user(self):
        self.assertIsNone(self.db.get_active_trip(999))

    def test_list_trips_returns_newest_first(self):
        first_id = self._make_trip()
        second_id = self._make_trip()
        ids = [trip["id"] for trip in self.db.list_trips(1)]
        self.assertEqual(ids, [second_id, first_id])

    def test_list_trips_of_other_user_is_empty(self):
        self._make_trip()
        self.assertEqual(self.db.list_trips(2), [])

    def test_get_missing_trip_returns_none(self):
        self.assertIsNone(self.db.get_trip(4242))

    def test_switch_to_foreign_trip_is_rejected(self):
        trip_id = self._make_trip()
        with self.assertRaises(ValueError):
            self.db.set_active_trip(2, trip_id)


class TestExpenses(DatabaseTestCase):
    """Запись расходов и пересчёт баланса."""

    def test_expense_is_converted_to_home_currency(self):
        trip_id = self._make_trip(rate=0.0872, initial_home=4000.0)
        expense = self.db.add_expense(trip_id, 50.0)
        self.assertAlmostEqual(expense["amount_home"], 50.0 / 0.0872, places=4)

    def test_expense_reduces_balance_in_both_currencies(self):
        trip_id = self._make_trip(rate=0.0872, initial_home=4000.0)
        self.db.add_expense(trip_id, 50.0)
        balance = self.db.get_balance(trip_id)
        self.assertAlmostEqual(balance["left_dest"], 348.8 - 50.0, places=4)
        self.assertAlmostEqual(balance["left_home"], 4000.0 - 50.0 / 0.0872, places=4)

    def test_balance_of_untouched_trip_equals_initial(self):
        trip_id = self._make_trip(initial_home=4000.0)
        balance = self.db.get_balance(trip_id)
        self.assertAlmostEqual(balance["spent_dest"], 0.0)
        self.assertAlmostEqual(balance["left_home"], 4000.0, places=4)

    def test_several_expenses_are_summed(self):
        trip_id = self._make_trip(rate=0.1, initial_home=1000.0)
        self.db.add_expense(trip_id, 10.0)
        self.db.add_expense(trip_id, 25.0)
        self.assertAlmostEqual(self.db.get_balance(trip_id)["spent_dest"], 35.0, places=4)

    def test_balance_can_go_negative(self):
        trip_id = self._make_trip(rate=0.1, initial_home=1000.0)
        self.db.add_expense(trip_id, 500.0)
        self.assertLess(self.db.get_balance(trip_id)["left_dest"], 0)

    def test_zero_expense_is_rejected(self):
        trip_id = self._make_trip()
        with self.assertRaises(ValueError):
            self.db.add_expense(trip_id, 0)

    def test_negative_expense_is_rejected(self):
        trip_id = self._make_trip()
        with self.assertRaises(ValueError):
            self.db.add_expense(trip_id, -10)

    def test_expense_for_missing_trip_is_rejected(self):
        with self.assertRaises(ValueError):
            self.db.add_expense(4242, 10)

    def test_history_returns_newest_first(self):
        trip_id = self._make_trip()
        self.db.add_expense(trip_id, 10.0)
        self.db.add_expense(trip_id, 20.0)
        amounts = [row["amount_dest"] for row in self.db.list_expenses(trip_id)]
        self.assertEqual(amounts, [20.0, 10.0])

    def test_history_respects_limit(self):
        trip_id = self._make_trip()
        for amount in (1.0, 2.0, 3.0):
            self.db.add_expense(trip_id, amount)
        self.assertEqual(len(self.db.list_expenses(trip_id, limit=2)), 2)

    def test_expenses_of_other_trip_are_not_mixed(self):
        first_id = self._make_trip()
        second_id = self._make_trip()
        self.db.add_expense(first_id, 10.0)
        self.assertEqual(self.db.list_expenses(second_id), [])

    def test_expense_remembers_rate_used(self):
        trip_id = self._make_trip(rate=0.0872)
        expense = self.db.add_expense(trip_id, 50.0)
        self.assertAlmostEqual(expense["rate_used"], 0.0872)

    def test_delete_last_expense_restores_balance(self):
        trip_id = self._make_trip(rate=0.1, initial_home=1000.0)
        self.db.add_expense(trip_id, 30.0)
        self.db.delete_last_expense(trip_id)
        self.assertAlmostEqual(self.db.get_balance(trip_id)["spent_dest"], 0.0)

    def test_delete_last_expense_on_empty_history_returns_none(self):
        trip_id = self._make_trip()
        self.assertIsNone(self.db.delete_last_expense(trip_id))


class TestRateUpdate(DatabaseTestCase):
    """Изменение курса уже созданного путешествия."""

    def test_update_rate_changes_trip(self):
        trip_id = self._make_trip(rate=0.1)
        self.db.update_rate(trip_id, 0.2, source="manual")
        trip = self.db.get_trip(trip_id)
        self.assertAlmostEqual(trip["rate"], 0.2)
        self.assertEqual(trip["rate_source"], "manual")

    def test_new_expense_uses_updated_rate(self):
        trip_id = self._make_trip(rate=0.1, initial_home=1000.0)
        self.db.update_rate(trip_id, 0.2, source="manual")
        expense = self.db.add_expense(trip_id, 10.0)
        self.assertAlmostEqual(expense["amount_home"], 50.0, places=4)

    def test_old_expenses_keep_their_rate(self):
        trip_id = self._make_trip(rate=0.1, initial_home=1000.0)
        self.db.add_expense(trip_id, 10.0)
        self.db.update_rate(trip_id, 0.2, source="manual")
        self.assertAlmostEqual(
            self.db.get_balance(trip_id)["spent_home"], 100.0, places=4
        )

    def test_zero_rate_is_rejected(self):
        trip_id = self._make_trip()
        with self.assertRaises(ValueError):
            self.db.update_rate(trip_id, 0, source="manual")

    def test_creating_trip_with_zero_rate_is_rejected(self):
        with self.assertRaises(ValueError):
            self._make_trip(rate=0)


if __name__ == "__main__":
    unittest.main()
