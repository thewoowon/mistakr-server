"""케이스 테이블 보정 및 초기 데이터 시드.

- Alembic 이 없으므로, 기존 DB 에 새로 추가된 컬럼이 없으면 ALTER TABLE 로 추가한다.
- 케이스 테이블이 비어 있으면 app/db/seed/cases.json 으로 채운다.
  (Railway 처럼 재배포 시 SQLite 가 초기화될 수 있는 환경에서도 항상 데이터가 존재하도록)
"""
import json
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models.case import Case

SEED_FILE = Path(__file__).parent / "seed" / "cases.json"

# (컬럼명, SQLite 타입, PostgreSQL 타입)
_CASE_COLUMNS = [
    ("korean_name", "VARCHAR", "VARCHAR"),
    ("is_premium", "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT false"),
    ("lessons", "JSON", "JSON"),
]

_SEED_FIELDS = (
    "id", "company_name", "korean_name", "industry", "founded_year", "failed_year",
    "country", "one_liner", "description", "logo_url", "failure_types",
    "total_funding", "is_premium", "nodes", "edges", "key_lessons", "lessons",
)


def ensure_case_columns(engine: Engine) -> None:
    table = Case.__tablename__
    existing = {c["name"] for c in inspect(engine).get_columns(table)}
    is_pg = engine.dialect.name == "postgresql"
    with engine.begin() as conn:
        for name, sqlite_type, pg_type in _CASE_COLUMNS:
            if name not in existing:
                col_type = pg_type if is_pg else sqlite_type
                # "case" 는 SQL 예약어라 반드시 따옴표로 감싼다
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {name} {col_type}'))
                print(f"[seed] added column {table}.{name}")


def seed_cases_if_empty(engine: Engine) -> int:
    with Session(engine) as db:
        if db.query(Case.id).first() is not None:
            return 0

        records = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        for record in records:
            db.add(Case(**{k: record.get(k) for k in _SEED_FIELDS}))
        db.commit()

        # 명시적 id 로 넣었으므로 PostgreSQL 시퀀스를 맞춰 준다
        if engine.dialect.name == "postgresql":
            db.execute(text(
                f"SELECT setval(pg_get_serial_sequence('\"{Case.__tablename__}\"', 'id'), "
                f"(SELECT MAX(id) FROM \"{Case.__tablename__}\"))"
            ))
            db.commit()

        print(f"[seed] inserted {len(records)} cases")
        return len(records)
