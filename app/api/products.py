from decimal import Decimal, InvalidOperation

from flask import Blueprint, current_app, jsonify, request

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.errors import ValidationError
from app.models import (
    Brand,
    Product,
    ProductCategory,
    ProductCode,
    ProductUnit,
    TaxCode,
    UnitOfMeasure,
)
from app.services.tenant.products import (
    ProductCommandService,
    ProductDeletionBlockedError,
    ProductIdentityService,
    ProductNotFoundError,
    ProductReferenceService,
    ProductSkuConflictError,
    ProductUnitCommandService,
    ProductUnitConflictError,
    ProductUnitNotFoundError,
    ProductUnitValidationError,
    ProductValidationError,
    TenantUOMRemediationReviewError,
    TenantUOMRemediationReviewService,
)
from app.auth.jwt import get_current_identity
from app.auth.exceptions import AuthenticationError
from app.services.tenant.auth.decorators import (
    require_permission,
)
from app.services.tenant.products.product_history_query_service import (
    ProductBatchHistoryFilters,
    ProductHistoryQueryService,
    ProductPurchaseHistoryFilters,
    ProductSalesHistoryFilters,
    ProductStockCountHistoryFilters,
)
from app.services.tenant.inventory.inventory_query_service import (
    InventoryMovementListFilters,
    InventoryQueryError,
    InventoryQueryService,
)
from app.services.tenant.inventory.goods_receipt_service import (
    GoodsReceiptListFilters,
    GoodsReceiptQueryError,
)
from app.services.tenant.pos.sales_query_service import (
    SalesListFilters,
)

from app.services.tenant.inventory.stock_count_service import (
    StockCountListFilters,
    StockCountQueryError,
)

bp = Blueprint("products", __name__)


def _json_error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def _to_bool(value, default=False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _to_decimal(value, field_name: str, required: bool = False, default=None):
    if value in (None, ""):
        if required:
            raise ValueError(f"{field_name} is required.")
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} must be a valid number.")


def _positive_int_arg(name: str, default: int) -> int:
    value = request.args.get(name)

    if value in (None, ""):
        return default

    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a positive integer.")

    if parsed < 1:
        raise ValueError(f"{name} must be a positive integer.")

    return parsed


def _current_identity():
    """
    Return the authenticated JWT identity.

    All product endpoints operate within the authenticated user's tenant
    and branch context. Authentication is expected to have been enforced
    by the route decorators before this helper is called.
    """
    identity = get_current_identity()

    if identity is None:
        raise AuthenticationError(
            "Authentication is required."
        )

    return identity

def _serialize_product(product: Product) -> dict:
    category = (
        db.session.get(
            ProductCategory,
            product.category_id,
        )
        if product.category_id
        else None
    )

    brand = (
        db.session.get(
            Brand,
            product.brand_id,
        )
        if product.brand_id
        else None
    )
    unit = db.session.get(UnitOfMeasure, product.unit_id) if product.unit_id else None

    codes = ProductCode.query.filter_by(product_id=product.id).order_by(
        ProductCode.is_primary.desc(),
        ProductCode.created_at.asc(),
    ).all()

    return {
        "id": product.id,
        "tenant_id": product.tenant_id,
        "master_item_id": product.master_item_id,
        "internal_sku": product.internal_sku,
        "supplier_sku": product.supplier_sku,
        "name": product.name,
        "generic_name": product.generic_name,
        "description": product.description,
        "product_type": product.product_type,
        "track_inventory": product.track_inventory,
        "track_batches": product.track_batches,
        "track_expiry": product.track_expiry,
        "requires_prescription": product.requires_prescription,
        "allow_negative_stock": product.allow_negative_stock,
        "reorder_level": str(product.reorder_level) if product.reorder_level is not None else None,
        "reorder_qty": str(product.reorder_qty) if product.reorder_qty is not None else None,
        "min_sale_price": str(product.min_sale_price) if product.min_sale_price is not None else None,
        "default_sale_price": str(product.default_sale_price) if product.default_sale_price is not None else None,
        "cost_price": str(product.cost_price) if product.cost_price is not None else None,
        "tax_code": product.tax_code,
        "pack_size": product.pack_size,
        "manufacturer": product.manufacturer,
        "country_of_origin": product.country_of_origin,
        "image_url": product.image_url,
        "is_active": product.is_active,
        "category": (
            {"id": category.id, "name": category.name, "code": category.code}
            if category else None
        ),
        "brand": (
            {"id": brand.id, "name": brand.name}
            if brand else None
        ),
        "unit": (
            {"id": unit.id, "code": unit.code, "name": unit.name}
            if unit else None
        ),
        "codes": [
            {
                "id": code.id,
                "code_type": code.code_type,
                "code_value": code.code_value,
                "product_unit_id": str(code.product_unit_id) if code.product_unit_id else None,
                "is_primary": code.is_primary,
                "generated_by_system": code.generated_by_system,
            }
            for code in codes
        ],
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }


def _serialize_product_unit(product_unit: ProductUnit) -> dict:
    unit = db.session.get(UnitOfMeasure, product_unit.unit_id)
    return {
        "id": str(product_unit.id),
        "tenant_id": str(product_unit.tenant_id),
        "product_id": str(product_unit.product_id),
        "unit": (
            {
                "id": str(unit.id),
                "code": unit.code,
                "name": unit.name,
            }
            if unit
            else None
        ),
        "conversion_factor_to_base": str(product_unit.conversion_factor_to_base),
        "is_base": bool(product_unit.is_base),
        "can_sell": bool(product_unit.can_sell),
        "can_receive": bool(product_unit.can_receive),
        "sale_price": (
            str(product_unit.sale_price)
            if product_unit.sale_price is not None
            else None
        ),
        "minimum_sale_price": (
            str(product_unit.minimum_sale_price)
            if product_unit.minimum_sale_price is not None
            else None
        ),
        "is_active": bool(product_unit.is_active),
        "created_at": product_unit.created_at.isoformat() if product_unit.created_at else None,
        "updated_at": product_unit.updated_at.isoformat() if product_unit.updated_at else None,
    }


def _serialize_uom_remediation_review(review) -> dict:
    return {
        "id": str(review.id),
        "tenant_id": str(review.tenant_id),
        "source_uom_id": str(review.source_uom_id),
        "status": review.status,
        "audit_classification": review.audit_classification,
        "recommended_action": review.recommended_action,
        "suggested_canonical_code": (
            review.suggested_canonical_code
        ),
        "selected_action": review.selected_action,
        "selected_canonical_uom_id": (
            str(review.selected_canonical_uom_id)
            if review.selected_canonical_uom_id
            else None
        ),
        "planner_version": review.planner_version,
        "planner_fingerprint": review.planner_fingerprint,
        "planner_snapshot": review.planner_snapshot,
        "created_by": str(review.created_by),
        "reviewed_by": (
            str(review.reviewed_by)
            if review.reviewed_by
            else None
        ),
        "reviewed_at": (
            review.reviewed_at.isoformat()
            if review.reviewed_at
            else None
        ),
        "review_reason": review.review_reason,
        "created_at": (
            review.created_at.isoformat()
            if review.created_at
            else None
        ),
        "updated_at": (
            review.updated_at.isoformat()
            if review.updated_at
            else None
        ),
    }


