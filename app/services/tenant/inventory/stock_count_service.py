from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json

from sqlalchemy import func, inspect

from app.errors import ConflictError, NotFoundError, ValidationError
from app.services.common.audit_actions import AuditAction
from app.services.common.audit_modules import AuditModule
from app.services.common.audit_service import AuditService
from app.services.tenant.inventory.product_unit_conversion_service import (
    ProductUnitConversionService,
)
from app.models import (
    InventoryBatch,
    InventoryMovement,
    Product,
    ProductCode,
    StockBalance,
    StockAdjustment,
    StockCount,
    StockCountItem,
    StockCountScopeProduct,
    User,
    Warehouse,
)
from app.schemas import (
    AddDiscoveredStockCountItemRequest,
    CreateStockCountRequest,
    UpdateStockCountItemRequest,
)
from app.serializers import serialize_stock_count, serialize_stock_count_summary


FOURPLACES = Decimal("0.0001")
OPEN_STATUS = "open"
COMPLETED_STATUS = "completed"
CANCELLED_STATUS = "cancelled"
SUPERSEDED_STATUS = "superseded"

LIFECYCLE_COUNTING = "counting"
LIFECYCLE_AWAITING_POSTING = "awaiting_posting"
LIFECYCLE_POSTED = "posted"
LIFECYCLE_COMPLETED = "completed"
LIFECYCLE_CANCELLED = "cancelled"
LIFECYCLE_SUPERSEDED = "superseded"

STOCK_COUNT_SOURCE = "stock_count"
POSTED_ADJUSTMENT_STATUS = "posted"

SUPPORTED_LIFECYCLES = {
    LIFECYCLE_COUNTING,
    LIFECYCLE_AWAITING_POSTING,
    LIFECYCLE_POSTED,
    LIFECYCLE_COMPLETED,
    LIFECYCLE_CANCELLED,
    LIFECYCLE_SUPERSEDED,
}


class StockCountQueryError(ValueError):
    pass


