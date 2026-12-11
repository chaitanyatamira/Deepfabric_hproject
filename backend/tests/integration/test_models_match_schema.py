"""The ORM must describe exactly the columns the migrations create."""
from sqlalchemy import text

from app.db.models import Base


def test_every_model_matches_its_table(engine):
    with engine.connect() as conn:
        db = conn.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = DATABASE()"
        )).all()
    actual: dict[str, set[str]] = {}
    for table, column in db:
        actual.setdefault(table, set()).add(column)

    mapped = {t.name: {c.name for c in t.columns} for t in Base.metadata.sorted_tables}
    assert set(mapped) == set(actual) - {"alembic_version"}
    for table, cols in mapped.items():
        assert cols == actual[table], f"{table}: model-only {cols - actual[table]}, db-only {actual[table] - cols}"