def _serialize_uom_remediation_product_decision(
    decision,
) -> dict:
    return {
        "id": str(decision.id),
        "review_id": str(decision.review_id),
        "tenant_id": str(decision.tenant_id),
        "product_id": str(decision.product_id),
        "source_product_unit_id": (
            str(decision.source_product_unit_id)
            if decision.source_product_unit_id
            else None
        ),
        "recommended_action": decision.recommended_action,
        "suggested_canonical_code": (
            decision.suggested_canonical_code
        ),
        "selected_action": decision.selected_action,
        "target_canonical_uom_id": (
            str(decision.target_canonical_uom_id)
            if decision.target_canonical_uom_id
            else None
        ),
        "target_tenant_uom_id": (
            str(decision.target_tenant_uom_id)
            if decision.target_tenant_uom_id
            else None
        ),
        "preserve_historical_unit": bool(
            decision.preserve_historical_unit
        ),
        "review_note": decision.review_note,
        "created_at": (
            decision.created_at.isoformat()
            if decision.created_at
            else None
        ),
        "updated_at": (
            decision.updated_at.isoformat()
            if decision.updated_at
            else None
        ),
    }


def _serialize_uom_remediation_staleness(
    staleness,
) -> dict | None:
    if staleness is None:
        return None

    return {
        "review_id": staleness.review_id,
        "tenant_id": staleness.tenant_id,
        "source_uom_id": staleness.source_uom_id,
        "is_stale": staleness.is_stale,
        "reasons": list(staleness.reasons),
        "stored_planner_version": (
            staleness.stored_planner_version
        ),
        "current_planner_version": (
            staleness.current_planner_version
        ),
        "stored_fingerprint": (
            staleness.stored_fingerprint
        ),
        "current_fingerprint": (
            staleness.current_fingerprint
        ),
        "current_snapshot": staleness.current_snapshot,
    }


def _get_or_create_brand(
    tenant_id: str,
    brand_name: str | None,
):
    return ProductReferenceService(
        db.session
    ).resolve_brand(
        tenant_id=tenant_id,
        brand_name=brand_name,
    )


def _get_or_create_category(
    tenant_id: str,
    category_name: str | None,
):
    return ProductReferenceService(
        db.session
    ).resolve_category(
        tenant_id=tenant_id,
        category_name=category_name,
    )


def _get_or_create_unit(
    tenant_id: str,
    unit_code: str | None,
    unit_name: str | None,
):
    return ProductReferenceService(
        db.session
    ).resolve_unit(
        tenant_id=tenant_id,
        unit_code=unit_code,
        unit_name=unit_name,
    )


