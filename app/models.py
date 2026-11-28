from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

# Money is stored as NUMERIC(14,2) and handled as Decimal in Python: never float.
Money = Numeric(14, 2, asdecimal=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Status:
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EDITABLE = (DRAFT, REJECTED)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Supabase Auth user id (auth.users.id). Set when AUTH_BACKEND=supabase.
    auth_user_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # Only used when AUTH_BACKEND=local; with Supabase Auth the hash lives in Supabase, not here.
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_creator: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_approver: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    @property
    def roles(self) -> list[str]:
        r = []
        if self.is_creator:
            r.append("Creator")
        if self.is_approver:
            r.append("Approver")
        return r


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    # The duplicate check lives in the database itself, not only in Python.
    __table_args__ = (UniqueConstraint("po_number", name="uq_purchase_orders_po_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Nullable so a draft from an unreadable scan can exist before the user types the number.
    # NULLs do not collide under a UNIQUE constraint (Postgres and SQLite).
    po_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    po_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    vendor_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    document_total: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=Status.DRAFT, nullable=False, index=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)

    # "text_layer" | "manual"; why the PDF could not be read is kept in extraction_note
    extraction_method: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    extraction_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    pdf_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pdf_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    creator: Mapped[User] = relationship()
    line_items: Mapped[list["LineItem"]] = relationship(
        back_populates="po", cascade="all, delete-orphan", order_by="LineItem.position"
    )
    history: Mapped[list["ActionHistory"]] = relationship(
        back_populates="po", order_by="ActionHistory.id"
    )


class LineItem(Base):
    __tablename__ = "line_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3, asdecimal=True))
    unit_price: Mapped[Decimal | None] = mapped_column(Money)
    line_total: Mapped[Decimal | None] = mapped_column(Money)

    po: Mapped[PurchaseOrder] = relationship(back_populates="line_items")


class ActionHistory(Base):
    """Append-only. There is no API or UI to edit or delete these rows."""

    __tablename__ = "action_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    remark: Mapped[str | None] = mapped_column(Text)
    # Server time, always UTC. Never taken from the client.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    po: Mapped[PurchaseOrder] = relationship(back_populates="history")
    actor: Mapped[User] = relationship()
