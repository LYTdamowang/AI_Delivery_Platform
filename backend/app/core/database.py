"""数据库会话管理器（SQLite WAL + 外键强约束 + 短事务纪律 + Alembic 程序化迁移）。"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import storage_manager

_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _configure_sqlite_pragmas(target_engine: Engine) -> None:
    """为 SQLite 每个新连接启用 WAL、外键强约束与锁等待超时。"""

    @event.listens_for(target_engine, "connect")
    def _on_connect(dbapi_conn, _connection_record) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


class DatabaseManager:
    """管理可安全重绑（支持 DATA_ROOT 切换）的 SQLAlchemy 2.0 引擎与会话工厂。"""

    def __init__(self) -> None:
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None
        self._bound_db_path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self._bound_db_path or storage_manager.db_path

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    def bind(self, db_path: Path | None = None) -> Engine:
        """绑定（或重新绑定）数据库文件路径。"""
        target = (db_path or storage_manager.db_path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if self._engine is not None and self._bound_db_path == target:
            return self._engine
        self.dispose()
        url = f"sqlite:///{target.as_posix()}"
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 5.0},
            future=True,
        )
        _configure_sqlite_pragmas(engine)
        self._engine = engine
        self._session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        self._bound_db_path = target
        return engine

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            return self.bind()
        return self._engine

    @property
    def session_factory(self) -> sessionmaker[Session]:
        if self._session_factory is None:
            self.bind()
        assert self._session_factory is not None
        return self._session_factory

    def dispose(self) -> None:
        """释放引擎连接池（Windows 切换 DATA_ROOT 前必须调用以释放文件句柄）。"""
        if self._engine is not None:
            self._engine.dispose()
        self._engine = None
        self._session_factory = None
        self._bound_db_path = None

    def run_migrations(self) -> None:
        """通过 Alembic 执行 upgrade head，保证 11 张表与索引严格一致。"""
        alembic_ini = _BACKEND_ROOT / "alembic.ini"
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(_BACKEND_ROOT / "migrations"))
        cfg.set_main_option("sqlalchemy.url", self.database_url)
        # 在执行 Alembic 前确保目标目录存在且不占用写锁
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """短事务上下文管理器：离开即关闭连接，严禁持锁 await 外部子进程。"""
        db = self.session_factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


db_manager = DatabaseManager()


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求使用独立短生命周期会话。"""
    with db_manager.session() as db:
        yield db