@bp.get("/products")
@require_permission("products.view")
def list_products():

    identity = _current_identity()

    tenant_id = identity.tenant_id

    try:
        page = _positive_int_arg("page", 1)
        per_page = _positive_int_arg("per_page", 25)
    except ValueError as exc:
        return _json_error(str(exc), 400)

    query = Product.query.filter_by(
        tenant_id=tenant_id,
    )

    search = (request.args.get("search") or "").strip()
    if search:
        like = f"%{search}%"
        query = query.filter(
            db.or_(
                Product.name.ilike(like),
                Product.internal_sku.ilike(like),
                Product.generic_name.ilike(like),
                Product.supplier_sku.ilike(like),
                Product.id.in_(
                    db.session.query(ProductCode.product_id).filter(
                        ProductCode.tenant_id == tenant_id,
                        ProductCode.code_type == "barcode",
                        ProductCode.code_value.ilike(like),
                    )
                ),
            )
        )

    is_active = request.args.get("is_active")
    if is_active is not None:
        query = query.filter(Product.is_active == _to_bool(is_active))

    product_type = (request.args.get("product_type") or "").strip()
    if product_type:
        query = query.filter(Product.product_type == product_type)

    total = query.count()
    items = (
        query.order_by(Product.name.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    return jsonify({
        "ok": True,
        "count": total,
        "items": [_serialize_product(item) for item in items],
    })


@bp.get("/products/<product_id>/history")
@require_permission("products.view")
def get_product_history(product_id: str):
    identity = _current_identity()

    summary = ProductHistoryQueryService(
        db.session
    ).get_summary(
        tenant_id=identity.tenant_id,
        branch_id=identity.branch_id,
        product_id=product_id,
    )

    if summary is None:
        return _json_error("Product not found.", 404)

    return jsonify(
        {
            "ok": True,
            "item": {
                "product": _serialize_product(summary.product),
                "units": [
                    _serialize_product_unit(product_unit)
                    for product_unit in summary.product_units
                ],
                "current_stock": {
                    "quantity_on_hand": str(
                        summary.quantity_on_hand
                    ),
                    "quantity_reserved": str(
                        summary.quantity_reserved
                    ),
                    "quantity_available": str(
                        summary.quantity_available
                    ),
                    "warehouse_count": (
                        summary.warehouse_count
                    ),
                },
                "activity": {
                    "movement_count": (
                        summary.movement_count
                    ),
                    "last_movement_at": (
                        summary.last_movement_at.isoformat()
                        if summary.last_movement_at
                        else None
                    ),
                },
                "capabilities": {
                    "sales_history": True,
                    "purchase_history": True,
                    "movement_history": True,
                    "stock_history": True,
                    "profitability": False,
                },
            },
        }
    )

@bp.get("/products/<product_id>/history/movements")
@require_permission("inventory.read")
def get_product_movement_history(product_id: str):
    identity = _current_identity()

    try:
        filters = InventoryMovementListFilters.from_query(
            request.args
        )

        filters = InventoryMovementListFilters(
            page=filters.page,
            per_page=filters.per_page,
            date_from=filters.date_from,
            date_to=filters.date_to,
            product_id=product_id,
            warehouse_id=filters.warehouse_id,
            batch_id=filters.batch_id,
            movement_type=filters.movement_type,
            reference_type=filters.reference_type,
            reference_id=filters.reference_id,
        )

        items, pagination = InventoryQueryService(
            db.session
        ).list_movements(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            filters=filters,
            include_prices=True,
        )

    except InventoryQueryError as exc:
        return _json_error(str(exc), 400)

    return jsonify(
        {
            "ok": True,
            "items": items,
            "pagination": pagination,
        }
    )


@bp.get(
    "/products/<product_id>/history/movements/timeline"
)
@require_permission("inventory.read")
def get_product_movement_timeline(product_id: str):
    identity = _current_identity()

    try:
        requested = (
            InventoryMovementListFilters.from_query(
                request.args
            )
        )

        filters = InventoryMovementListFilters(
            date_from=requested.date_from,
            date_to=requested.date_to,
            product_id=product_id,
            warehouse_id=requested.warehouse_id,
            batch_id=requested.batch_id,
            movement_type=requested.movement_type,
            reference_type=requested.reference_type,
            reference_id=requested.reference_id,
        )

        items = InventoryQueryService(
            db.session
        ).list_movement_timeline(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            filters=filters,
        )

    except InventoryQueryError as exc:
        return _json_error(
            str(exc),
            400,
        )

    return jsonify(
        {
            "ok": True,
            "items": items,
        }
    )


@bp.get("/products/<product_id>/history/batches")
@require_permission("inventory.read")
def get_product_batch_history(product_id: str):
    identity = _current_identity()

    try:
        result = ProductHistoryQueryService(
            db.session
        ).list_batches(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductBatchHistoryFilters(
                page=_positive_int_arg(
                    "page",
                    1,
                ),
                per_page=_positive_int_arg(
                    "per_page",
                    25,
                ),
                warehouse_id=(
                    request.args.get(
                        "warehouse_id"
                    )
                    or None
                ),
                include_zero=_to_bool(
                    request.args.get(
                        "include_zero"
                    ),
                    False,
                ),
            ),
        )

    except ValueError as exc:
        return _json_error(
            str(exc),
            400,
        )

    if result is None:
        return _json_error(
            "Product not found.",
            404,
        )

    items, pagination = result

    return jsonify(
        {
            "ok": True,
            "items": items,
            "pagination": pagination,
        }
    )


@bp.get("/products/<product_id>/history/sales")
@require_permission("sales.read")
def get_product_sales_history(product_id: str):
    identity = _current_identity()

    try:
        requested = SalesListFilters.from_query(
            request.args
        )

        warehouse_id = (
            request.args.get("warehouse_id") or None
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_sales(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductSalesHistoryFilters(
                page=requested.page,
                per_page=requested.per_page,
                date_from=requested.date_from,
                date_to=requested.date_to,
                status=requested.status,
                customer_id=requested.customer_id,
                warehouse_id=warehouse_id,
            ),
        )

    except ValueError as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error("Product not found.", 404)

    items, pagination = result

    return jsonify(
        {
            "ok": True,
            "items": items,
            "pagination": pagination,
        }
    )


@bp.get("/products/<product_id>/history/purchases")
@require_permission("inventory.read")
def get_product_purchase_history(product_id: str):
    identity = _current_identity()

    try:
        requested = GoodsReceiptListFilters.from_query(
            request.args
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_purchases(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductPurchaseHistoryFilters(
                page=requested.page,
                per_page=requested.per_page,
                date_from=requested.date_from,
                date_to=requested.date_to,
                warehouse_id=requested.warehouse_id,
                supplier_id=requested.supplier_id,
            ),
        )

    except (GoodsReceiptQueryError, ValueError) as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error("Product not found.", 404)

    items, pagination = result

    return jsonify(
        {
            "ok": True,
            "items": items,
            "pagination": pagination,
        }
    )


@bp.get(
    "/products/<product_id>/history/sales/price-trend"
)
@require_permission("sales.read")
def get_product_sales_price_trend(product_id: str):
    identity = _current_identity()

    try:
        requested = SalesListFilters.from_query(
            request.args
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_sales_price_trend(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductSalesHistoryFilters(
                date_from=requested.date_from,
                date_to=requested.date_to,
                warehouse_id=(
                    request.args.get(
                        "warehouse_id"
                    )
                    or None
                ),
            ),
        )

    except ValueError as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error(
            "Product not found.",
            404,
        )

    return jsonify(
        {
            "ok": True,
            "items": result,
        }
    )


@bp.get(
    "/products/<product_id>/history/purchases/price-trend"
)
@require_permission("inventory.read")
def get_product_purchase_price_trend(product_id: str):
    identity = _current_identity()

    try:
        requested = GoodsReceiptListFilters.from_query(
            request.args
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_purchase_price_trend(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductPurchaseHistoryFilters(
                date_from=requested.date_from,
                date_to=requested.date_to,
                warehouse_id=requested.warehouse_id,
            ),
        )

    except (GoodsReceiptQueryError, ValueError) as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error(
            "Product not found.",
            404,
        )

    return jsonify(
        {
            "ok": True,
            "items": result,
        }
    )


@bp.get("/products/<product_id>/history/stock-counts")
@require_permission("inventory.count")
def get_product_stock_count_history(product_id: str):
    identity = _current_identity()

    try:
        requested = StockCountListFilters.from_query(
            request.args
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_stock_counts(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductStockCountHistoryFilters(
                page=requested.page,
                per_page=requested.per_page,
                date_from=requested.date_from,
                date_to=requested.date_to,
                warehouse_id=requested.warehouse_id,
            ),
        )

    except (StockCountQueryError, ValueError) as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error(
            "Product not found.",
            404,
        )

    items, pagination = result

    return jsonify(
        {
            "ok": True,
            "items": items,
            "pagination": pagination,
        }
    )


@bp.get(
    "/products/<product_id>/history/stock-counts/variance-trend"
)
@require_permission("inventory.count")
def get_product_stock_count_variance_trend(
    product_id: str,
):
    identity = _current_identity()

    try:
        requested = StockCountListFilters.from_query(
            request.args
        )

        result = ProductHistoryQueryService(
            db.session
        ).list_stock_count_variance_timeline(
            tenant_id=identity.tenant_id,
            branch_id=identity.branch_id,
            product_id=product_id,
            filters=ProductStockCountHistoryFilters(
                date_from=requested.date_from,
                date_to=requested.date_to,
                warehouse_id=requested.warehouse_id,
            ),
        )

    except (StockCountQueryError, ValueError) as exc:
        return _json_error(str(exc), 400)

    if result is None:
        return _json_error(
            "Product not found.",
            404,
        )

    return jsonify(
        {
            "ok": True,
            "items": result,
        }
    )


@bp.post("/products/uom-remediation-reviews")
@require_permission("products.edit")
def create_uom_remediation_review():
    """
    Create a pending human-governance review for one tenant UOM.

    This endpoint persists review evidence only. It does not
    execute operational UOM remediation.
    """
    identity = _current_identity()
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return _json_error(
            "A remediation review object is required.",
            400,
        )

    source_uom_id = str(
        data.get("source_uom_id") or ""
    ).strip()

    if not source_uom_id:
        return _json_error(
            "source_uom_id is required.",
            400,
        )

    try:
        review = TenantUOMRemediationReviewService(
            db.session
        ).create_pending_review(
            tenant_id=identity.tenant_id,
            source_uom_id=source_uom_id,
            created_by=identity.user_id,
        )

        db.session.commit()

    except TenantUOMRemediationReviewError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return (
        jsonify(
            {
                "ok": True,
                "message": (
                    "UOM remediation review created."
                ),
                "item": (
                    _serialize_uom_remediation_review(
                        review
                    )
                ),
            }
        ),
        201,
    )


@bp.post(
    "/products/uom-remediation-reviews/"
    "<review_id>/approve"
)
@require_permission("products.edit")
def approve_uom_remediation_review(
    review_id: str,
):
    """
    Approve a pending remediation governance decision.

    Approval records the human decision only. Execution remains
    a separate C5E3 concern.
    """
    identity = _current_identity()
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return _json_error(
            "A remediation approval object is required.",
            400,
        )

    selected_action = str(
        data.get("selected_action") or ""
    ).strip()

    if not selected_action:
        return _json_error(
            "selected_action is required.",
            400,
        )

    product_decisions = data.get(
        "product_decisions"
    )

    if (
        product_decisions is not None
        and not isinstance(
            product_decisions,
            list,
        )
    ):
        return _json_error(
            "product_decisions must be an array.",
            400,
        )

    selected_canonical_uom_id = (
        str(
            data.get(
                "selected_canonical_uom_id"
            )
            or ""
        ).strip()
        or None
    )

    try:
        review = TenantUOMRemediationReviewService(
            db.session
        ).approve_review(
            tenant_id=identity.tenant_id,
            review_id=review_id,
            reviewed_by=identity.user_id,
            selected_action=selected_action,
            selected_canonical_uom_id=(
                selected_canonical_uom_id
            ),
            product_decisions=product_decisions,
            review_reason=data.get(
                "review_reason"
            ),
        )

        db.session.commit()

    except TenantUOMRemediationReviewError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "UOM remediation review approved."
            ),
            "item": (
                _serialize_uom_remediation_review(
                    review
                )
            ),
        }
    )


@bp.post(
    "/products/uom-remediation-reviews/"
    "<review_id>/reject"
)
@require_permission("products.edit")
def reject_uom_remediation_review(
    review_id: str,
):
    identity = _current_identity()
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return _json_error(
            "A remediation rejection object is required.",
            400,
        )

    try:
        review = TenantUOMRemediationReviewService(
            db.session
        ).reject_review(
            tenant_id=identity.tenant_id,
            review_id=review_id,
            reviewed_by=identity.user_id,
            review_reason=data.get(
                "review_reason"
            ),
        )

        db.session.commit()

    except TenantUOMRemediationReviewError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "UOM remediation review rejected."
            ),
            "item": (
                _serialize_uom_remediation_review(
                    review
                )
            ),
        }
    )


@bp.post(
    "/products/uom-remediation-reviews/"
    "<review_id>/supersede"
)
@require_permission("products.edit")
def supersede_uom_remediation_review(
    review_id: str,
):
    identity = _current_identity()
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return _json_error(
            "A remediation supersession object is required.",
            400,
        )

    try:
        review = TenantUOMRemediationReviewService(
            db.session
        ).supersede_review(
            tenant_id=identity.tenant_id,
            review_id=review_id,
            reviewed_by=identity.user_id,
            review_reason=data.get(
                "review_reason"
            ),
        )

        db.session.commit()

    except TenantUOMRemediationReviewError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "UOM remediation review superseded."
            ),
            "item": (
                _serialize_uom_remediation_review(
                    review
                )
            ),
        }
    )


