import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

from scripts.ingest_csvs import ingest_directory


class CsvIngestionTests(unittest.TestCase):
    def test_normalized_filename_collision_fails_before_connecting(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "sales-data.csv").write_text("value\n1\n", encoding="utf-8")
            (root / "sales_data.csv").write_text("value\n2\n", encoding="utf-8")
            with patch("scripts.ingest_csvs.get_engine") as get_engine:
                with self.assertRaisesRegex(ValueError, "table-name collision"):
                    ingest_directory(root)
            get_engine.assert_not_called()

    def test_mid_load_failure_rolls_back_all_tables_and_disposes_engine(self):
        class Transaction:
            def __init__(self):
                self.connection = MagicMock()
                self.rolled_back = False

            def __enter__(self):
                return self.connection

            def __exit__(self, exc_type, exc, traceback):
                self.rolled_back = exc_type is not None

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "first.csv").write_text("value\n1\n", encoding="utf-8")
            (root / "second.csv").write_text("value\n2\n", encoding="utf-8")
            transaction = Transaction()
            engine = MagicMock()
            engine.begin.return_value = transaction

            def fail_second(frame, name, connection, **kwargs):
                if name == "second":
                    raise RuntimeError("simulated table failure")

            with patch("scripts.ingest_csvs.get_engine", return_value=engine), patch.object(
                pd.DataFrame, "to_sql", autospec=True, side_effect=fail_second
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated table failure"):
                    ingest_directory(root)

            self.assertTrue(transaction.rolled_back)
            engine.dispose.assert_called_once()
            self.assertEqual(engine.begin.call_count, 1)


if __name__ == "__main__":
    unittest.main()
