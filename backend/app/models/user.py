from enum import StrEnum

from sqlalchemy import Enum, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import MYSQL_TABLE_OPTIONS, Base, TimestampMixin, UUIDPrimaryKeyMixin

# Case-insensitive, accent-sensitive collation: the unique index on ``username`` rejects
# names that differ only in letter case, and equality lookups ignore case.
USERNAME_COLLATION = "utf8mb4_0900_as_ci"


class UserRole(StrEnum):
    ADMIN = "ADMIN"
    DEVELOPER = "DEVELOPER"
    VIEWER = "VIEWER"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    username: Mapped[str] = mapped_column(String(64, collation=USERNAME_COLLATION), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            native_enum=False,
            create_constraint=True,
            length=16,
            validate_strings=True,
        )
    )
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("1"))