@bp.get("/products/uom-remediation-reviews")
@require_permission("products.view")
def list_uom_remediation_reviews():
    """
    List tenant-scoped UOM remediation governance reviews.

    This endpoint is read-only and does not execute remediation.
    """
    identity = _current_identity()

    status = request.args.get("status")

    try:
        reviews = TenantUOMRemediationReviewService(
            db.session
        ).list_reviews(
            tenant_id=identity.tenant_id,
            status=status,
        )

    except TenantUOMRemediationReviewError as exc:
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return jsonify(
        {
            "ok": True,
            "count": len(reviews),
            "items": [
                _serialize_uom_remediation_review(
                    review
                )
                for review in reviews
            ],
        }
    )


@bp.get(
    "/products/uom-remediation-reviews/<review_id>"
)
@require_permission("products.view")
def get_uom_remediation_review(
    review_id: str,
):
    """
    Retrieve one tenant-scoped UOM remediation review.

    Stored review evidence is returned alongside current
    read-only stale-plan assessment.
    """
    identity = _current_identity()

    try:
        detail = TenantUOMRemediationReviewService(
            db.session
        ).get_review_detail(
            tenant_id=identity.tenant_id,
            review_id=review_id,
            include_staleness=True,
        )

    except TenantUOMRemediationReviewError as exc:
        return _json_error(
            str(exc),
            exc.status_code,
        )

    return jsonify(
        {
            "ok": True,
            "item": (
                _serialize_uom_remediation_review(
                    detail["review"]
                )
            ),
            "product_decisions": [
                _serialize_uom_remediation_product_decision(
                    decision
                )
                for decision
                in detail["product_decisions"]
            ],
            "staleness": (
                _serialize_uom_remediation_staleness(
                    detail["staleness"]
                )
            ),
        }
    )


@bp.get("/products/<product_id>")
@require_permission("products.view")
def get_product(product_id: str):
    """
    Retrieve a single product belonging to the authenticated tenant.
    """

    identity = _current_identity()

    tenant_id = identity.tenant_id

    product = Product.query.filter_by(
        id=product_id,
        tenant_id=tenant_id,
    ).first()

    if product is None:
        return _json_error("Product not found.", 404)

    return jsonify(
        {
            "ok": True,
            "item": _serialize_product(product),
        }
    )


def _resolve_product_code_unit_id(
    *,
    tenant_id: str,
    product_id: str,
    raw_product_unit_id,
) -> str | None:
    """Validate an optional sellable unit assignment for a product code."""

    if raw_product_unit_id in (None, ""):
        return None

    product_unit_id = str(raw_product_unit_id).strip()
    if not product_unit_id:
        return None

    product_unit = ProductUnit.query.filter_by(
        id=product_unit_id,
        tenant_id=tenant_id,
        product_id=product_id,
        is_active=True,
        can_sell=True,
    ).first()

    if product_unit is None:
        raise ValueError(
            "Selected product unit is not an active, sellable unit "
            "belonging to this product."
        )

    return str(product_unit.id)


def _get_product_for_code_management(
    *,
    product_id: str,
    tenant_id: str,
) -> Product | None:
    return Product.query.filter_by(
        id=product_id,
        tenant_id=tenant_id,
    ).first()


