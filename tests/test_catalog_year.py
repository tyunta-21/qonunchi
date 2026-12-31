"""Регрессионный тест для BUG-01: /{lang}/catalog?year=abc падал с 500 (int('abc') в db.catalog).

Запуск: python -m pytest tests/  (или python tests/test_catalog_year.py)
Нужен только стандартный sqlite3, сайт и laws.db не нужны.
"""
import os, sqlite3, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import db  # noqa: E402


def _make_db(path):
    c = sqlite3.connect(path)
    c.executescript("""
CREATE TABLE docs(key INTEGER, lang TEXT, title TEXT, number TEXT, date TEXT, form TEXT, active INTEGER, year INTEGER,
                  PRIMARY KEY(key, lang));
CREATE VIRTUAL TABLE doc_fts USING fts5(title, number, content='');
INSERT INTO docs VALUES(1, 'uz', 'Birinchi', '1', '01.01.2020', 'Закон', 1, 2020);
INSERT INTO docs VALUES(2, 'uz', 'Ikkinchi', '2', '01.01.2021', 'Закон', 1, 2021);
""")
    c.commit(); c.close()


def _setup():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "t.db")
    _make_db(path)
    db.DB_PATH = path
    db._local.c = None


def test_clean_year():
    assert db.clean_year("2021") == 2021
    assert db.clean_year(" 2020 ") == 2020
    for bad in ("abc", "", None, "20.21", "-1", "2021abc", "²⁰²¹", "1' OR 1=1"):
        assert db.clean_year(bad) is None, bad


def test_catalog_bad_year_does_not_crash():
    _setup()
    rows, total = db.catalog("uz", status="all", year="abc")
    assert total == 2          # неверный год — фильтр не применяется


def test_catalog_good_year_filters():
    _setup()
    rows, total = db.catalog("uz", status="all", year="2021")
    assert total == 1 and rows[0]["key"] == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