@dataclass(frozen=True)
class StockCountListFilters:
    page: int = 1
    per_page: int = 25
    status: str | None = None
    lifecycle: str | None = None
    warehouse_id: str | None = None
    date_from: date | None = None
    date_to: date | None = None

    @classmethod
    def from_query(cls, args) -> "StockCountListFilters":
        status = _optional_text(args.get("status"))
        if status and status not in {
            OPEN_STATUS,
            COMPLETED_STATUS,
            CANCELLED_STATUS,
            SUPERSEDED_STATUS,
        }:
            raise StockCountQueryError(
                "status is not supported."
            )

        lifecycle = _optional_text(
            args.get("lifecycle")
        )
        if (
            lifecycle
            and lifecycle not in SUPPORTED_LIFECYCLES
        ):
            raise StockCountQueryError(
                "lifecycle is not supported."
            )

        if status and lifecycle:
            raise StockCountQueryError(
                "status and lifecycle cannot be used together."
            )

        return cls(
            page=_positive_int(args.get("page"), "page", 1),
            per_page=_positive_int(args.get("per_page"), "per_page", 25),
            status=status,
            lifecycle=lifecycle,
            warehouse_id=_optional_text(args.get("warehouse_id")),
            date_from=_parse_date(args.get("date_from"), "date_from"),
            date_to=_parse_date(args.get("date_to"), "date_to"),
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _d(value) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _q4(value) -> Decimal:
    return _d(value).quantize(FOURPLACES, rounding=ROUND_HALF_UP)


def _positive_int(value, field_name: str, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise StockCountQueryError(
            f"{field_name} must be a positive integer."
        ) from exc
    if parsed <= 0:
        raise StockCountQueryError(f"{field_name} must be a positive integer.")
    return parsed


def _optional_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_date(value, field_name: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise StockCountQueryError(
            f"{field_name} must be a valid date in YYYY-MM-DD format."
        ) from exc


def _day_start(value: date) -> datetime:
    return datetime.combine(value, time.min)


def _day_end(value: date) -> datetime:
    return datetime.combine(value, time.max)


def _pagination(page: int, per_page: int, total: int) -> dict:
    pages = (total + per_page - 1) // per_page if total else 0
    return {
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": pages,
        "has_prev": page > 1,
        "has_next": page < pages,
    }


def _json_safe(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def _fingerprint(request: CreateStockCountRequest) -> str:
    payload = _json_safe(asdict(request))
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class StockCountService:
    def __init__(self, session):
        self.session = session

    def create_stock_count(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        started_by: str,
        request: CreateStockCountRequest,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError("Authenticated user is not assigned to a branch.")

        fingerprint = _fingerprint(request)
        existing = self._existing_by_idempotency_key(
            tenant_id=tenant_id,
            idempotency_key=request.idempotency_key,
        )
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise ConflictError(
                    "idempotency_key was already used for a different stock count."
                )
            return existing

        now = _now()
        try:
            warehouse = self._require_warehouse(
                tenant_id=tenant_id,
                branch_id=branch_id,
                warehouse_id=request.warehouse_id,
            )

            recount_source = None

            if request.recount_of_stock_count_id:
                recount_source = self._validate_recount_source(
                    tenant_id=tenant_id,
                    branch_id=branch_id,
                    warehouse_id=str(warehouse.id),
                    source_count_id=(
                        request.recount_of_stock_count_id
                    ),
                    product_ids=list(
                        request.product_ids
                    ),
                    count_mode=request.count_mode,
                )

            self._ensure_no_open_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                warehouse_id=str(warehouse.id),
            )
            products = self._load_products(
                tenant_id=tenant_id,
                product_ids=list(request.product_ids),
            )
            rows = self._snapshot_rows(
                tenant_id=tenant_id,
                branch_id=branch_id,
                warehouse_id=str(warehouse.id),
                selected_products=products,
            )
            if not rows and not request.product_ids:
                raise ValidationError(
                    "Stock count scope has no countable stock lines."
                )

            count = StockCount(
                tenant_id=tenant_id,
                branch_id=branch_id,
                warehouse_id=str(warehouse.id),
                count_number="PENDING",
                idempotency_key=request.idempotency_key,
                request_fingerprint=fingerprint,
                scope_type="selected" if request.product_ids else "full",
                count_mode=request.count_mode,
                status=OPEN_STATUS,
                snapshot_at=now,
                started_at=now,
                started_by=started_by,
                recount_of_stock_count_id=(
                    str(recount_source.id)
                    if recount_source
                    else None
                ),
                notes=request.notes,
                created_at=now,
                updated_at=now,
            )
            self.session.add(count)
            self.session.flush()
            count.count_number = self._count_number(count, now)

            for product_id in request.product_ids:
                self.session.add(
                    StockCountScopeProduct(
                        stock_count_id=str(count.id),
                        product_id=product_id,
                        created_at=now,
                        updated_at=now,
                    )
                )

            for line_number, row in enumerate(rows, start=1):
                self.session.add(
                    StockCountItem(
                        stock_count_id=str(count.id),
                        product_id=str(row["product"].id),
                        batch_id=str(row["batch"].id) if row["batch"] else None,
                        source_type="snapshot",
                        line_number=line_number,
                        snapshot_quantity=_q4(row["quantity"]),
                        expected_quantity=_q4(row["quantity"]),
                        created_at=now,
                        updated_at=now,
                    )
                )

            AuditService().log(
                module=AuditModule.INVENTORY,
                action=AuditAction.INVENTORY_COUNT_STARTED,
                entity_type="stock_count",
                tenant_id=tenant_id,
                entity_id=str(count.id),
                user_id=started_by,
                branch_id=branch_id,
                new_values={
                    "status": OPEN_STATUS,
                },
                details={
                    "count_number": count.count_number,
                    "warehouse_id": str(count.warehouse_id),
                    "scope_type": count.scope_type,
                    "count_mode": count.count_mode,
                    "recount_of_stock_count_id": (
                        str(recount_source.id)
                        if recount_source
                        else None
                    ),
                    "recount_of_count_number": (
                        recount_source.count_number
                        if recount_source
                        else None
                    ),
                },
                commit=False,
            )

            self.session.commit()
            return count
        except Exception:
            self.session.rollback()
            raise

    def add_discovered_item(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        counted_by: str,
        request: AddDiscoveredStockCountItemRequest,
    ) -> StockCountItem:
        """
        Add a physical stock line discovered during an open stock count.

        Discovered lines represent stock physically observed by the counter
        that was not represented by an appropriate snapshot line.

        For batch- or expiry-tracked products, physical identity is determined
        by product + normalized batch number + expiry date within the count.

        Non-batch/non-expiry products must use their existing snapshot line
        rather than creating arbitrary duplicate discovered lines.
        """

        if not branch_id:
            raise ValidationError(
                "Authenticated user is not assigned to a branch."
            )

        now = _now()

        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )
            self._ensure_open(count)

            products = self._load_products(
                tenant_id=tenant_id,
                product_ids=[request.product_id],
            )
            product = products[request.product_id]

            if count.scope_type == "selected":
                scope_member = (
                    self.session.query(
                        StockCountScopeProduct.id
                    )
                    .filter(
                        StockCountScopeProduct.stock_count_id
                        == str(count.id),
                        StockCountScopeProduct.product_id
                        == str(product.id),
                    )
                    .first()
                )

                if not scope_member:
                    raise ValidationError(
                        "This product is outside the "
                        "selected Stock Count scope."
                    )

            tracks_batches = bool(product.track_batches)
            tracks_expiry = bool(product.track_expiry)

            batch_number = (
                request.batch_number.strip()
                if request.batch_number
                else None
            )
            expiry_date = request.expiry_date

            if tracks_batches and not batch_number:
                raise ValidationError(
                    "batch_number is required for this product."
                )

            if tracks_expiry and expiry_date is None:
                raise ValidationError(
                    "expiry_date is required for this product."
                )

            if not tracks_batches and batch_number:
                raise ValidationError(
                    "batch_number is not allowed for a product "
                    "that does not track batches."
                )

            if not tracks_expiry and expiry_date is not None:
                raise ValidationError(
                    "expiry_date is not allowed for a product "
                    "that does not track expiry."
                )

            existing_lines = (
                self.session.query(StockCountItem)
                .filter(
                    StockCountItem.stock_count_id == str(count.id),
                    StockCountItem.product_id == str(product.id),
                )
                .with_for_update()
                .all()
            )

            if count.scope_type == "selected":
                scope_product = (
                    self.session.query(
                        StockCountScopeProduct
                    )
                    .filter(
                        StockCountScopeProduct.stock_count_id
                        == str(count.id),
                        StockCountScopeProduct.product_id
                        == str(product.id),
                    )
                    .with_for_update()
                    .first()
                )

                if scope_product:
                    scope_product.no_stock_confirmed_at = None
                    scope_product.no_stock_confirmed_by = None
                    scope_product.updated_at = now

            if not tracks_batches and not tracks_expiry:
                if existing_lines:
                    raise ConflictError(
                        "This product already has a stock count line. "
                        "Update the existing line instead."
                    )

            else:
                normalized_batch = (
                    batch_number.casefold()
                    if batch_number
                    else None
                )

                for existing in existing_lines:
                    existing_batch = (
                        existing.observed_batch_number
                        if existing.source_type == "discovered"
                        else None
                    )
                    existing_expiry = (
                        existing.observed_expiry_date
                        if existing.source_type == "discovered"
                        else None
                    )

                    if existing.source_type == "snapshot" and existing.batch_id:
                        system_batch = (
                            self.session.query(InventoryBatch)
                            .filter(
                                InventoryBatch.id == existing.batch_id,
                                InventoryBatch.tenant_id == tenant_id,
                                InventoryBatch.product_id == str(product.id),
                                InventoryBatch.warehouse_id
                                == str(count.warehouse_id),
                            )
                            .first()
                        )

                        if system_batch:
                            existing_batch = system_batch.batch_number
                            existing_expiry = system_batch.expiry_date

                    existing_normalized_batch = (
                        existing_batch.strip().casefold()
                        if existing_batch
                        else None
                    )

                    if (
                        existing_normalized_batch == normalized_batch
                        and existing_expiry == expiry_date
                    ):
                        raise ConflictError(
                            "This product batch and expiry already has a "
                            "stock count line. Update the existing line instead."
                        )

            max_line_number = (
                self.session.query(
                    func.max(StockCountItem.line_number)
                )
                .filter(
                    StockCountItem.stock_count_id == str(count.id)
                )
                .scalar()
                or 0
            )

            counted_unit_quantity = _q4(
                request.counted_quantity
            )
            counted_quantity = counted_unit_quantity
            counted_product_unit_id = None
            counted_unit_code_snapshot = None
            counted_unit_name_snapshot = None
            counted_conversion_factor_to_base = Decimal(
                "1.000000"
            )

            if request.product_unit_id:
                unit_resolution = (
                    ProductUnitConversionService(
                        self.session
                    ).resolve(
                        tenant_id=tenant_id,
                        product=product,
                        product_unit_id=(
                            request.product_unit_id
                        ),
                    )
                )

                counted_quantity = (
                    unit_resolution.to_base_quantity(
                        request.counted_quantity
                    )
                )
                counted_product_unit_id = (
                    unit_resolution.product_unit_id
                )
                counted_unit_code_snapshot = (
                    unit_resolution.unit_code
                )
                counted_unit_name_snapshot = (
                    unit_resolution.unit_name
                )
                counted_conversion_factor_to_base = (
                    unit_resolution.conversion_factor_to_base
                )

            item = StockCountItem(
                stock_count_id=str(count.id),
                product_id=str(product.id),
                batch_id=None,
                source_type="discovered",
                observed_batch_number=batch_number,
                observed_expiry_date=expiry_date,
                line_number=int(max_line_number) + 1,
                snapshot_quantity=Decimal("0.0000"),
                expected_quantity=Decimal("0.0000"),
                counted_quantity=counted_quantity,
                counted_unit_quantity=(
                    counted_unit_quantity
                ),
                counted_product_unit_id=(
                    counted_product_unit_id
                ),
                counted_unit_code_snapshot=(
                    counted_unit_code_snapshot
                ),
                counted_unit_name_snapshot=(
                    counted_unit_name_snapshot
                ),
                counted_conversion_factor_to_base=(
                    counted_conversion_factor_to_base
                ),
                variance_quantity=counted_quantity,
                counted_at=now,
                counted_by=counted_by,
                notes=request.notes,
                created_at=now,
                updated_at=now,
            )

            self.session.add(item)
            self.session.commit()

            return item

        except Exception:
            self.session.rollback()
            raise

    def list_stock_counts(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        filters: StockCountListFilters,
    ) -> tuple[list[dict], dict]:
        if not branch_id:
            raise StockCountQueryError("Authenticated user is not assigned to a branch.")
        if filters.date_from and filters.date_to and filters.date_from > filters.date_to:
            raise StockCountQueryError("date_from must be before or equal to date_to.")
        if filters.warehouse_id:
            self._require_warehouse(
                tenant_id=tenant_id,
                branch_id=branch_id,
                warehouse_id=filters.warehouse_id,
            )

        query = (
            self.session.query(
                StockCount,
                Warehouse,
                User.id.label("started_by_id"),
                User.first_name.label("started_by_first_name"),
                User.last_name.label("started_by_last_name"),
                User.username.label("started_by_username"),
            )
            .join(Warehouse, Warehouse.id == StockCount.warehouse_id)
            .outerjoin(User, User.id == StockCount.started_by)
            .filter(
                StockCount.tenant_id == tenant_id,
                StockCount.branch_id == branch_id,
                Warehouse.tenant_id == tenant_id,
                Warehouse.branch_id == branch_id,
            )
        )
        if filters.status:
            query = query.filter(
                StockCount.status == filters.status
            )

        if filters.lifecycle:
            posted_adjustment_exists = (
                self.session.query(
                    StockAdjustment.id
                )
                .filter(
                    StockAdjustment.tenant_id
                    == tenant_id,
                    StockAdjustment.branch_id
                    == branch_id,
                    StockAdjustment.source_type
                    == STOCK_COUNT_SOURCE,
                    StockAdjustment.source_id
                    == StockCount.id,
                    StockAdjustment.status
                    == POSTED_ADJUSTMENT_STATUS,
                )
                .exists()
            )

            variance_exists = (
                self.session.query(
                    StockCountItem.id
                )
                .filter(
                    StockCountItem.stock_count_id
                    == StockCount.id,
                    StockCountItem.variance_quantity
                    != 0,
                )
                .exists()
            )

            if (
                filters.lifecycle
                == LIFECYCLE_COUNTING
            ):
                query = query.filter(
                    StockCount.status
                    == OPEN_STATUS
                )
            elif (
                filters.lifecycle
                == LIFECYCLE_CANCELLED
            ):
                query = query.filter(
                    StockCount.status
                    == CANCELLED_STATUS
                )
            elif (
                filters.lifecycle
                == LIFECYCLE_SUPERSEDED
            ):
                query = query.filter(
                    StockCount.status
                    == SUPERSEDED_STATUS
                )
            elif (
                filters.lifecycle
                == LIFECYCLE_POSTED
            ):
                query = query.filter(
                    StockCount.status
                    == COMPLETED_STATUS,
                    posted_adjustment_exists,
                )
            elif (
                filters.lifecycle
                == LIFECYCLE_AWAITING_POSTING
            ):
                query = query.filter(
                    StockCount.status
                    == COMPLETED_STATUS,
                    ~posted_adjustment_exists,
                    variance_exists,
                )
            elif (
                filters.lifecycle
                == LIFECYCLE_COMPLETED
            ):
                query = query.filter(
                    StockCount.status
                    == COMPLETED_STATUS,
                    ~posted_adjustment_exists,
                    ~variance_exists,
                )

        if filters.warehouse_id:
            query = query.filter(StockCount.warehouse_id == filters.warehouse_id)
        if filters.date_from:
            query = query.filter(StockCount.started_at >= _day_start(filters.date_from))
        if filters.date_to:
            query = query.filter(StockCount.started_at <= _day_end(filters.date_to))

        total = query.count()
        rows = (
            query.order_by(StockCount.started_at.desc(), StockCount.id.desc())
            .offset((filters.page - 1) * filters.per_page)
            .limit(filters.per_page)
            .all()
        )
        count_ids = [str(count.id) for count, *_ in rows]
        counts_by_id = self._item_counts(count_ids)
        adjustments_by_count_id = self._adjustments_by_count_ids(
            tenant_id=tenant_id,
            count_ids=count_ids,
        )

        return [
            serialize_stock_count_summary(
                count,
                warehouse=warehouse,
                started_by={
                    "id": started_by_id,
                    "first_name": started_by_first_name,
                    "last_name": started_by_last_name,
                    "username": started_by_username,
                }
                if started_by_id
                else None,
                item_counts=counts_by_id.get(str(count.id), self._empty_item_counts()),
                adjustment=adjustments_by_count_id.get(str(count.id)),
            )
            for (
                count,
                warehouse,
                started_by_id,
                started_by_first_name,
                started_by_last_name,
                started_by_username,
            ) in rows
        ], _pagination(filters.page, filters.per_page, total)

    def get_stock_count(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError("Authenticated user is not assigned to a branch.")

        count = (
            self.session.query(StockCount)
            .filter(
                StockCount.id == count_id,
                StockCount.tenant_id == tenant_id,
                StockCount.branch_id == branch_id,
            )
            .first()
        )
        if not count:
            raise NotFoundError("Stock count not found.")
        return count

    def update_stock_count_item(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        item_id: str,
        counted_by: str,
        request: UpdateStockCountItemRequest,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError("Authenticated user is not assigned to a branch.")

        now = _now()
        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )
            self._ensure_open(count)
            item = self._locked_item(count_id=str(count.id), item_id=item_id)

            expected = self._expected_quantity(
                count=count,
                item=item,
                counted_at=now,
            )

            counted_unit_quantity = _q4(
                request.counted_quantity
            )
            counted_quantity = counted_unit_quantity
            counted_product_unit_id = None
            counted_unit_code_snapshot = None
            counted_unit_name_snapshot = None
            counted_conversion_factor_to_base = Decimal(
                "1.000000"
            )

            if request.product_unit_id:
                products = self._load_products(
                    tenant_id=tenant_id,
                    product_ids=[
                        str(item.product_id)
                    ],
                )
                product = products[
                    str(item.product_id)
                ]

                unit_resolution = (
                    ProductUnitConversionService(
                        self.session
                    ).resolve(
                        tenant_id=tenant_id,
                        product=product,
                        product_unit_id=(
                            request.product_unit_id
                        ),
                    )
                )

                counted_quantity = (
                    unit_resolution.to_base_quantity(
                        request.counted_quantity
                    )
                )
                counted_product_unit_id = (
                    unit_resolution.product_unit_id
                )
                counted_unit_code_snapshot = (
                    unit_resolution.unit_code
                )
                counted_unit_name_snapshot = (
                    unit_resolution.unit_name
                )
                counted_conversion_factor_to_base = (
                    unit_resolution.conversion_factor_to_base
                )

            item.expected_quantity = expected
            item.counted_quantity = counted_quantity
            item.counted_unit_quantity = (
                counted_unit_quantity
            )
            item.counted_product_unit_id = (
                counted_product_unit_id
            )
            item.counted_unit_code_snapshot = (
                counted_unit_code_snapshot
            )
            item.counted_unit_name_snapshot = (
                counted_unit_name_snapshot
            )
            item.counted_conversion_factor_to_base = (
                counted_conversion_factor_to_base
            )
            item.variance_quantity = _q4(
                counted_quantity - expected
            )
            item.counted_at = now
            item.counted_by = counted_by
            item.notes = request.notes
            item.updated_at = now
            count.updated_at = now

            self.session.commit()
            return count
        except Exception:
            self.session.rollback()
            raise

    def confirm_no_stock(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        product_id: str,
        confirmed_by: str,
    ) -> StockCount:
        """
        Confirm that no physical stock was found for one selected Product
        that currently has no Stock Count lines.
        """

        if not branch_id:
            raise ValidationError(
                "Authenticated user is not assigned to a branch."
            )

        now = _now()

        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )
            self._ensure_open(count)

            if count.scope_type != "selected":
                raise ValidationError(
                    "No-stock confirmation is only available for "
                    "Selected Products Stock Counts."
                )

            scope_product = (
                self.session.query(
                    StockCountScopeProduct
                )
                .filter(
                    StockCountScopeProduct.stock_count_id
                    == str(count.id),
                    StockCountScopeProduct.product_id
                    == product_id,
                )
                .with_for_update()
                .first()
            )

            if not scope_product:
                raise ValidationError(
                    "This product is outside the selected "
                    "Stock Count scope."
                )

            existing_line = (
                self.session.query(
                    StockCountItem.id
                )
                .filter(
                    StockCountItem.stock_count_id
                    == str(count.id),
                    StockCountItem.product_id
                    == product_id,
                )
                .first()
            )

            if existing_line:
                raise ConflictError(
                    "This product already has Stock Count lines. "
                    "Count those physical lines instead."
                )

            scope_product.no_stock_confirmed_at = now
            scope_product.no_stock_confirmed_by = confirmed_by
            scope_product.updated_at = now
            count.updated_at = now

            self.session.commit()
            return count

        except Exception:
            self.session.rollback()
            raise

    def complete_stock_count(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        completed_by: str,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError("Authenticated user is not assigned to a branch.")

        now = _now()
        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )
            self._ensure_open(count)
            uncounted = (
                self.session.query(func.count(StockCountItem.id))
                .filter(
                    StockCountItem.stock_count_id == count.id,
                    StockCountItem.counted_quantity.is_(None),
                )
                .scalar()
            )
            if uncounted:
                raise ValidationError(
                    "All stock count items must be counted before completion."
                )

            if count.scope_type == "selected":
                unresolved_scope_products = (
                    self.session.query(
                        func.count(
                            StockCountScopeProduct.id
                        )
                    )
                    .filter(
                        StockCountScopeProduct.stock_count_id
                        == str(count.id),
                        StockCountScopeProduct.no_stock_confirmed_at
                        .is_(None),
                        ~self.session.query(
                            StockCountItem.id
                        )
                        .filter(
                            StockCountItem.stock_count_id
                            == str(count.id),
                            StockCountItem.product_id
                            == StockCountScopeProduct.product_id,
                        )
                        .exists(),
                    )
                    .scalar()
                )

                if unresolved_scope_products:
                    raise ValidationError(
                        "Every selected product must either have "
                        "physical Stock Count lines or be explicitly "
                        "confirmed as no stock found before completion."
                    )

            count.status = COMPLETED_STATUS
            count.completed_at = now
            count.completed_by = completed_by
            count.updated_at = now

            AuditService().log(
                module=AuditModule.INVENTORY,
                action=AuditAction.INVENTORY_COUNT_COMPLETED,
                entity_type="stock_count",
                tenant_id=tenant_id,
                entity_id=str(count.id),
                user_id=completed_by,
                branch_id=branch_id,
                old_values={
                    "status": OPEN_STATUS,
                },
                new_values={
                    "status": COMPLETED_STATUS,
                },
                details={
                    "count_number": count.count_number,
                    "warehouse_id": str(count.warehouse_id),
                    "scope_type": count.scope_type,
                    "count_mode": count.count_mode,
                },
                commit=False,
            )

            self.session.commit()
            return count
        except Exception:
            self.session.rollback()
            raise

    def cancel_stock_count(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        cancelled_by: str,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError("Authenticated user is not assigned to a branch.")

        now = _now()
        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )
            self._ensure_open(count)
            count.status = CANCELLED_STATUS
            count.cancelled_at = now
            count.cancelled_by = cancelled_by
            count.updated_at = now

            AuditService().log(
                module=AuditModule.INVENTORY,
                action=AuditAction.INVENTORY_COUNT_CANCELLED,
                entity_type="stock_count",
                tenant_id=tenant_id,
                entity_id=str(count.id),
                user_id=cancelled_by,
                branch_id=branch_id,
                old_values={
                    "status": OPEN_STATUS,
                },
                new_values={
                    "status": CANCELLED_STATUS,
                },
                details={
                    "count_number": count.count_number,
                    "warehouse_id": str(count.warehouse_id),
                    "scope_type": count.scope_type,
                    "count_mode": count.count_mode,
                },
                commit=False,
            )

            self.session.commit()
            return count
        except Exception:
            self.session.rollback()
            raise

    def supersede_stock_count(
        self,
        *,
        tenant_id: str,
        branch_id: str | None,
        count_id: str,
        superseded_by: str,
        reason: str,
    ) -> StockCount:
        if not branch_id:
            raise ValidationError(
                "Authenticated user is not assigned to a branch."
            )

        normalized_reason = str(reason or "").strip()

        if not normalized_reason:
            raise ValidationError(
                "Supersede reason is required."
            )

        if len(normalized_reason) > 1000:
            raise ValidationError(
                "Supersede reason must not exceed 1000 characters."
            )

        now = _now()

        try:
            count = self._locked_count(
                tenant_id=tenant_id,
                branch_id=branch_id,
                count_id=count_id,
            )

            if count.status != COMPLETED_STATUS:
                raise ConflictError(
                    "Only a completed Stock Count can be superseded."
                )

            adjustment = self._adjustment_for_count(
                tenant_id=tenant_id,
                count_id=str(count.id),
            )

            if adjustment is not None:
                raise ConflictError(
                    "A Stock Count with an adjustment cannot be superseded."
                )

            count.status = SUPERSEDED_STATUS
            count.superseded_at = now
            count.superseded_by = superseded_by
            count.superseded_reason = normalized_reason
            count.updated_at = now

            AuditService().log(
                module=AuditModule.INVENTORY,
                action=AuditAction.INVENTORY_COUNT_SUPERSEDED,
                entity_type="stock_count",
                tenant_id=tenant_id,
                entity_id=str(count.id),
                user_id=superseded_by,
                branch_id=branch_id,
                old_values={
                    "status": COMPLETED_STATUS,
                },
                new_values={
                    "status": SUPERSEDED_STATUS,
                },
                details={
                    "count_number": count.count_number,
                    "warehouse_id": str(count.warehouse_id),
                    "scope_type": count.scope_type,
                    "count_mode": count.count_mode,
                    "reason": normalized_reason,
                },
                commit=False,
            )

            self.session.commit()
            return count

        except Exception:
            self.session.rollback()
            raise

    def _recount_source_context(
        self,
        count: StockCount,
    ) -> dict | None:
        source_id = (
            count.recount_of_stock_count_id
        )

        if not source_id:
            return None

        source = (
            self.session.query(StockCount)
            .filter(
                StockCount.id == source_id,
                StockCount.tenant_id
                == count.tenant_id,
                StockCount.branch_id
                == count.branch_id,
            )
            .first()
        )

        if not source:
            return None

        return {
            "id": str(source.id),
            "count_number":
                source.count_number,
            "status":
                source.status,
        }

    def _recount_children_context(
        self,
        count: StockCount,
    ) -> list[dict]:
        rows = (
            self.session.query(StockCount)
            .filter(
                StockCount.tenant_id
                == count.tenant_id,
                StockCount.branch_id
                == count.branch_id,
                StockCount.recount_of_stock_count_id
                == str(count.id),
            )
            .order_by(
                StockCount.started_at.desc(),
                StockCount.id.desc(),
            )
            .all()
        )

        return [
            {
                "id": str(row.id),
                "count_number":
                    row.count_number,
                "status":
                    row.status,
            }
            for row in rows
        ]

    def serialization_context(self, count: StockCount) -> dict:
        warehouse = (
            self.session.query(Warehouse)
            .filter(Warehouse.id == count.warehouse_id)
            .first()
        )
        items = self._item_context(str(count.id))
        scope_products = self._scope_product_context(str(count.id))
        product_ids = {
            str(row[1].id) for row in items
        } | {
            str(row[1].id) for row in scope_products
        }

        barcode_rows = (
            self.session.query(
                ProductCode.product_id,
                ProductCode.code_value,
            )
            .filter(
                ProductCode.tenant_id == str(count.tenant_id),
                ProductCode.code_type == "barcode",
                ProductCode.product_id.in_(product_ids),
            )
            .order_by(ProductCode.code_value.asc())
            .all()
            if product_ids
            else []
        )

        product_barcodes: dict[str, list[str]] = {}
        for product_id, code_value in barcode_rows:
            product_barcodes.setdefault(str(product_id), []).append(
                str(code_value)
            )

        return {
            "warehouse": warehouse,
            "started_by": self._user_context(count.started_by),
            "completed_by": self._user_context(count.completed_by),
            "cancelled_by": self._user_context(count.cancelled_by),
            "superseded_by": self._user_context(count.superseded_by),
            "recount_of": self._recount_source_context(
                count
            ),
            "recounts": self._recount_children_context(
                count
            ),
            "items": items,
            "scope_products": scope_products,
            "product_barcodes": product_barcodes,
            "adjustment": self._adjustment_for_count(
                tenant_id=str(count.tenant_id),
                count_id=str(count.id),
            ),
        }

    def _adjustments_by_count_ids(
        self,
        *,
        tenant_id: str,
        count_ids: list[str],
    ) -> dict[str, StockAdjustment]:
        if not count_ids:
            return {}
        if not self._stock_adjustments_available():
            return {}

        adjustments = (
            self.session.query(StockAdjustment)
            .filter(
                StockAdjustment.tenant_id == tenant_id,
                StockAdjustment.source_type == "stock_count",
                StockAdjustment.source_id.in_(count_ids),
            )
            .all()
        )
        return {
            str(adjustment.source_id): adjustment
            for adjustment in adjustments
            if adjustment.source_id
        }

    def _adjustment_for_count(
        self,
        *,
        tenant_id: str,
        count_id: str,
    ) -> StockAdjustment | None:
        if not self._stock_adjustments_available():
            return None

        return (
            self.session.query(StockAdjustment)
            .filter(
                StockAdjustment.tenant_id == tenant_id,
                StockAdjustment.source_type == "stock_count",
                StockAdjustment.source_id == count_id,
            )
            .first()
        )

    def _stock_adjustments_available(self) -> bool:
        return inspect(self.session.get_bind()).has_table("stock_adjustments")

    def _existing_by_idempotency_key(
        self,
        *,
        tenant_id: str,
        idempotency_key: str,
    ) -> StockCount | None:
        return (
            self.session.query(StockCount)
            .filter(
                StockCount.tenant_id == tenant_id,
                StockCount.idempotency_key == idempotency_key,
            )
            .first()
        )

    def _validate_recount_source(
        self,
        *,
        tenant_id: str,
        branch_id: str,
        warehouse_id: str,
        source_count_id: str,
        product_ids: list[str],
        count_mode: str,
    ) -> StockCount:
        if count_mode != "blind":
            raise ValidationError(
                "Recounts must use blind count mode."
            )

        if not product_ids:
            raise ValidationError(
                "Recounts require at least one selected product."
            )

        source = (
            self.session.query(StockCount)
            .filter(
                StockCount.id == source_count_id,
                StockCount.tenant_id == tenant_id,
                StockCount.branch_id == branch_id,
            )
            .first()
        )

        if not source:
            raise ValidationError(
                "recount_of_stock_count_id is not valid for this branch."
            )

        if source.status != SUPERSEDED_STATUS:
            raise ConflictError(
                "A recount can only be created from a superseded Stock Count."
            )

        if str(source.warehouse_id) != warehouse_id:
            raise ValidationError(
                "Recount Warehouse must match the source Stock Count."
            )

        source_product_ids = {
            str(product_id)
            for (product_id,) in (
                self.session.query(
                    StockCountItem.product_id
                )
                .filter(
                    StockCountItem.stock_count_id
                    == str(source.id)
                )
                .distinct()
                .all()
            )
        }

        invalid_product_ids = sorted(
            set(product_ids) - source_product_ids
        )

        if invalid_product_ids:
            raise ValidationError(
                "Recount products must exist in the source Stock Count."
            )

        return source

    def _require_warehouse(
        self,
        *,
        tenant_id: str,
        branch_id: str,
        warehouse_id: str,
    ) -> Warehouse:
        warehouse = (
            self.session.query(Warehouse)
            .filter(
                Warehouse.id == warehouse_id,
                Warehouse.tenant_id == tenant_id,
                Warehouse.branch_id == branch_id,
                Warehouse.is_active.is_(True),
            )
            .first()
        )
        if not warehouse:
            raise ValidationError("warehouse_id is not valid for this branch.")
        return warehouse

    def _ensure_no_open_count(
        self,
        *,
        tenant_id: str,
        branch_id: str,
        warehouse_id: str,
    ) -> None:
        existing = (
            self.session.query(StockCount)
            .filter(
                StockCount.tenant_id == tenant_id,
                StockCount.branch_id == branch_id,
                StockCount.warehouse_id == warehouse_id,
                StockCount.status == OPEN_STATUS,
            )
            .first()
        )
        if existing:
            raise ConflictError("An open stock count already exists for this warehouse.")

    def _load_products(
        self,
        *,
        tenant_id: str,
        product_ids: list[str],
    ) -> dict[str, Product]:
        if not product_ids:
            return {}
        products = (
            self.session.query(Product)
            .filter(
                Product.tenant_id == tenant_id,
                Product.id.in_(set(product_ids)),
            )
            .all()
        )
        by_id = {str(product.id): product for product in products}
        missing = sorted(set(product_ids) - set(by_id))
        if missing:
            raise ValidationError("All products must belong to this tenant.")
        for product in by_id.values():
            if not product.track_inventory:
                raise ValidationError("Stock count products must be inventory-tracked.")
        return by_id

    def _snapshot_rows(
        self,
        *,
        tenant_id: str,
        branch_id: str,
        warehouse_id: str,
        selected_products: dict[str, Product],
    ) -> list[dict]:
        query = (
            self.session.query(StockBalance, Product)
            .join(Product, Product.id == StockBalance.product_id)
            .filter(
                StockBalance.tenant_id == tenant_id,
                StockBalance.branch_id == branch_id,
                StockBalance.warehouse_id == warehouse_id,
                Product.tenant_id == tenant_id,
                Product.track_inventory.is_(True),
            )
        )
        if selected_products:
            query = query.filter(StockBalance.product_id.in_(selected_products.keys()))

        rows: list[dict] = []
        seen_products: set[str] = set()
        for stock, product in query.order_by(Product.name.asc(), Product.internal_sku.asc()).all():
            product_id = str(product.id)
            seen_products.add(product_id)
            if product.track_batches or product.track_expiry:
                rows.extend(
                    self._batch_rows(
                        tenant_id=tenant_id,
                        warehouse_id=warehouse_id,
                        product=product,
                        stock_quantity=_q4(stock.quantity_on_hand),
                    )
                )
            elif _q4(stock.quantity_on_hand) != Decimal("0.0000") or selected_products:
                rows.append(
                    {
                        "product": product,
                        "batch": None,
                        "quantity": _q4(stock.quantity_on_hand),
                    }
                )

        for product_id, product in selected_products.items():
            if product_id in seen_products:
                continue
            if product.track_batches or product.track_expiry:
                continue

            rows.append(
                {
                    "product": product,
                    "batch": None,
                    "quantity": Decimal("0.0000"),
                }
            )

        return rows

    def _batch_rows(
        self,
        *,
        tenant_id: str,
        warehouse_id: str,
        product: Product,
        stock_quantity: Decimal,
    ) -> list[dict]:
        batches = (
            self.session.query(InventoryBatch)
            .filter(
                InventoryBatch.tenant_id == tenant_id,
                InventoryBatch.warehouse_id == warehouse_id,
                InventoryBatch.product_id == product.id,
                InventoryBatch.quantity_on_hand != 0,
            )
            .order_by(
                InventoryBatch.expiry_date.asc().nullslast(),
                InventoryBatch.batch_number.asc(),
                InventoryBatch.id.asc(),
            )
            .all()
        )
        batch_total = _q4(sum(_d(batch.quantity_on_hand) for batch in batches))
        if batch_total != stock_quantity:
            raise ConflictError(
                "Batch quantities do not match StockBalance quantity_on_hand."
            )
        return [
            {
                "product": product,
                "batch": batch,
                "quantity": _q4(batch.quantity_on_hand),
            }
            for batch in batches
        ]

    def _count_number(self, count: StockCount, counted_at: datetime) -> str:
        return f"SC-{counted_at.year}-{str(count.id)[:8].upper()}"

    def _locked_count(
        self,
        *,
        tenant_id: str,
        branch_id: str,
        count_id: str,
    ) -> StockCount:
        count = (
            self.session.query(StockCount)
            .filter(
                StockCount.id == count_id,
                StockCount.tenant_id == tenant_id,
                StockCount.branch_id == branch_id,
            )
            .with_for_update()
            .first()
        )
        if not count:
            raise NotFoundError("Stock count not found.")
        return count

    def _locked_item(
        self,
        *,
        count_id: str,
        item_id: str,
    ) -> StockCountItem:
        item = (
            self.session.query(StockCountItem)
            .filter(
                StockCountItem.id == item_id,
                StockCountItem.stock_count_id == count_id,
            )
            .with_for_update()
            .first()
        )
        if not item:
            raise NotFoundError("Stock count item not found.")
        return item

    def _ensure_open(self, count: StockCount) -> None:
        if count.status != OPEN_STATUS:
            raise ConflictError("Stock count is not open.")

    def _expected_quantity(
        self,
        *,
        count: StockCount,
        item: StockCountItem,
        counted_at: datetime,
    ) -> Decimal:
        query = (
            self.session.query(func.coalesce(func.sum(InventoryMovement.quantity), 0))
            .filter(
                InventoryMovement.tenant_id == count.tenant_id,
                InventoryMovement.branch_id == count.branch_id,
                InventoryMovement.warehouse_id == count.warehouse_id,
                InventoryMovement.product_id == item.product_id,
                InventoryMovement.created_at > count.snapshot_at,
                InventoryMovement.created_at <= counted_at,
            )
        )
        if item.batch_id:
            query = query.filter(InventoryMovement.batch_id == item.batch_id)
        else:
            query = query.filter(InventoryMovement.batch_id.is_(None))

        movement_delta = _q4(query.scalar() or Decimal("0"))
        return _q4(item.snapshot_quantity + movement_delta)

    def _scope_product_context(
        self,
        count_id: str,
    ) -> list[
        tuple[
            StockCountScopeProduct,
            Product,
            int,
            dict | None,
        ]
    ]:
        """
        Return explicit selected Product scope independently of physical
        StockCountItem lines.

        physical_line_count represents how many snapshot/discovered physical
        identities currently exist for the selected Product.
        """

        scope_rows = (
            self.session.query(
                StockCountScopeProduct,
                Product,
            )
            .join(
                Product,
                Product.id
                == StockCountScopeProduct.product_id,
            )
            .filter(
                StockCountScopeProduct.stock_count_id
                == count_id,
            )
            .order_by(
                Product.name.asc(),
                Product.internal_sku.asc(),
                Product.id.asc(),
            )
            .all()
        )

        if not scope_rows:
            return []

        line_counts = {
            str(product_id): int(line_count)
            for product_id, line_count in (
                self.session.query(
                    StockCountItem.product_id,
                    func.count(
                        StockCountItem.id
                    ),
                )
                .filter(
                    StockCountItem.stock_count_id
                    == count_id,
                )
                .group_by(
                    StockCountItem.product_id
                )
                .all()
            )
        }

        return [
            (
                scope_product,
                product,
                line_counts.get(
                    str(product.id),
                    0,
                ),
                self._user_context(
                    scope_product.no_stock_confirmed_by
                ),
            )
            for scope_product, product in scope_rows
        ]

    def _item_context(
        self,
        count_id: str,
    ) -> list[tuple[StockCountItem, Product, InventoryBatch | None, dict | None]]:
        rows = (
            self.session.query(StockCountItem, Product, InventoryBatch)
            .join(Product, Product.id == StockCountItem.product_id)
            .outerjoin(InventoryBatch, InventoryBatch.id == StockCountItem.batch_id)
            .filter(StockCountItem.stock_count_id == count_id)
            .order_by(StockCountItem.line_number.asc())
            .all()
        )
        return [
            (
                item,
                product,
                batch,
                self._user_context(item.counted_by),
            )
            for item, product, batch in rows
        ]

    def _user_context(self, user_id: str | None) -> dict | None:
        if not user_id:
            return None
        row = (
            self.session.query(
                User.id,
                User.first_name,
                User.last_name,
                User.username,
            )
            .filter(User.id == user_id)
            .first()
        )
        if not row:
            return None
        return {
            "id": row.id,
            "first_name": row.first_name,
            "last_name": row.last_name,
            "username": row.username,
        }

    def _empty_item_counts(self) -> dict:
        return {
            "total_items": 0,
            "counted_items": 0,
            "variance_items": 0,
            "positive_variance_items": 0,
            "negative_variance_items": 0,
        }

    def _item_counts(self, count_ids: list[str]) -> dict[str, dict]:
        if not count_ids:
            return {}
        rows = (
            self.session.query(
                StockCountItem.stock_count_id,
                StockCountItem.counted_quantity,
                StockCountItem.variance_quantity,
            )
            .filter(StockCountItem.stock_count_id.in_(count_ids))
            .all()
        )
        counts: dict[str, dict] = {
            count_id: self._empty_item_counts()
            for count_id in count_ids
        }
        for count_id, counted_quantity, variance_quantity in rows:
            payload = counts[str(count_id)]
            payload["total_items"] += 1
            if counted_quantity is not None:
                payload["counted_items"] += 1
            variance = _q4(variance_quantity or Decimal("0"))
            if variance != Decimal("0.0000"):
                payload["variance_items"] += 1
                if variance > Decimal("0.0000"):
                    payload["positive_variance_items"] += 1
                else:
                    payload["negative_variance_items"] += 1
        return counts