@bp.post("/products/<product_id>/codes")
@require_permission("products.edit")
def create_product_code(product_id: str):
    """Add an optional tenant-owned identifier to an existing product."""

    identity = _current_identity()
    tenant_id = identity.tenant_id
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return _json_error("A product code object is required.", 400)

    product = _get_product_for_code_management(
        product_id=product_id,
        tenant_id=tenant_id,
    )
    if product is None:
        return _json_error("Product not found.", 404)

    raw_code_type = data.get("code_type")
    raw_code_value = data.get("code_value")
    if not isinstance(raw_code_type, str):
        return _json_error("code_type must be a string.", 400)
    if not isinstance(raw_code_value, str):
        return _json_error("code_value must be a string.", 400)

    code_type = raw_code_type.strip()
    code_value = raw_code_value.strip()
    is_primary = data.get("is_primary", False)

    if not code_type or len(code_type) > 20:
        return _json_error(
            "code_type is required and must not exceed 20 characters.",
            400,
        )
    if not code_value or len(code_value) > 200:
        return _json_error(
            "code_value is required and must not exceed 200 characters.",
            400,
        )
    if not isinstance(is_primary, bool):
        return _json_error("is_primary must be a boolean.", 400)

    duplicate = ProductCode.query.filter_by(
        tenant_id=tenant_id,
        code_value=code_value,
    ).first()
    if duplicate is not None:
        return _json_error(
            f"Product code already exists: {code_value}",
            409,
        )

    try:
        product_unit_id = _resolve_product_code_unit_id(
            tenant_id=tenant_id,
            product_id=product.id,
            raw_product_unit_id=data.get("product_unit_id"),
        )

        has_primary = ProductCode.query.filter_by(
            tenant_id=tenant_id,
            product_id=product.id,
            is_primary=True,
        ).first() is not None
        make_primary = is_primary or not has_primary

        if make_primary:
            ProductCode.query.filter_by(
                tenant_id=tenant_id,
                product_id=product.id,
                is_primary=True,
            ).update(
                {ProductCode.is_primary: False},
                synchronize_session=False,
            )

        db.session.add(
            ProductCode(
                tenant_id=tenant_id,
                product_id=product.id,
                product_unit_id=product_unit_id,
                code_type=code_type,
                code_value=code_value,
                is_primary=make_primary,
                generated_by_system=False,
            )
        )
        db.session.flush()
        db.session.commit()

    except ValueError as exc:
        db.session.rollback()
        return _json_error(str(exc), 400)
    except IntegrityError:
        db.session.rollback()
        return _json_error(
            f"Product code already exists: {code_value}",
            409,
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error adding product code.")
        return _json_error("Failed to add product code.", 500)

    return jsonify(
        {
            "ok": True,
            "message": "Product code added.",
            "item": _serialize_product(product),
        }
    ), 201


@bp.patch("/products/<product_id>/codes/<code_id>")
@require_permission("products.edit")
def update_product_code(product_id: str, code_id: str):
    """Update one identifier without changing product or stock data."""

    identity = _current_identity()
    tenant_id = identity.tenant_id
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return _json_error("A product code update object is required.", 400)

    product = _get_product_for_code_management(
        product_id=product_id,
        tenant_id=tenant_id,
    )
    if product is None:
        return _json_error("Product not found.", 404)

    code = ProductCode.query.filter_by(
        id=code_id,
        tenant_id=tenant_id,
        product_id=product.id,
    ).first()
    if code is None:
        return _json_error("Product code not found.", 404)

    allowed_fields = {
        "code_type",
        "code_value",
        "product_unit_id",
        "is_primary",
    }
    unsupported = sorted(set(data) - allowed_fields)
    if unsupported:
        return _json_error(
            "Unsupported product code fields: " + ", ".join(unsupported) + ".",
            400,
        )

    new_type = code.code_type
    if "code_type" in data:
        raw_code_type = data.get("code_type")
        if not isinstance(raw_code_type, str):
            return _json_error("code_type must be a string.", 400)
        new_type = raw_code_type.strip()
        if not new_type or len(new_type) > 20:
            return _json_error(
                "code_type is required and must not exceed 20 characters.",
                400,
            )

    new_value = code.code_value
    if "code_value" in data:
        raw_code_value = data.get("code_value")
        if not isinstance(raw_code_value, str):
            return _json_error("code_value must be a string.", 400)
        new_value = raw_code_value.strip()
        if not new_value or len(new_value) > 200:
            return _json_error(
                "code_value is required and must not exceed 200 characters.",
                400,
            )
        duplicate = ProductCode.query.filter(
            ProductCode.tenant_id == tenant_id,
            ProductCode.code_value == new_value,
            ProductCode.id != code.id,
        ).first()
        if duplicate is not None:
            return _json_error(
                f"Product code already exists: {new_value}",
                409,
            )

    if "is_primary" in data and not isinstance(data["is_primary"], bool):
        return _json_error("is_primary must be a boolean.", 400)

    was_primary = code.is_primary

    try:
        if "product_unit_id" in data:
            raw_unit_id = data.get("product_unit_id")
            submitted_unit_id = (
                str(raw_unit_id).strip()
                if raw_unit_id not in (None, "")
                else None
            )
            existing_unit_id = (
                str(code.product_unit_id)
                if code.product_unit_id is not None
                else None
            )

            # Preserve an unchanged existing assignment, even if its unit
            # has since become inactive or non-sellable.
            if submitted_unit_id != existing_unit_id:
                code.product_unit_id = _resolve_product_code_unit_id(
                    tenant_id=tenant_id,
                    product_id=product.id,
                    raw_product_unit_id=raw_unit_id,
                )

        code.code_type = new_type
        code.code_value = new_value

        if data.get("is_primary") is True:
            ProductCode.query.filter(
                ProductCode.tenant_id == tenant_id,
                ProductCode.product_id == product.id,
                ProductCode.id != code.id,
                ProductCode.is_primary.is_(True),
            ).update(
                {ProductCode.is_primary: False},
                synchronize_session=False,
            )
            code.is_primary = True
        elif data.get("is_primary") is False:
            code.is_primary = False
            if was_primary:
                replacement = (
                    ProductCode.query.filter(
                        ProductCode.tenant_id == tenant_id,
                        ProductCode.product_id == product.id,
                        ProductCode.id != code.id,
                    )
                    .order_by(ProductCode.created_at.asc(), ProductCode.id.asc())
                    .first()
                )
                if replacement is not None:
                    replacement.is_primary = True
                else:
                    # A product with one remaining code must retain a primary.
                    code.is_primary = True

        db.session.flush()
        db.session.commit()

    except ValueError as exc:
        db.session.rollback()
        return _json_error(str(exc), 400)
    except IntegrityError:
        db.session.rollback()
        return _json_error(
            f"Product code already exists: {new_value}",
            409,
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error updating product code.")
        return _json_error("Failed to update product code.", 500)

    return jsonify(
        {
            "ok": True,
            "message": "Product code updated.",
            "item": _serialize_product(product),
        }
    ), 200


@bp.delete("/products/<product_id>/codes/<code_id>")
@require_permission("products.edit")
def delete_product_code(product_id: str, code_id: str):
    """Remove one identifier, promoting a remaining code when necessary."""

    identity = _current_identity()
    tenant_id = identity.tenant_id

    product = _get_product_for_code_management(
        product_id=product_id,
        tenant_id=tenant_id,
    )
    if product is None:
        return _json_error("Product not found.", 404)

    code = ProductCode.query.filter_by(
        id=code_id,
        tenant_id=tenant_id,
        product_id=product.id,
    ).first()
    if code is None:
        return _json_error("Product code not found.", 404)

    was_primary = code.is_primary

    try:
        db.session.delete(code)
        db.session.flush()

        if was_primary:
            replacement = (
                ProductCode.query.filter_by(
                    tenant_id=tenant_id,
                    product_id=product.id,
                )
                .order_by(ProductCode.created_at.asc(), ProductCode.id.asc())
                .first()
            )
            if replacement is not None:
                replacement.is_primary = True

        db.session.commit()

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unexpected error removing product code.")
        return _json_error("Failed to remove product code.", 500)

    return jsonify(
        {
            "ok": True,
            "message": "Product code removed.",
            "item": _serialize_product(product),
        }
    ), 200


@bp.get("/products/<product_id>/units")
@require_permission("products.units.read")
def list_product_units(product_id: str):
    identity = _current_identity()
    tenant_id = identity.tenant_id

    product = Product.query.filter_by(
        id=product_id,
        tenant_id=tenant_id,
    ).first()

    if product is None:
        return _json_error("Product not found.", 404)

    units = (
        ProductUnit.query.filter_by(
            tenant_id=tenant_id,
            product_id=product.id,
        )
        .order_by(ProductUnit.is_base.desc(), ProductUnit.created_at.asc())
        .all()
    )

    return jsonify(
        {
            "ok": True,
            "items": [_serialize_product_unit(unit) for unit in units],
        }
    )


@bp.post("/products/<product_id>/units")
@require_permission("products.units.create")
def create_product_unit(product_id: str):
    identity = _current_identity()
    tenant_id = identity.tenant_id
    data = request.get_json(silent=True) or {}

    try:
        unit_id = (
            str(data.get("unit_id") or "").strip()
            or None
        )

        if unit_id is None:
            unit = ProductReferenceService(
                db.session
            ).resolve_unit(
                tenant_id=tenant_id,
                unit_code=data.get("unit_code"),
                unit_name=data.get("unit_name"),
            )

            if unit is None:
                return _json_error(
                    "unit_id or unit_code/unit_name is required."
                )

            unit_id = str(unit.id)

        service = ProductUnitCommandService(
            db.session
        )

        product_unit = service.create(
            tenant_id=tenant_id,
            product_id=product_id,
            unit_id=unit_id,
            conversion_factor_to_base=data.get(
                "conversion_factor_to_base"
            ),
            can_sell=data.get(
                "can_sell",
                True,
            ),
            can_receive=data.get(
                "can_receive",
                True,
            ),
            sale_price=data.get("sale_price"),
            minimum_sale_price=data.get(
                "minimum_sale_price"
            ),
        )

        db.session.commit()

    except ProductUnitConflictError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            409,
        )

    except ProductUnitNotFoundError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            404,
        )

    except (
        ProductUnitValidationError,
        ValueError,
    ) as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            400,
        )

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to create product unit: {exc}",
            500,
        )

    return (
        jsonify(
            {
                "ok": True,
                "message": (
                    "Product unit created successfully."
                ),
                "item": _serialize_product_unit(
                    product_unit
                ),
            }
        ),
        201,
    )


@bp.patch(
    "/products/<product_id>/units/<product_unit_id>"
)
@require_permission("products.units.edit")
def update_product_unit(
    product_id: str,
    product_unit_id: str,
):
    identity = _current_identity()
    tenant_id = identity.tenant_id
    data = request.get_json(silent=True) or {}

    try:
        service = ProductUnitCommandService(
            db.session
        )

        product_unit = service.update(
            tenant_id=tenant_id,
            product_id=product_id,
            product_unit_id=product_unit_id,
            changes=data,
        )

        db.session.commit()

    except ProductUnitNotFoundError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            404,
        )

    except ProductUnitValidationError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            400,
        )

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to update product unit: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "Product unit updated successfully."
            ),
            "item": _serialize_product_unit(
                product_unit
            ),
        }
    )


@bp.post(
    "/products/<product_id>/units/"
    "<product_unit_id>/archive"
)
@require_permission("products.units.archive")
def archive_product_unit(
    product_id: str,
    product_unit_id: str,
):
    identity = _current_identity()
    tenant_id = identity.tenant_id

    try:
        service = ProductUnitCommandService(
            db.session
        )

        result = service.archive(
            tenant_id=tenant_id,
            product_id=product_id,
            product_unit_id=product_unit_id,
        )

        db.session.commit()

    except ProductUnitNotFoundError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            404,
        )

    except ProductUnitValidationError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            400,
        )

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to archive product unit: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "Product unit archived successfully."
                if result.changed
                else "Product unit was already archived."
            ),
            "item": _serialize_product_unit(
                result.product_unit
            ),
        }
    )


@bp.post(
    "/products/<product_id>/units/"
    "<product_unit_id>/restore"
)
@require_permission("products.units.archive")
def restore_product_unit(
    product_id: str,
    product_unit_id: str,
):
    identity = _current_identity()
    tenant_id = identity.tenant_id

    try:
        service = ProductUnitCommandService(
            db.session
        )

        result = service.restore(
            tenant_id=tenant_id,
            product_id=product_id,
            product_unit_id=product_unit_id,
        )

        db.session.commit()

    except ProductUnitNotFoundError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            404,
        )

    except ProductUnitValidationError as exc:
        db.session.rollback()
        return _json_error(
            str(exc),
            400,
        )

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to restore product unit: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "Product unit restored successfully."
                if result.changed
                else "Product unit was already active."
            ),
            "item": _serialize_product_unit(
                result.product_unit
            ),
        }
    )


@bp.post("/products")
@require_permission("products.create")
def create_product():
    """
    Create a product within the authenticated tenant.

    Tenant ownership is derived from the authenticated JWT and cannot
    be supplied or overridden by the client.
    """

    identity = _current_identity()

    tenant_id = identity.tenant_id

    data = request.get_json(silent=True) or {}

    internal_sku = (data.get("internal_sku") or "").strip()
    name = (data.get("name") or "").strip()

    if not name:
        return _json_error("name is required.")

    try:
        # -------------------------------------------------------------
        # Internal SKU
        # -------------------------------------------------------------

        identity_service = ProductIdentityService(
            db.session
        )

        internal_sku = identity_service.resolve_internal_sku(
            tenant_id=tenant_id,
            supplied_sku=internal_sku,
        )

        # -------------------------------------------------------------
        # Tax Code
        # -------------------------------------------------------------

        requested_tax_code = (
            data.get("tax_code") or ""
        ).strip()

        resolved_tax_code = None

        if requested_tax_code:
            tax_code = TaxCode.query.filter_by(
                tenant_id=tenant_id,
                code=requested_tax_code,
                is_active=True,
            ).first()

            if tax_code is None:
                return _json_error(
                    "tax_code is invalid or inactive for this tenant.",
                    400,
                )

            resolved_tax_code = tax_code.code
        category_id = data.get("category_id")
        brand_id = data.get("brand_id")
        unit_id = data.get("unit_id")

        product_type = (
            (data.get("product_type") or "stockable").strip()
        )
        track_inventory = _to_bool(
            data.get("track_inventory"),
            True,
        )

        category = None
        brand = None
        unit = None

        # -------------------------------------------------------------
        # Category
        # -------------------------------------------------------------

        if category_id:
            category = ProductCategory.query.filter_by(
                id=category_id,
                tenant_id=tenant_id,
            ).first()

            if category is None:
                return _json_error(
                    "category_id not found for this tenant.",
                    404,
                )
        else:
            category = _get_or_create_category(
                tenant_id,
                data.get("category_name"),
            )

        # -------------------------------------------------------------
        # Brand
        # -------------------------------------------------------------

        if brand_id:
            brand = Brand.query.filter_by(
                id=brand_id,
                tenant_id=tenant_id,
            ).first()

            if brand is None:
                return _json_error(
                    "brand_id not found for this tenant.",
                    404,
                )
        else:
            brand = _get_or_create_brand(
                tenant_id,
                data.get("brand_name"),
            )

        # -------------------------------------------------------------
        # Unit of Measure
        # -------------------------------------------------------------

        if unit_id:
            unit = UnitOfMeasure.query.filter_by(
                id=unit_id,
                tenant_id=tenant_id,
            ).first()

            if unit is None:
                return _json_error(
                    "unit_id not found for this tenant.",
                    404,
                )
        else:
            unit = _get_or_create_unit(
                tenant_id=tenant_id,
                unit_code=data.get("unit_code"),
                unit_name=data.get("unit_name"),
            )

        if track_inventory and unit is None:
            return _json_error(
                "A unit of measure is required for an "
                "inventory-tracked product.",
                400,
            )

        # -------------------------------------------------------------
        # Product
        # -------------------------------------------------------------

        product = Product(
            tenant_id=tenant_id,
            category_id=category.id if category else None,
            brand_id=brand.id if brand else None,
            unit_id=unit.id if unit else None,
            internal_sku=internal_sku,
            supplier_sku=(
                (data.get("supplier_sku") or "").strip()
                or None
            ),
            name=name,
            generic_name=(
                (data.get("generic_name") or "").strip()
                or None
            ),
            description=(
                (data.get("description") or "").strip()
                or None
            ),
            product_type=product_type,
            track_inventory=track_inventory,
            track_batches=_to_bool(
                data.get("track_batches"),
                True,
            ),
            track_expiry=_to_bool(
                data.get("track_expiry"),
                True,
            ),
            requires_prescription=_to_bool(
                data.get("requires_prescription"),
                False,
            ),
            allow_negative_stock=_to_bool(
                data.get("allow_negative_stock"),
                False,
            ),
            reorder_level=_to_decimal(
                data.get("reorder_level"),
                "reorder_level",
                default=Decimal("0"),
            ),
            reorder_qty=_to_decimal(
                data.get("reorder_qty"),
                "reorder_qty",
                default=Decimal("0"),
            ),
            min_sale_price=_to_decimal(
                data.get("min_sale_price"),
                "min_sale_price",
            ),
            default_sale_price=_to_decimal(
                data.get("default_sale_price"),
                "default_sale_price",
            ),
            cost_price=_to_decimal(
                data.get("cost_price"),
                "cost_price",
            ),
            tax_code=resolved_tax_code,
            pack_size=(
                (data.get("pack_size") or "").strip()
                or None
            ),
            manufacturer=(
                (data.get("manufacturer") or "").strip()
                or None
            ),
            country_of_origin=(
                (data.get("country_of_origin") or "").strip()
                or None
            ),
            image_url=(
                (data.get("image_url") or "").strip()
                or None
            ),
            # Product lifecycle state is not client-controlled during
            # creation. New products always enter the catalogue as active.
            # Archive and restore operations own lifecycle transitions.
            is_active=True,
        )

        db.session.add(product)
        db.session.flush()

        if unit:
            db.session.add(
                ProductUnit(
                    tenant_id=tenant_id,
                    product_id=product.id,
                    unit_id=unit.id,
                    conversion_factor_to_base=Decimal("1"),
                    is_base=True,
                    can_sell=True,
                    can_receive=True,
                    sale_price=product.default_sale_price,
                    minimum_sale_price=product.min_sale_price,
                    is_active=True,
                )
            )

        # -------------------------------------------------------------
        # Product Codes
        # -------------------------------------------------------------

        codes = data.get("codes") or []

        if isinstance(codes, list):
            for code in codes:

                if not isinstance(code, dict):
                    continue

                code_type = (
                    code.get("code_type") or ""
                ).strip()

                code_value = (
                    code.get("code_value") or ""
                ).strip()

                if not code_type or not code_value:
                    continue

                duplicate_code = ProductCode.query.filter_by(
                    tenant_id=tenant_id,
                    code_value=code_value,
                ).first()

                if duplicate_code:
                    db.session.rollback()

                    return _json_error(
                        f"Product code already exists: {code_value}",
                        409,
                    )

                product_unit_id = (code.get("product_unit_id") or "").strip() or None
                if product_unit_id:
                    product_unit = ProductUnit.query.filter_by(
                        id=product_unit_id,
                        tenant_id=tenant_id,
                        product_id=product.id,
                    ).first()
                    if product_unit is None:
                        db.session.rollback()
                        return _json_error(
                            f"Product unit not found: {product_unit_id}",
                            404,
                        )

                db.session.add(
                    ProductCode(
                        tenant_id=tenant_id,
                        product_id=product.id,
                        product_unit_id=product_unit_id,
                        code_type=code_type,
                        code_value=code_value,
                        is_primary=_to_bool(
                            code.get("is_primary"),
                            False,
                        ),
                        generated_by_system=_to_bool(
                            code.get("generated_by_system"),
                            False,
                        ),
                    )
                )

        db.session.commit()

    except ProductSkuConflictError as exc:
        db.session.rollback()
        return _json_error(str(exc), 409)

    except (ValueError, ValidationError) as exc:
        db.session.rollback()
        return _json_error(str(exc), 400)

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to create product: {exc}",
            500,
        )

    return (
        jsonify(
            {
                "ok": True,
                "message": "Product created successfully.",
                "item": _serialize_product(product),
            }
        ),
        201,
    )

@bp.patch("/products/<product_id>")
@require_permission("products.edit")
def update_product(product_id: str):
    """
    Update approved product master-data fields.

    Structural identity, inventory configuration, units, codes and lifecycle
    state are intentionally excluded from ordinary product editing.
    """

    identity = _current_identity()
    tenant_id = identity.tenant_id

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return _json_error(
            "A product update object is required.",
            400,
        )

    changes = dict(data)

    try:
        if "category_id" in changes:
            raw_category_id = changes["category_id"]

            if raw_category_id in (None, ""):
                changes["category_id"] = None
            else:
                category = (
                    ProductCategory.query
                    .filter_by(
                        id=str(raw_category_id).strip(),
                        tenant_id=tenant_id,
                        is_active=True,
                    )
                    .first()
                )

                if category is None:
                    raise ProductValidationError(
                        "Selected category is not available."
                    )

                changes["category_id"] = str(category.id)

        if "brand_id" in changes:
            raw_brand_id = changes["brand_id"]

            if raw_brand_id in (None, ""):
                changes["brand_id"] = None
            else:
                brand = (
                    Brand.query
                    .filter_by(
                        id=str(raw_brand_id).strip(),
                        tenant_id=tenant_id,
                        is_active=True,
                    )
                    .first()
                )

                if brand is None:
                    raise ProductValidationError(
                        "Selected brand is not available."
                    )

                changes["brand_id"] = str(brand.id)

        if "tax_code" in changes:
            raw_tax_code = changes["tax_code"]

            if raw_tax_code in (None, ""):
                changes["tax_code"] = None
            else:
                tax_code = (
                    TaxCode.query
                    .filter_by(
                        tenant_id=tenant_id,
                        code=str(raw_tax_code).strip(),
                        is_active=True,
                    )
                    .first()
                )

                if tax_code is None:
                    raise ProductValidationError(
                        "Selected tax code is not available."
                    )

                changes["tax_code"] = tax_code.code

        product = ProductCommandService(
            db.session
        ).update(
            tenant_id=tenant_id,
            product_id=product_id,
            changes=changes,
        )

        db.session.commit()

    except ProductNotFoundError as exc:
        db.session.rollback()
        return _json_error(str(exc), 404)

    except ProductValidationError as exc:
        db.session.rollback()
        return _json_error(str(exc), 400)

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to update product: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": "Product updated.",
            "item": _serialize_product(product),
        }
    ), 200


@bp.delete("/products/<product_id>")
@require_permission("products.delete")
def delete_product(product_id: str):
    """
    Permanently delete an unused archived tenant-owned product.

    A product must already be archived and must have no historical or
    non-zero stock dependencies. Product-owned configuration records and
    zero stock projections may be cleaned up by the command service.
    """

    identity = _current_identity()

    try:
        product = ProductCommandService(
            db.session
        ).delete_permanently(
            tenant_id=identity.tenant_id,
            product_id=product_id,
        )

        deleted_product_id = str(product.id)

        db.session.commit()

    except ProductNotFoundError as exc:
        db.session.rollback()
        return _json_error(str(exc), 404)

    except ProductDeletionBlockedError as exc:
        db.session.rollback()

        return (
            jsonify(
                {
                    "ok": False,
                    "error": str(exc),
                    "code": "PRODUCT_DELETION_BLOCKED",
                    "blockers": [
                        {
                            "code": blocker.code,
                            "count": blocker.count,
                        }
                        for blocker in exc.blockers
                    ],
                }
            ),
            409,
        )

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to permanently delete product: {exc}",
            500,
        )

    return (
        jsonify(
            {
                "ok": True,
                "message": "Product permanently deleted.",
                "id": deleted_product_id,
            }
        ),
        200,
    )


@bp.post("/products/<product_id>/archive")
@require_permission("products.edit")
def archive_product(product_id: str):
    """
    Archive a tenant-owned product.

    Archiving preserves historical records while removing the product from
    normal operational use.
    """

    identity = _current_identity()

    try:
        result = ProductCommandService(
            db.session
        ).archive(
            tenant_id=identity.tenant_id,
            product_id=product_id,
        )

        db.session.commit()

    except ProductNotFoundError as exc:
        db.session.rollback()
        return _json_error(str(exc), 404)

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to archive product: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "Product archived."
                if result.changed
                else "Product is already archived."
            ),
            "item": _serialize_product(
                result.product
            ),
        }
    ), 200


@bp.post("/products/<product_id>/restore")
@require_permission("products.edit")
def restore_product(product_id: str):
    """
    Restore an archived tenant-owned product.
    """

    identity = _current_identity()

    try:
        result = ProductCommandService(
            db.session
        ).restore(
            tenant_id=identity.tenant_id,
            product_id=product_id,
        )

        db.session.commit()

    except ProductNotFoundError as exc:
        db.session.rollback()
        return _json_error(str(exc), 404)

    except Exception as exc:
        db.session.rollback()
        return _json_error(
            f"Failed to restore product: {exc}",
            500,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "Product restored."
                if result.changed
                else "Product is already active."
            ),
            "item": _serialize_product(
                result.product
            ),
        }
    ), 200


@bp.get("/products/tax-codes")
@require_permission("products.view")
def list_product_tax_codes():
    """
    Return active product tax classifications for the authenticated tenant.

    Tax configuration is tenant-owned. The client cannot request or inspect
    another tenant's tax-code catalogue.
    """

    identity = _current_identity()
    tenant_id = identity.tenant_id

    tax_codes = (
        TaxCode.query
        .filter_by(
            tenant_id=tenant_id,
            is_active=True,
        )
        .order_by(
            TaxCode.rate.asc(),
            TaxCode.code.asc(),
        )
        .all()
    )

    return jsonify(
        {
            "ok": True,
            "items": [
                {
                    "id": str(tax_code.id),
                    "code": tax_code.code,
                    "name": tax_code.name,
                    "rate": str(tax_code.rate),
                    "description": tax_code.description,
                }
                for tax_code in tax_codes
            ],
        }
    ), 200


@bp.get("/products/by-code/<code_value>")
@require_permission("products.view")
def get_product_by_code(code_value: str):
    """
    Retrieve a product using one of its registered product codes.

    Tenant access is derived from the authenticated JWT rather than
    client-supplied request parameters.
    """

    identity = _current_identity()
    tenant_id = identity.tenant_id

    code = ProductCode.query.filter_by(
        tenant_id=tenant_id,
        code_value=code_value,
    ).first()

    if code is None:
        return _json_error("Product code not found.", 404)

    product = Product.query.filter_by(
        id=code.product_id,
        tenant_id=tenant_id,
    ).first()

    if product is None:
        return _json_error("Product not found.", 404)

    return jsonify(
        {
            "ok": True,
            "item": _serialize_product(product),
        }
    )
