from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy import text

from app.api.errors import register_error_handlers
from app.api.products import bp as products_bp
from app.auth.exceptions import PermissionDeniedError
from app.extensions import db
from app.models import (
    Brand,
    DispensingRecord,
    GoodsReceiptItem,
    InventoryBatch,
    InventoryMovement,
    MasterItem,
    Product,
    ProductCategory,
    ProductCode,
    ProductUnit,
    SaleItem,
    SaleRefundItem,
    StockAdjustmentItem,
    StockBalance,
    StockCountItem,
    TaxCode,
    Tenant,
    UnitOfMeasure,
)


@pytest.fixture()
def app_context():
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        TESTING=True,
    )
    db.init_app(app)
    app.register_blueprint(products_bp, url_prefix="/api")
    register_error_handlers(app)

    with app.app_context():
        Tenant.__table__.create(db.engine)
        ProductCategory.__table__.create(db.engine)
        Brand.__table__.create(db.engine)
        UnitOfMeasure.__table__.create(db.engine)
        TaxCode.__table__.create(db.engine)
        MasterItem.__table__.create(db.engine)
        Product.__table__.create(db.engine)

        # Product permanent-deletion eligibility inspects every direct
        # operational dependency even when no dependency rows exist.
        InventoryBatch.__table__.create(db.engine)
        StockBalance.__table__.create(db.engine)
        InventoryMovement.__table__.create(db.engine)
        GoodsReceiptItem.__table__.create(db.engine)
        StockCountItem.__table__.create(db.engine)
        StockAdjustmentItem.__table__.create(db.engine)
        SaleItem.__table__.create(db.engine)
        DispensingRecord.__table__.create(db.engine)
        SaleRefundItem.__table__.create(db.engine)

        ProductUnit.__table__.create(db.engine)

        if db.engine.dialect.name == "sqlite":
            with db.engine.begin() as connection:
                connection.execute(
                    text(
                        "DROP INDEX IF EXISTS "
                        "ix_product_units_one_base_per_product"
                    )
                )
                connection.execute(
                    text(
                        "CREATE UNIQUE INDEX "
                        "ix_product_units_one_base_per_product "
                        "ON product_units "
                        "(tenant_id, product_id) "
                        "WHERE is_base = 1"
                    )
                )

        ProductCode.__table__.create(db.engine)

        db.session.add_all(
            [
                Tenant(
                    id="tenant-1",
                    legal_name="Tenant 1",
                    display_name="Tenant 1",
                ),
                Tenant(
                    id="tenant-2",
                    legal_name="Tenant 2",
                    display_name="Tenant 2",
                ),
            ]
        )
        db.session.commit()

        yield app

        db.session.remove()
        ProductCode.__table__.drop(db.engine)
        ProductUnit.__table__.drop(db.engine)

        SaleRefundItem.__table__.drop(db.engine)
        DispensingRecord.__table__.drop(db.engine)
        SaleItem.__table__.drop(db.engine)
        StockAdjustmentItem.__table__.drop(db.engine)
        StockCountItem.__table__.drop(db.engine)
        GoodsReceiptItem.__table__.drop(db.engine)
        InventoryMovement.__table__.drop(db.engine)
        StockBalance.__table__.drop(db.engine)
        InventoryBatch.__table__.drop(db.engine)

        Product.__table__.drop(db.engine)
        MasterItem.__table__.drop(db.engine)
        TaxCode.__table__.drop(db.engine)
        UnitOfMeasure.__table__.drop(db.engine)
        Brand.__table__.drop(db.engine)
        ProductCategory.__table__.drop(db.engine)
        Tenant.__table__.drop(db.engine)


@pytest.fixture()
def client(app_context, monkeypatch: pytest.MonkeyPatch):
    identity = SimpleNamespace(
        user_id="user-1",
        tenant_id="tenant-1",
        branch_id="branch-1",
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.api.products.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.authorization_service.authorize",
        lambda *args, **kwargs: None,
    )

    return app_context.test_client()


def add_product(
    tenant_id: str,
    sku: str,
    name: str,
    *,
    supplier_sku: str | None = None,
    generic_name: str | None = None,
    product_type: str = "stockable",
    is_active: bool = True,
) -> Product:
    product = Product(
        tenant_id=tenant_id,
        internal_sku=sku,
        supplier_sku=supplier_sku,
        name=name,
        generic_name=generic_name,
        product_type=product_type,
        is_active=is_active,
    )
    db.session.add(product)
    db.session.flush()
    return product


def test_product_list_empty_envelope(client):
    response = client.get("/api/products")

    assert response.status_code == 200
    assert response.json == {
        "ok": True,
        "count": 0,
        "items": [],
    }


def test_product_units_endpoint_lists_product_specific_units(client):
    unit = UnitOfMeasure(
        id="unit-box",
        tenant_id="tenant-1",
        code="BOX",
        name="Box",
    )
    product = Product(
        id="product-1",
        tenant_id="tenant-1",
        internal_sku="SKU-001",
        name="Paracetamol",
        unit_id="unit-box",
    )
    product_unit = ProductUnit(
        id="product-unit-1",
        tenant_id="tenant-1",
        product_id="product-1",
        unit_id="unit-box",
        conversion_factor_to_base=Decimal("10.000000"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("120.00"),
        minimum_sale_price=Decimal("100.00"),
        is_active=True,
    )
    db.session.add_all([unit, product, product_unit])
    db.session.commit()

    response = client.get("/api/products/product-1/units")

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["items"] == [
        {
            "id": "product-unit-1",
            "tenant_id": "tenant-1",
            "product_id": "product-1",
            "unit": {
                "id": "unit-box",
                "code": "BOX",
                "name": "Box",
            },
            "conversion_factor_to_base": "10.000000",
            "is_base": False,
            "can_sell": True,
            "can_receive": True,
            "sale_price": "120.00",
            "minimum_sale_price": "100.00",
            "is_active": True,
            "created_at": product_unit.created_at.isoformat(),
            "updated_at": product_unit.updated_at.isoformat(),
        }
    ]


def test_product_list_returns_serialized_tenant_products(client):
    add_product(
        "tenant-1",
        "SKU-001",
        "Paracetamol 500mg",
        supplier_sku="SUP-001",
        generic_name="Paracetamol",
    )
    add_product(
        "tenant-2",
        "SKU-002",
        "Hidden Tenant Product",
    )
    db.session.commit()

    response = client.get("/api/products")

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["count"] == 1
    assert len(response.json["items"]) == 1

    item = response.json["items"][0]
    assert item["tenant_id"] == "tenant-1"
    assert item["internal_sku"] == "SKU-001"
    assert item["supplier_sku"] == "SUP-001"
    assert item["name"] == "Paracetamol 500mg"
    assert item["generic_name"] == "Paracetamol"
    assert item["product_type"] == "stockable"
    assert item["track_inventory"] is True
    assert item["requires_prescription"] is False
    assert item["category"] is None
    assert item["brand"] is None
    assert item["unit"] is None
    assert item["codes"] == []


def test_product_list_search_is_tenant_scoped(client):
    add_product(
        "tenant-1",
        "SKU-001",
        "Amoxicillin",
        generic_name="Amoxicillin",
    )
    add_product(
        "tenant-2",
        "SKU-002",
        "Tenant Two Match",
        supplier_sku="MATCH-ONLY-OTHER-TENANT",
    )
    db.session.commit()

    response = client.get("/api/products?search=match")

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["count"] == 0
    assert response.json["items"] == []


def test_product_list_search_matches_supported_fields(client):
    add_product(
        "tenant-1",
        "SKU-001",
        "Cetirizine",
        supplier_sku="ALLERGY-001",
    )
    add_product(
        "tenant-1",
        "SKU-002",
        "Ibuprofen",
    )
    db.session.commit()

    response = client.get("/api/products?search=allergy")

    assert response.status_code == 200
    assert response.json["count"] == 1
    assert response.json["items"][0]["internal_sku"] == "SKU-001"


def test_product_list_search_matches_barcodes_without_duplicates(client):
    product = add_product("tenant-1", "SKU-BAR", "Barcode Product")
    db.session.add_all([
        ProductCode(
            tenant_id="tenant-1",
            product_id=product.id,
            code_type="barcode",
            code_value="BARCODE-SEARCH-001",
        ),
        ProductCode(
            tenant_id="tenant-1",
            product_id=product.id,
            code_type="barcode",
            code_value="BARCODE-SEARCH-002",
        ),
        ProductCode(
            tenant_id="tenant-2",
            product_id=add_product(
                "tenant-2", "SKU-OTHER-BAR", "Other Tenant Barcode Product"
            ).id,
            code_type="barcode",
            code_value="BARCODE-SEARCH-003",
        ),
    ])
    db.session.commit()

    response = client.get("/api/products?search=BARCODE-SEARCH")

    assert response.status_code == 200
    assert response.json["count"] == 1
    assert [item["id"] for item in response.json["items"]] == [product.id]


def test_product_list_barcode_search_does_not_match_other_tenant(client):
    other_product = add_product(
        "tenant-2", "SKU-OTHER-ONLY", "Other Tenant Only"
    )
    db.session.add(
        ProductCode(
            tenant_id="tenant-2",
            product_id=other_product.id,
            code_type="barcode",
            code_value="PRIVATE-OTHER-TENANT-BARCODE",
        )
    )
    db.session.commit()

    response = client.get(
        "/api/products?search=PRIVATE-OTHER-TENANT-BARCODE"
    )

    assert response.status_code == 200
    assert response.json["count"] == 0
    assert response.json["items"] == []


def test_product_list_pagination_count_is_tenant_scoped(client):
    add_product("tenant-1", "SKU-001", "Alpha")
    add_product("tenant-1", "SKU-002", "Beta")
    add_product("tenant-1", "SKU-003", "Gamma")
    add_product("tenant-2", "SKU-004", "Other Tenant")
    db.session.commit()

    response = client.get("/api/products?page=2&per_page=1")

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["count"] == 3
    assert len(response.json["items"]) == 1
    assert response.json["items"][0]["name"] == "Beta"


def test_product_list_rejects_invalid_pagination(client):
    response = client.get("/api/products?page=0&per_page=25")

    assert response.status_code == 400
    assert response.json == {
        "ok": False,
        "error": "page must be a positive integer.",
    }


def test_product_list_missing_permission_is_rejected(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
):
    identity = SimpleNamespace(
        user_id="user-1",
        tenant_id="tenant-1",
        branch_id=None,
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.api.products.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.authorization_service.authorize",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            PermissionDeniedError("Permission denied.")
        ),
    )

    response = app_context.test_client().get("/api/products")

    assert response.status_code == 403
    assert response.json["error"]["code"] == "AUTHORIZATION_DENIED"


def test_product_detail_and_by_code_remain_tenant_scoped(client):
    product = add_product(
        "tenant-1",
        "SKU-001",
        "Insulin",
    )
    db.session.add(
        ProductCode(
            tenant_id="tenant-1",
            product_id=product.id,
            code_type="barcode",
            code_value="BAR-001",
            is_primary=True,
            generated_by_system=False,
        )
    )
    db.session.commit()

    detail_response = client.get(f"/api/products/{product.id}")
    code_response = client.get("/api/products/by-code/BAR-001")

    assert detail_response.status_code == 200
    assert detail_response.json["item"]["id"] == product.id
    assert code_response.status_code == 200
    assert code_response.json["item"]["id"] == product.id
    assert code_response.json["item"]["codes"][0]["code_value"] == "BAR-001"


# ============================================================================
# Product lifecycle contract
# ============================================================================


def test_archive_product_archives_active_product(client):
    product = add_product(
        "tenant-1",
        "ARCHIVE-001",
        "Archive Product",
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/archive"
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["id"] == product_id
    assert response.json["item"]["tenant_id"] == "tenant-1"
    assert response.json["item"]["is_active"] is False

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.is_active is False


def test_archive_product_is_idempotent(client):
    product = add_product(
        "tenant-1",
        "ARCHIVE-002",
        "Already Archived Product",
        is_active=False,
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/archive"
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["id"] == product_id
    assert response.json["item"]["is_active"] is False

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.is_active is False


def test_restore_product_restores_archived_product(client):
    product = add_product(
        "tenant-1",
        "RESTORE-001",
        "Restore Product",
        is_active=False,
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/restore"
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["id"] == product_id
    assert response.json["item"]["tenant_id"] == "tenant-1"
    assert response.json["item"]["is_active"] is True

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.is_active is True


def test_restore_product_is_idempotent(client):
    product = add_product(
        "tenant-1",
        "RESTORE-002",
        "Already Active Product",
        is_active=True,
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/restore"
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["id"] == product_id
    assert response.json["item"]["is_active"] is True

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.is_active is True


def test_archive_product_cannot_cross_tenant_boundary(client):
    product = add_product(
        "tenant-2",
        "OTHER-ARCHIVE-001",
        "Other Tenant Product",
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/archive"
    )

    assert response.status_code == 404

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.tenant_id == "tenant-2"
    assert persisted.is_active is True


def test_restore_product_cannot_cross_tenant_boundary(client):
    product = add_product(
        "tenant-2",
        "OTHER-RESTORE-001",
        "Other Tenant Archived Product",
        is_active=False,
    )
    product_id = product.id

    db.session.commit()

    response = client.post(
        f"/api/products/{product_id}/restore"
    )

    assert response.status_code == 404

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.tenant_id == "tenant-2"
    assert persisted.is_active is False


def test_product_lifecycle_preserves_product_unit_state(client):
    unit = UnitOfMeasure(
        id="lifecycle-unit-box",
        tenant_id="tenant-1",
        code="LBOX",
        name="Lifecycle Box",
    )

    product = add_product(
        "tenant-1",
        "LIFECYCLE-UNIT-001",
        "Lifecycle Unit Product",
    )
    product_id = product.id

    product_unit = ProductUnit(
        id="lifecycle-product-unit",
        tenant_id="tenant-1",
        product_id=product_id,
        unit_id="lifecycle-unit-box",
        conversion_factor_to_base=Decimal("10.000000"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("100.00"),
        minimum_sale_price=Decimal("90.00"),
        is_active=True,
    )

    db.session.add_all([unit, product_unit])
    db.session.commit()

    archive_response = client.post(
        f"/api/products/{product_id}/archive"
    )

    assert archive_response.status_code == 200

    db.session.expire_all()

    persisted_unit = db.session.get(
        ProductUnit,
        "lifecycle-product-unit",
    )

    assert persisted_unit is not None
    assert persisted_unit.is_active is True

    restore_response = client.post(
        f"/api/products/{product_id}/restore"
    )

    assert restore_response.status_code == 200

    db.session.expire_all()

    persisted_unit = db.session.get(
        ProductUnit,
        "lifecycle-product-unit",
    )

    assert persisted_unit is not None
    assert persisted_unit.is_active is True


# ============================================================================
# Product lifecycle authorization contract
# ============================================================================


@pytest.mark.parametrize(
    "action",
    [
        "archive",
        "restore",
    ],
)
def test_product_lifecycle_requires_authentication(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
):
    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: None,
    )

    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: None,
    )

    response = app_context.test_client().post(
        f"/api/products/product-1/{action}"
    )

    assert response.status_code == 401
    assert response.json["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "action",
    [
        "archive",
        "restore",
    ],
)
def test_product_lifecycle_requires_products_edit_permission(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
):
    identity = SimpleNamespace(
        user_id="user-1",
        tenant_id="tenant-1",
        branch_id="branch-1",
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.api.products.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.authorization_service.authorize",
        lambda *args, **kwargs: (
            _ for _ in ()
        ).throw(
            PermissionDeniedError(
                "Permission denied."
            )
        ),
    )

    response = app_context.test_client().post(
        f"/api/products/product-1/{action}"
    )

    assert response.status_code == 403
    assert (
        response.json["error"]["code"]
        == "AUTHORIZATION_DENIED"
    )


def test_new_product_always_starts_active(client):
    response = client.post(
        "/api/products",
        json={
            "internal_sku": "LIFECYCLE-CREATE-001",
            "name": "Lifecycle Creation Product",
            "unit_code": "LIFECYCLE-EA",
            "unit_name": "Each",
            "is_active": False,
        },
    )

    assert response.status_code == 201
    assert response.json["ok"] is True
    assert response.json["item"]["is_active"] is True

    product_id = response.json["item"]["id"]

    persisted = db.session.get(
        Product,
        product_id,
    )

    assert persisted is not None
    assert persisted.is_active is True


# ============================================================================
# Product update contract
# ============================================================================


def test_update_product_changes_approved_fields(client):
    product = add_product(
        "tenant-1",
        "EDIT-API-001",
        "Old Product Name",
        supplier_sku="OLD-SUPPLIER",
    )
    product_id = product.id

    db.session.commit()

    response = client.patch(
        f"/api/products/{product_id}",
        json={
            "name": "Updated Product Name",
            "supplier_sku": "SUPPLIER-002",
            "generic_name": "Updated Generic",
            "default_sale_price": "125.50",
            "cost_price": "80.25",
            "reorder_level": "4",
            "reorder_qty": "12",
            "requires_prescription": True,
            "allow_negative_stock": True,
            "manufacturer": "Example Manufacturer",
        },
    )

    assert response.status_code == 200
    assert response.json["ok"] is True

    item = response.json["item"]

    assert item["id"] == product_id
    assert item["name"] == "Updated Product Name"
    assert item["supplier_sku"] == "SUPPLIER-002"
    assert item["generic_name"] == "Updated Generic"
    assert item["default_sale_price"] == "125.50"
    assert item["cost_price"] == "80.25"
    assert item["requires_prescription"] is True
    assert item["allow_negative_stock"] is True
    assert item["manufacturer"] == "Example Manufacturer"
    assert item["is_active"] is True


def test_update_product_accepts_same_tenant_category_brand_and_tax(client):
    category = ProductCategory(
        id="category-edit-1",
        tenant_id="tenant-1",
        name="Medicines",
        is_active=True,
    )

    brand = Brand(
        id="brand-edit-1",
        tenant_id="tenant-1",
        name="Example Brand",
        is_active=True,
    )

    tax_code = TaxCode(
        id="tax-edit-1",
        tenant_id="tenant-1",
        code="VAT16",
        name="VAT 16%",
        rate=Decimal("16.0000"),
        is_active=True,
    )

    product = add_product(
        "tenant-1",
        "EDIT-API-002",
        "Reference Product",
    )
    product_id = product.id

    db.session.add_all([
        category,
        brand,
        tax_code,
    ])
    db.session.commit()

    response = client.patch(
        f"/api/products/{product_id}",
        json={
            "category_id": category.id,
            "brand_id": brand.id,
            "tax_code": tax_code.code,
        },
    )

    assert response.status_code == 200
    assert response.json["ok"] is True

    item = response.json["item"]

    assert item["category"]["id"] == category.id
    assert item["brand"]["id"] == brand.id
    assert item["tax_code"] == "VAT16"


@pytest.mark.parametrize(
    "field,payload",
    [
        (
            "category_id",
            {
                "category_id": "category-other-tenant",
            },
        ),
        (
            "brand_id",
            {
                "brand_id": "brand-other-tenant",
            },
        ),
        (
            "tax_code",
            {
                "tax_code": "OTHER-VAT",
            },
        ),
    ],
)
def test_update_product_rejects_other_tenant_references(
    client,
    field,
    payload,
):
    db.session.add_all(
        [
            ProductCategory(
                id="category-other-tenant",
                tenant_id="tenant-2",
                name="Other Category",
                is_active=True,
            ),
            Brand(
                id="brand-other-tenant",
                tenant_id="tenant-2",
                name="Other Brand",
                is_active=True,
            ),
            TaxCode(
                id="tax-other-tenant",
                tenant_id="tenant-2",
                code="OTHER-VAT",
                name="Other VAT",
                rate=Decimal("10.0000"),
                is_active=True,
            ),
        ]
    )

    product = add_product(
        "tenant-1",
        f"EDIT-OTHER-{field}",
        "Tenant One Product",
    )

    db.session.commit()

    response = client.patch(
        f"/api/products/{product.id}",
        json=payload,
    )

    assert response.status_code == 400
    assert response.json["ok"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"internal_sku": "CHANGED-SKU"},
        {"product_type": "service"},
        {"track_inventory": False},
        {"track_batches": True},
        {"track_expiry": True},
        {"unit_id": "another-unit"},
        {"codes": []},
        {"is_active": False},
    ],
)
def test_update_product_rejects_structural_and_lifecycle_fields(
    client,
    payload,
):
    product = add_product(
        "tenant-1",
        "EDIT-PROTECTED-001",
        "Protected Product",
    )

    db.session.commit()

    response = client.patch(
        f"/api/products/{product.id}",
        json=payload,
    )

    assert response.status_code == 400
    assert response.json["ok"] is False


def test_update_product_cannot_cross_tenant_boundary(client):
    product = add_product(
        "tenant-2",
        "EDIT-OTHER-TENANT-001",
        "Other Tenant Product",
    )
    product_id = product.id

    db.session.commit()

    response = client.patch(
        f"/api/products/{product_id}",
        json={
            "name": "Illegal Change",
        },
    )

    assert response.status_code == 404

    db.session.expire_all()

    persisted = db.session.get(
        Product,
        product_id,
    )

    assert persisted is not None
    assert persisted.name == "Other Tenant Product"


def test_update_product_requires_authentication(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: None,
    )

    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: None,
    )

    response = app_context.test_client().patch(
        "/api/products/product-1",
        json={
            "name": "Updated",
        },
    )

    assert response.status_code == 401


def test_update_product_requires_products_edit_permission(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
):
    identity = SimpleNamespace(
        user_id="user-1",
        tenant_id="tenant-1",
        branch_id="branch-1",
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.api.products.get_current_identity",
        lambda: identity,
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.authorization_service.authorize",
        lambda *args, **kwargs: (
            _ for _ in ()
        ).throw(
            PermissionDeniedError(
                "Permission denied."
            )
        ),
    )

    response = app_context.test_client().patch(
        "/api/products/product-1",
        json={
            "name": "Updated",
        },
    )

    assert response.status_code == 403
    assert (
        response.json["error"]["code"]
        == "AUTHORIZATION_DENIED"
    )


# ============================================================================
# Product permanent deletion contract
# ============================================================================


def test_delete_product_permanently_deletes_archived_unused_product(client):
    product = add_product(
        "tenant-1",
        "DELETE-API-001",
        "Delete API Product",
        is_active=False,
    )
    product_id = product.id

    db.session.commit()

    response = client.delete(
        f"/api/products/{product_id}"
    )

    assert response.status_code == 200
    assert response.json == {
        "ok": True,
        "message": "Product permanently deleted.",
        "id": product_id,
    }

    db.session.expire_all()

    assert db.session.get(Product, product_id) is None


def test_delete_product_requires_archive_first(client):
    product = add_product(
        "tenant-1",
        "DELETE-ACTIVE-001",
        "Active Delete Product",
        is_active=True,
    )
    product_id = product.id

    db.session.commit()

    response = client.delete(
        f"/api/products/{product_id}"
    )

    assert response.status_code == 409
    assert response.json["ok"] is False
    assert response.json["code"] == "PRODUCT_DELETION_BLOCKED"
    assert response.json["blockers"] == []

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.is_active is True


def test_delete_product_cannot_cross_tenant_boundary(client):
    product = add_product(
        "tenant-2",
        "DELETE-OTHER-001",
        "Other Tenant Delete Product",
        is_active=False,
    )
    product_id = product.id

    db.session.commit()

    response = client.delete(
        f"/api/products/{product_id}"
    )

    assert response.status_code == 404

    db.session.expire_all()

    persisted = db.session.get(Product, product_id)

    assert persisted is not None
    assert persisted.tenant_id == "tenant-2"


def test_delete_product_requires_products_delete_permission(
    app_context,
    monkeypatch: pytest.MonkeyPatch,
):
    identity = SimpleNamespace(
        user_id="user-1",
        tenant_id="tenant-1",
        branch_id="branch-1",
    )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.auth.jwt.get_current_identity",
        lambda: identity,
    )
    monkeypatch.setattr(
        "app.api.products.get_current_identity",
        lambda: identity,
    )

    captured = {}

    def deny_delete(*args, **kwargs):
        captured.update(kwargs)

        raise PermissionDeniedError(
            "Permission denied."
        )

    monkeypatch.setattr(
        "app.services.tenant.auth.decorators.authorization_service.authorize",
        deny_delete,
    )

    response = app_context.test_client().delete(
        "/api/products/product-1"
    )

    assert response.status_code == 403
    assert (
        response.json["error"]["code"]
        == "AUTHORIZATION_DENIED"
    )
    assert captured.get("permission") == "products.delete"


def test_create_inventory_product_requires_unit_of_measure(
    client,
):
    response = client.post(
        "/api/products",
        json={
            "internal_sku": "INVENTORY-NO-UOM-001",
            "name": "Inventory Product Without Unit",
            "track_inventory": True,
        },
    )

    assert response.status_code == 400
    assert response.json["ok"] is False
    assert (
        response.json["error"]
        == (
            "A unit of measure is required for an "
            "inventory-tracked product."
        )
    )

    persisted = (
        db.session.query(Product)
        .filter(
            Product.internal_sku
            == "INVENTORY-NO-UOM-001"
        )
        .one_or_none()
    )

    assert persisted is None


def test_create_non_inventory_product_allows_no_unit(
    client,
):
    response = client.post(
        "/api/products",
        json={
            "internal_sku": "NON-INVENTORY-NO-UOM-001",
            "name": "Non Inventory Product Without Unit",
            "track_inventory": False,
        },
    )

    assert response.status_code == 201
    assert response.json["ok"] is True

    item = response.json["item"]

    persisted = db.session.get(
        Product,
        item["id"],
    )

    assert persisted is not None
    assert persisted.track_inventory is False
    assert persisted.unit_id is None

    product_units = (
        db.session.query(ProductUnit)
        .filter(
            ProductUnit.product_id == persisted.id
        )
        .count()
    )

    assert product_units == 0


def test_create_product_duplicate_internal_sku_returns_conflict(client):
    first = client.post(
        "/api/products",
        json={
            "internal_sku": "DUPLICATE-CREATE-001",
            "name": "First Duplicate Test Product",
            "unit_code": "DUPLICATE-EA",
            "unit_name": "Each",
        },
    )

    assert first.status_code == 201
    assert first.json["ok"] is True

    second = client.post(
        "/api/products",
        json={
            "internal_sku": "DUPLICATE-CREATE-001",
            "name": "Second Duplicate Test Product",
            "unit_code": "DUPLICATE-EA",
            "unit_name": "Each",
        },
    )

    assert second.status_code == 409
    assert second.json["ok"] is False
    assert (
        second.json["error"]
        == "A product with that internal_sku already exists."
    )


def test_create_product_defaults_batch_and_expiry_tracking(client):
    response = client.post(
        "/api/products",
        json={
            "internal_sku": "DEFAULT-TRACKING-001",
            "name": "Default Tracking Product",
            "unit_code": "DEFAULT-TRACKING-EA",
            "unit_name": "Each",
        },
    )

    assert response.status_code == 201
    assert response.json["ok"] is True

    item = response.json["item"]

    assert item["track_batches"] is True
    assert item["track_expiry"] is True

    persisted = db.session.get(
        Product,
        item["id"],
    )

    assert persisted is not None
    assert persisted.track_batches is True
    assert persisted.track_expiry is True


def test_create_product_preserves_explicit_disabled_tracking(client):
    response = client.post(
        "/api/products",
        json={
            "internal_sku": "DISABLED-TRACKING-001",
            "name": "Explicit Disabled Tracking Product",
            "unit_code": "DISABLED-TRACKING-EA",
            "unit_name": "Each",
            "track_batches": False,
            "track_expiry": False,
        },
    )

    assert response.status_code == 201
    assert response.json["ok"] is True

    item = response.json["item"]

    assert item["track_batches"] is False
    assert item["track_expiry"] is False

    persisted = db.session.get(
        Product,
        item["id"],
    )

    assert persisted is not None
    assert persisted.track_batches is False
    assert persisted.track_expiry is False


def test_product_detail_exposes_master_item_lineage(client):
    master_item = MasterItem(
        master_code="HMI-PRODUCT-LINEAGE",
        canonical_name="Catalogue Linked Product",
        review_status="approved",
        is_active=True,
    )

    db.session.add(master_item)
    db.session.flush()

    product = add_product(
        tenant_id="tenant-1",
        sku="MASTER-LINK-001",
        name="Catalogue Linked Product",
    )

    product.master_item_id = master_item.id

    db.session.commit()

    response = client.get(
        f"/api/products/{product.id}"
    )

    assert response.status_code == 200
    assert (
        response.json["item"]["master_item_id"]
        == master_item.id
    )


# ============================================================================
# Product Unit write contract
# ============================================================================


def _add_unit(
    *,
    unit_id: str,
    tenant_id: str = "tenant-1",
    code: str,
    name: str,
) -> UnitOfMeasure:
    unit = UnitOfMeasure(
        id=unit_id,
        tenant_id=tenant_id,
        code=code,
        name=name,
        base_factor=Decimal("1"),
    )
    db.session.add(unit)
    db.session.flush()
    return unit


def _add_product_with_base_unit(
    *,
    product_id: str = "product-units-1",
    tenant_id: str = "tenant-1",
) -> tuple[Product, UnitOfMeasure, ProductUnit]:
    base_unit = _add_unit(
        unit_id=f"{product_id}-tablet",
        tenant_id=tenant_id,
        code=f"{product_id[:8].upper()}-TAB",
        name="Tablet",
    )

    product = Product(
        id=product_id,
        tenant_id=tenant_id,
        internal_sku=f"SKU-{product_id}",
        name="Product Unit Test Item",
        unit_id=base_unit.id,
        is_active=True,
    )

    db.session.add(product)
    db.session.flush()

    product_unit = ProductUnit(
        id=f"{product_id}-base-unit",
        tenant_id=tenant_id,
        product_id=product.id,
        unit_id=base_unit.id,
        conversion_factor_to_base=Decimal("1"),
        is_base=True,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    return product, base_unit, product_unit


def test_create_product_unit_adds_product_specific_pack_size(
    client,
):
    product, _, _ = _add_product_with_base_unit()

    strip = _add_unit(
        unit_id="unit-strip-write",
        code="STRIP-WRITE",
        name="Strip",
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{product.id}/units",
        json={
            "unit_id": strip.id,
            "conversion_factor_to_base": "10",
            "can_sell": True,
            "can_receive": True,
            "sale_price": "50.25",
            "minimum_sale_price": "45.10",
        },
    )

    assert response.status_code == 201

    item = response.json["item"]

    assert item["product_id"] == product.id
    assert item["unit"]["id"] == strip.id
    assert item["unit"]["name"] == "Strip"
    assert Decimal(
        item["conversion_factor_to_base"]
    ) == Decimal("10")
    assert item["is_base"] is False
    assert item["can_sell"] is True
    assert item["can_receive"] is True
    assert Decimal(item["sale_price"]) == Decimal("50.25")
    assert Decimal(
        item["minimum_sale_price"]
    ) == Decimal("45.10")
    assert item["is_active"] is True

    persisted = (
        ProductUnit.query.filter_by(
            tenant_id="tenant-1",
            product_id=product.id,
            unit_id=strip.id,
        ).one()
    )

    assert persisted.is_base is False
    assert (
        persisted.conversion_factor_to_base
        == Decimal("10")
    )


def test_create_product_unit_can_create_reference_unit_from_code_and_name(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-units-reference"
    )

    response = client.post(
        f"/api/products/{product.id}/units",
        json={
            "unit_code": "BOX-NEW",
            "unit_name": "Box",
            "conversion_factor_to_base": "100",
            "can_sell": True,
            "can_receive": True,
        },
    )

    assert response.status_code == 201

    item = response.json["item"]

    assert item["unit"]["code"] == "BOX-NEW"
    assert item["unit"]["name"] == "Box"
    assert Decimal(
        item["conversion_factor_to_base"]
    ) == Decimal("100")

    created_unit = UnitOfMeasure.query.filter_by(
        tenant_id="tenant-1",
        code="BOX-NEW",
    ).one()

    assert created_unit.name == "Box"


def test_create_product_unit_rejects_duplicate_product_unit(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-units-duplicate"
    )

    strip = _add_unit(
        unit_id="unit-strip-duplicate",
        code="STRIP-DUP",
        name="Strip",
    )

    db.session.add(
        ProductUnit(
            id="existing-product-unit",
            tenant_id="tenant-1",
            product_id=product.id,
            unit_id=strip.id,
            conversion_factor_to_base=Decimal("10"),
            is_base=False,
            can_sell=True,
            can_receive=True,
            is_active=True,
        )
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{product.id}/units",
        json={
            "unit_id": strip.id,
            "conversion_factor_to_base": "10",
        },
    )

    assert response.status_code == 409
    assert "already configured" in response.json["error"]


@pytest.mark.parametrize(
    "factor",
    [
        "0",
        "-1",
        "-0.01",
    ],
)
def test_create_product_unit_requires_positive_conversion_factor(
    client,
    factor,
):
    product, _, _ = _add_product_with_base_unit(
        product_id=f"product-factor-{factor.replace('.', '-')}"
    )

    box = _add_unit(
        unit_id=f"unit-factor-{factor.replace('.', '-')}",
        code=f"BOX-{factor.replace('.', '-')}",
        name="Box",
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{product.id}/units",
        json={
            "unit_id": box.id,
            "conversion_factor_to_base": factor,
        },
    )

    assert response.status_code == 400
    assert "greater than zero" in response.json["error"]


def test_create_product_unit_cannot_use_other_tenant_unit(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-other-tenant-unit"
    )

    other_unit = _add_unit(
        unit_id="tenant-2-box",
        tenant_id="tenant-2",
        code="BOX-T2",
        name="Box",
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{product.id}/units",
        json={
            "unit_id": other_unit.id,
            "conversion_factor_to_base": "100",
        },
    )

    assert response.status_code == 404


def test_update_product_unit_changes_operational_configuration(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-update"
    )

    box = _add_unit(
        unit_id="update-box",
        code="UPDATE-BOX",
        name="Box",
    )

    product_unit = ProductUnit(
        id="product-unit-update-box",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=box.id,
        conversion_factor_to_base=Decimal("100"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("500"),
        minimum_sale_price=Decimal("450"),
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "conversion_factor_to_base": "120",
            "can_sell": False,
            "can_receive": True,
            "sale_price": "625.75",
            "minimum_sale_price": "600.25",
        },
    )

    assert response.status_code == 200

    item = response.json["item"]

    assert Decimal(
        item["conversion_factor_to_base"]
    ) == Decimal("120")
    assert item["can_sell"] is False
    assert item["can_receive"] is True
    assert Decimal(item["sale_price"]) == Decimal("625.75")
    assert Decimal(
        item["minimum_sale_price"]
    ) == Decimal("600.25")


def test_update_product_unit_rejects_factor_change_after_goods_receipt_use(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-used-grn"
    )

    box = _add_unit(
        unit_id="used-grn-box",
        code="USED-GRN-BOX",
        name="Box",
    )

    product_unit = ProductUnit(
        id="product-unit-used-grn-box",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=box.id,
        conversion_factor_to_base=Decimal("100"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.flush()

    db.session.add(
        GoodsReceiptItem(
            goods_receipt_id="receipt-product-unit-history",
            product_id=product.id,
            product_unit_id=product_unit.id,
            line_number=1,
            quantity=Decimal("1"),
            base_quantity=Decimal("100"),
            conversion_factor_to_base=Decimal("100"),
            unit_cost=Decimal("500"),
            base_unit_cost=Decimal("5"),
        )
    )
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "conversion_factor_to_base": "120",
        },
    )

    assert response.status_code == 400
    assert (
        "cannot be changed after"
        in response.json["error"]
    )

    db.session.refresh(product_unit)
    assert (
        product_unit.conversion_factor_to_base
        == Decimal("100")
    )


def test_update_product_unit_rejects_factor_change_after_sale_use(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-used-sale"
    )

    strip = _add_unit(
        unit_id="used-sale-strip",
        code="USED-SALE-STRIP",
        name="Strip",
    )

    product_unit = ProductUnit(
        id="product-unit-used-sale-strip",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=strip.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.flush()

    db.session.add(
        SaleItem(
            sale_id="sale-product-unit-history",
            product_id=product.id,
            product_unit_id=product_unit.id,
            quantity=Decimal("2"),
            base_quantity=Decimal("20"),
            unit_price=Decimal("50"),
            conversion_factor_to_base=Decimal("10"),
            line_total=Decimal("100"),
        )
    )
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "conversion_factor_to_base": "12",
        },
    )

    assert response.status_code == 400
    assert (
        "cannot be changed after"
        in response.json["error"]
    )

    db.session.refresh(product_unit)
    assert (
        product_unit.conversion_factor_to_base
        == Decimal("10")
    )


def test_used_product_unit_allows_non_structural_commercial_updates(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-used-commercial"
    )

    box = _add_unit(
        unit_id="used-commercial-box",
        code="USED-COMMERCIAL-BOX",
        name="Box",
    )

    product_unit = ProductUnit(
        id="product-unit-used-commercial-box",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=box.id,
        conversion_factor_to_base=Decimal("100"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("500"),
        minimum_sale_price=Decimal("450"),
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.flush()

    db.session.add(
        SaleItem(
            sale_id="sale-product-unit-commercial",
            product_id=product.id,
            product_unit_id=product_unit.id,
            quantity=Decimal("1"),
            base_quantity=Decimal("100"),
            unit_price=Decimal("500"),
            conversion_factor_to_base=Decimal("100"),
            line_total=Decimal("500"),
        )
    )
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "can_sell": False,
            "can_receive": True,
            "sale_price": "550",
            "minimum_sale_price": "500",
        },
    )

    assert response.status_code == 200

    item = response.json["item"]

    assert item["can_sell"] is False
    assert item["can_receive"] is True
    assert Decimal(item["sale_price"]) == Decimal("550")
    assert (
        Decimal(item["minimum_sale_price"])
        == Decimal("500")
    )
    assert (
        Decimal(item["conversion_factor_to_base"])
        == Decimal("100")
    )


@pytest.mark.parametrize(
    "protected_change",
    [
        {"unit_id": "some-other-unit"},
        {"is_base": True},
        {"is_active": False},
        {"product_id": "another-product"},
    ],
)
def test_update_product_unit_rejects_structural_fields(
    client,
    protected_change,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-protected"
    )

    strip = _add_unit(
        unit_id="protected-strip",
        code="PROTECTED-STRIP",
        name="Strip",
    )

    product_unit = ProductUnit(
        id="protected-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=strip.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json=protected_change,
    )

    assert response.status_code == 400
    assert "cannot be changed" in response.json["error"]


def test_update_base_product_unit_cannot_change_factor_from_one(
    client,
):
    product, _, base_product_unit = (
        _add_product_with_base_unit(
            product_id="product-base-factor"
        )
    )

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{base_product_unit.id}"
        ),
        json={
            "conversion_factor_to_base": "2",
        },
    )

    assert response.status_code == 400
    assert "must remain 1" in response.json["error"]


def test_update_product_unit_rejects_minimum_price_above_sale_price(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-price-floor"
    )

    box = _add_unit(
        unit_id="price-floor-box",
        code="PRICE-FLOOR-BOX",
        name="Box",
    )

    product_unit = ProductUnit(
        id="price-floor-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=box.id,
        conversion_factor_to_base=Decimal("100"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("500"),
        minimum_sale_price=Decimal("450"),
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "sale_price": "400",
            "minimum_sale_price": "450",
        },
    )

    assert response.status_code == 400
    assert (
        "minimum_sale_price cannot exceed sale_price"
        in response.json["error"]
    )


def test_archive_product_unit_deactivates_non_base_unit(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-archive"
    )

    strip = _add_unit(
        unit_id="archive-strip",
        code="ARCHIVE-STRIP",
        name="Strip",
    )

    product_unit = ProductUnit(
        id="archive-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=strip.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.post(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}/archive"
        )
    )

    assert response.status_code == 200
    assert response.json["item"]["is_active"] is False

    db.session.refresh(product_unit)
    assert product_unit.is_active is False


def test_archive_base_product_unit_is_rejected(
    client,
):
    product, _, base_product_unit = (
        _add_product_with_base_unit(
            product_id="product-base-archive"
        )
    )

    response = client.post(
        (
            f"/api/products/{product.id}/units/"
            f"{base_product_unit.id}/archive"
        )
    )

    assert response.status_code == 400
    assert (
        "base product unit cannot be archived"
        in response.json["error"]
    )


def test_restore_product_unit_reactivates_archived_unit(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-restore"
    )

    box = _add_unit(
        unit_id="restore-box",
        code="RESTORE-BOX",
        name="Box",
    )

    product_unit = ProductUnit(
        id="restore-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=box.id,
        conversion_factor_to_base=Decimal("100"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=False,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.post(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}/restore"
        )
    )

    assert response.status_code == 200
    assert response.json["item"]["is_active"] is True

    db.session.refresh(product_unit)
    assert product_unit.is_active is True


def test_product_unit_mutation_cannot_cross_tenant_boundary(
    client,
):
    product, _, _ = _add_product_with_base_unit(
        product_id="tenant-1-unit-boundary"
    )

    other_product, _, other_base_unit = (
        _add_product_with_base_unit(
            product_id="tenant-2-unit-boundary",
            tenant_id="tenant-2",
        )
    )

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{other_base_unit.id}"
        ),
        json={
            "can_sell": False,
        },
    )

    assert response.status_code == 404

    db.session.refresh(other_product)
    db.session.refresh(other_base_unit)

    assert other_base_unit.can_sell is True


def test_archive_product_unit_is_idempotent(client):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-archive-idempotent"
    )

    pack = _add_unit(
        unit_id="archive-idempotent-pack",
        code="ARCH-IDEMP-PACK",
        name="Pack",
    )

    product_unit = ProductUnit(
        id="archive-idempotent-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=pack.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=False,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.post(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}/archive"
        )
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["is_active"] is False
    assert (
        response.json["message"]
        == "Product unit was already archived."
    )

    db.session.refresh(product_unit)
    assert product_unit.is_active is False


def test_restore_product_unit_is_idempotent(client):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-restore-idempotent"
    )

    pack = _add_unit(
        unit_id="restore-idempotent-pack",
        code="REST-IDEMP-PACK",
        name="Pack",
    )

    product_unit = ProductUnit(
        id="restore-idempotent-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=pack.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.commit()

    response = client.post(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}/restore"
        )
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["item"]["is_active"] is True
    assert (
        response.json["message"]
        == "Product unit was already active."
    )

    db.session.refresh(product_unit)
    assert product_unit.is_active is True


def test_used_product_unit_allows_same_conversion_factor(client):
    product, _, _ = _add_product_with_base_unit(
        product_id="product-unit-used-same-factor"
    )

    strip = _add_unit(
        unit_id="used-same-factor-strip",
        code="USED-SAME-STRIP",
        name="Strip",
    )

    product_unit = ProductUnit(
        id="product-unit-used-same-factor-strip",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=strip.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )

    db.session.add(product_unit)
    db.session.flush()

    db.session.add(
        SaleItem(
            sale_id="sale-product-unit-same-factor",
            product_id=product.id,
            product_unit_id=product_unit.id,
            quantity=Decimal("2"),
            base_quantity=Decimal("20"),
            unit_price=Decimal("50"),
            conversion_factor_to_base=Decimal("10"),
            line_total=Decimal("100"),
        )
    )

    db.session.commit()

    response = client.patch(
        (
            f"/api/products/{product.id}/units/"
            f"{product_unit.id}"
        ),
        json={
            "conversion_factor_to_base": "10",
            "can_sell": False,
        },
    )

    assert response.status_code == 200
    assert response.json["ok"] is True
    assert (
        Decimal(
            response.json["item"][
                "conversion_factor_to_base"
            ]
        )
        == Decimal("10")
    )
    assert response.json["item"]["can_sell"] is False

    db.session.refresh(product_unit)

    assert (
        product_unit.conversion_factor_to_base
        == Decimal("10")
    )
    assert product_unit.can_sell is False


def test_product_units_list_cannot_cross_tenant_boundary(
    client,
):
    other_product, _, _ = _add_product_with_base_unit(
        product_id="tenant-2-product-unit-list",
        tenant_id="tenant-2",
    )

    response = client.get(
        f"/api/products/{other_product.id}/units"
    )

    assert response.status_code == 404
    assert response.json["ok"] is False


@pytest.mark.parametrize(
    "action",
    [
        "archive",
        "restore",
    ],
)
def test_product_unit_lifecycle_cannot_cross_tenant_boundary(
    client,
    action,
):
    _, _, other_product_unit = (
        _add_product_with_base_unit(
            product_id="tenant-2-product-unit-lifecycle",
            tenant_id="tenant-2",
        )
    )

    tenant_one_product, _, _ = (
        _add_product_with_base_unit(
            product_id="tenant-1-product-unit-lifecycle"
        )
    )

    original_active = other_product_unit.is_active

    response = client.post(
        (
            f"/api/products/{tenant_one_product.id}/units/"
            f"{other_product_unit.id}/{action}"
        )
    )

    assert response.status_code == 404
    assert response.json["ok"] is False

    db.session.refresh(other_product_unit)

    assert (
        other_product_unit.is_active
        is original_active
    )


def test_product_history_returns_branch_scoped_summary(client):
    product = add_product(
        "tenant-1",
        "SKU-HISTORY-001",
        "History Product",
    )

    db.session.add_all(
        [
            StockBalance(
                id="history-stock-branch-1",
                tenant_id="tenant-1",
                branch_id="branch-1",
                warehouse_id="warehouse-1",
                product_id=product.id,
                quantity_on_hand=Decimal("12.0000"),
                quantity_reserved=Decimal("2.0000"),
                quantity_available=Decimal("10.0000"),
                avg_unit_cost=Decimal("5.00"),
            ),
            StockBalance(
                id="history-stock-other-branch",
                tenant_id="tenant-1",
                branch_id="branch-2",
                warehouse_id="warehouse-2",
                product_id=product.id,
                quantity_on_hand=Decimal("99.0000"),
                quantity_reserved=Decimal("0.0000"),
                quantity_available=Decimal("99.0000"),
                avg_unit_cost=Decimal("5.00"),
            ),
            InventoryMovement(
                id="history-movement-branch-1",
                tenant_id="tenant-1",
                branch_id="branch-1",
                warehouse_id="warehouse-1",
                product_id=product.id,
                movement_type="goods_receipt",
                quantity=Decimal("12.0000"),
                unit_cost=Decimal("5.00"),
                reference_type="goods_receipt",
                reference_id="receipt-history-1",
                created_by="user-1",
            ),
            InventoryMovement(
                id="history-movement-other-branch",
                tenant_id="tenant-1",
                branch_id="branch-2",
                warehouse_id="warehouse-2",
                product_id=product.id,
                movement_type="goods_receipt",
                quantity=Decimal("99.0000"),
                unit_cost=Decimal("5.00"),
                reference_type="goods_receipt",
                reference_id="receipt-history-2",
                created_by="user-1",
            ),
        ]
    )
    db.session.commit()

    response = client.get(
        f"/api/products/{product.id}/history"
    )

    assert response.status_code == 200
    assert response.json["ok"] is True

    item = response.json["item"]

    assert item["product"]["id"] == product.id
    assert item["current_stock"] == {
        "quantity_on_hand": "12.0000",
        "quantity_reserved": "2.0000",
        "quantity_available": "10.0000",
        "warehouse_count": 1,
    }

    assert item["activity"]["movement_count"] == 1
    assert item["activity"]["last_movement_at"] is not None

    assert item["capabilities"] == {
        "sales_history": True,
        "purchase_history": True,
        "movement_history": True,
        "stock_history": True,
        "profitability": False,
    }


def test_product_history_does_not_expose_another_tenants_product(
    client,
):
    product = add_product(
        "tenant-2",
        "SKU-HISTORY-CROSS-TENANT",
        "Other Tenant Product",
    )
    db.session.commit()

    response = client.get(
        f"/api/products/{product.id}/history"
    )

    assert response.status_code == 404
    assert response.json == {
        "ok": False,
        "error": "Product not found.",
    }


def test_product_history_returns_zero_stock_and_activity_when_empty(
    client,
):
    product = add_product(
        "tenant-1",
        "SKU-HISTORY-EMPTY",
        "History Product Without Activity",
    )
    db.session.commit()

    response = client.get(
        f"/api/products/{product.id}/history"
    )

    assert response.status_code == 200

    item = response.json["item"]

    assert item["current_stock"] == {
        "quantity_on_hand": "0.0000",
        "quantity_reserved": "0.0000",
        "quantity_available": "0.0000",
        "warehouse_count": 0,
    }

    assert item["activity"] == {
        "movement_count": 0,
        "last_movement_at": None,
    }


def test_product_history_returns_current_product_units(client):
    unit = UnitOfMeasure(
        id="history-unit-box",
        tenant_id="tenant-1",
        code="BOX",
        name="Box",
    )
    product = Product(
        id="history-product-unit-product",
        tenant_id="tenant-1",
        internal_sku="SKU-HISTORY-UOM",
        name="History UOM Product",
        unit_id="history-unit-box",
    )
    product_unit = ProductUnit(
        id="history-product-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=unit.id,
        conversion_factor_to_base=Decimal("10.000000"),
        is_base=True,
        can_sell=True,
        can_receive=True,
        sale_price=Decimal("120.00"),
        minimum_sale_price=Decimal("100.00"),
        is_active=True,
    )

    db.session.add_all(
        [
            unit,
            product,
            product_unit,
        ]
    )
    db.session.commit()

    response = client.get(
        f"/api/products/{product.id}/history"
    )

    assert response.status_code == 200

    units = response.json["item"]["units"]

    assert len(units) == 1
    assert units[0]["id"] == "history-product-unit"
    assert units[0]["conversion_factor_to_base"] == (
        "10.000000"
    )
    assert units[0]["sale_price"] == "120.00"

def test_create_product_code_adds_primary_code_to_existing_product(client):
    product = add_product(
        "tenant-1",
        "CODE-CREATE-001",
        "Barcode Product",
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{product.id}/codes",
        json={
            "code_type": "barcode",
            "code_value": "0123456789012",
        },
    )

    assert response.status_code == 201
    assert response.json["ok"] is True
    codes = response.json["item"]["codes"]
    assert len(codes) == 1
    assert codes[0]["code_type"] == "barcode"
    assert codes[0]["code_value"] == "0123456789012"
    assert codes[0]["is_primary"] is True

    db.session.expire_all()
    persisted = db.session.get(Product, product.id)
    assert persisted is not None
    assert persisted.name == "Barcode Product"


def test_create_product_code_rejects_duplicate_in_same_tenant(client):
    first = add_product("tenant-1", "CODE-DUP-001", "First Product")
    second = add_product("tenant-1", "CODE-DUP-002", "Second Product")
    db.session.add(
        ProductCode(
            tenant_id="tenant-1",
            product_id=first.id,
            code_type="barcode",
            code_value="DUPLICATE-BC",
            is_primary=True,
            generated_by_system=False,
        )
    )
    db.session.commit()

    response = client.post(
        f"/api/products/{second.id}/codes",
        json={"code_type": "barcode", "code_value": "DUPLICATE-BC"},
    )

    assert response.status_code == 409
    assert response.json["ok"] is False


def test_create_product_code_rejects_product_unit_from_another_product(client):
    unit = UnitOfMeasure(
        id="code-unit-box",
        tenant_id="tenant-1",
        code="BOX",
        name="Box",
    )
    first = add_product("tenant-1", "CODE-UNIT-001", "First Product")
    second = add_product("tenant-1", "CODE-UNIT-002", "Second Product")
    product_unit = ProductUnit(
        id="code-product-unit-box",
        tenant_id="tenant-1",
        product_id=first.id,
        unit_id=unit.id,
        conversion_factor_to_base=Decimal("1.000000"),
        is_base=True,
        can_sell=True,
        can_receive=True,
        is_active=True,
    )
    db.session.add_all([unit, product_unit])
    db.session.commit()

    response = client.post(
        f"/api/products/{second.id}/codes",
        json={
            "code_type": "barcode",
            "code_value": "UNIT-BOUNDARY-001",
            "product_unit_id": product_unit.id,
        },
    )

    assert response.status_code == 400
    assert response.json["ok"] is False


def test_product_code_update_changes_value_and_primary_code(client):
    product = add_product("tenant-1", "CODE-UPDATE-001", "Update Product")
    first = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value="OLD-BC-001",
        is_primary=True,
        generated_by_system=False,
    )
    second = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value="OLD-BC-002",
        is_primary=False,
        generated_by_system=False,
    )
    db.session.add_all([first, second])
    db.session.commit()

    response = client.patch(
        f"/api/products/{product.id}/codes/{second.id}",
        json={
            "code_value": "NEW-BC-002",
            "is_primary": True,
        },
    )

    assert response.status_code == 200
    codes = response.json["item"]["codes"]
    by_id = {item["id"]: item for item in codes}
    assert by_id[second.id]["code_value"] == "NEW-BC-002"
    assert by_id[second.id]["is_primary"] is True
    assert by_id[first.id]["is_primary"] is False



def test_product_code_update_preserves_existing_inactive_unit_assignment(
    client,
):
    product, _, assigned_unit = _add_product_with_base_unit(
        product_id="barcode-inactive-unit-product",
    )

    other_uom = _add_unit(
        unit_id="barcode-inactive-other-uom",
        code="BARCODE-INACTIVE-OTHER",
        name="Other Pack",
    )
    other_inactive_unit = ProductUnit(
        id="barcode-inactive-other-unit",
        tenant_id="tenant-1",
        product_id=product.id,
        unit_id=other_uom.id,
        conversion_factor_to_base=Decimal("10"),
        is_base=False,
        can_sell=True,
        can_receive=True,
        is_active=False,
    )

    assigned_unit.is_active = False

    code = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        product_unit_id=assigned_unit.id,
        code_type="barcode",
        code_value="INACTIVE-UNIT-OLD-BC",
        is_primary=True,
        generated_by_system=False,
    )

    db.session.add_all([other_inactive_unit, code])
    db.session.commit()

    update_existing_response = client.patch(
        f"/api/products/{product.id}/codes/{code.id}",
        json={
            "code_value": "INACTIVE-UNIT-NEW-BC",
            "product_unit_id": assigned_unit.id,
        },
    )

    assert update_existing_response.status_code == 200
    updated_code = update_existing_response.json["item"]["codes"][0]
    assert updated_code["code_value"] == "INACTIVE-UNIT-NEW-BC"
    assert updated_code["product_unit_id"] == assigned_unit.id

    change_assignment_response = client.patch(
        f"/api/products/{product.id}/codes/{code.id}",
        json={
            "product_unit_id": other_inactive_unit.id,
        },
    )

    assert change_assignment_response.status_code == 400

    db.session.expire_all()
    persisted_code = db.session.get(ProductCode, code.id)
    assert persisted_code.product_unit_id == assigned_unit.id
    assert persisted_code.code_value == "INACTIVE-UNIT-NEW-BC"

def test_product_code_delete_promotes_remaining_code(client):
    product = add_product("tenant-1", "CODE-DELETE-001", "Delete Product")
    primary = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value="PRIMARY-BC",
        is_primary=True,
        generated_by_system=False,
    )
    secondary = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value="SECONDARY-BC",
        is_primary=False,
        generated_by_system=False,
    )
    db.session.add_all([primary, secondary])
    db.session.commit()

    response = client.delete(
        f"/api/products/{product.id}/codes/{primary.id}"
    )

    assert response.status_code == 200
    codes = response.json["item"]["codes"]
    assert len(codes) == 1
    assert codes[0]["id"] == secondary.id
    assert codes[0]["is_primary"] is True


def test_product_code_routes_are_tenant_and_product_scoped(client):
    product = add_product("tenant-2", "CODE-OTHER-001", "Other Tenant Product")
    code = ProductCode(
        tenant_id="tenant-2",
        product_id=product.id,
        code_type="barcode",
        code_value="OTHER-TENANT-BC",
        is_primary=True,
        generated_by_system=False,
    )
    db.session.add(code)
    db.session.commit()

    create_response = client.post(
        f"/api/products/{product.id}/codes",
        json={"code_type": "barcode", "code_value": "SHOULD-NOT-CREATE"},
    )
    update_response = client.patch(
        f"/api/products/{product.id}/codes/{code.id}",
        json={"code_value": "SHOULD-NOT-UPDATE"},
    )
    delete_response = client.delete(
        f"/api/products/{product.id}/codes/{code.id}"
    )

    assert create_response.status_code == 404
    assert update_response.status_code == 404
    assert delete_response.status_code == 404

    db.session.expire_all()
    persisted_code = db.session.get(ProductCode, code.id)
    assert persisted_code is not None
    assert persisted_code.code_value == "OTHER-TENANT-BC"


def test_product_code_update_rejects_duplicate_value(client):
    first = add_product("tenant-1", "CODE-DUP-UPD-001", "First")
    second = add_product("tenant-1", "CODE-DUP-UPD-002", "Second")
    first_code = ProductCode(
        tenant_id="tenant-1",
        product_id=first.id,
        code_type="barcode",
        code_value="EXISTING-BC",
        is_primary=True,
        generated_by_system=False,
    )
    second_code = ProductCode(
        tenant_id="tenant-1",
        product_id=second.id,
        code_type="barcode",
        code_value="SECOND-BC",
        is_primary=True,
        generated_by_system=False,
    )
    db.session.add_all([first_code, second_code])
    db.session.commit()

    response = client.patch(
        f"/api/products/{second.id}/codes/{second_code.id}",
        json={"code_value": "EXISTING-BC"},
    )

    assert response.status_code == 409
    db.session.expire_all()
    persisted = db.session.get(ProductCode, second_code.id)
    assert persisted is not None
    assert persisted.code_value == "SECOND-BC"

def test_product_code_cannot_be_demoted_when_it_is_the_only_code(client):
    product = add_product(
        "tenant-1",
        "CODE-SOLE-PRIMARY-001",
        "Sole Primary Product",
    )
    code = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value="SOLE-PRIMARY-BC",
        is_primary=True,
        generated_by_system=False,
    )
    db.session.add(code)
    db.session.commit()

    response = client.patch(
        f"/api/products/{product.id}/codes/{code.id}",
        json={"is_primary": False},
    )

    assert response.status_code == 200
    codes = response.json["item"]["codes"]
    assert len(codes) == 1
    assert codes[0]["id"] == code.id
    assert codes[0]["is_primary"] is True

@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("code_type", 123),
        ("code_value", 123),
    ],
)
def test_create_product_code_rejects_non_string_fields(
    client, field, invalid_value
):
    product = add_product(
        "tenant-1",
        f"CODE-NONSTRING-CREATE-{field}",
        "Non-string Create Product",
    )
    db.session.commit()

    payload = {
        "code_type": "barcode",
        "code_value": "NONSTRING-CREATE-BC",
    }
    payload[field] = invalid_value

    response = client.post(
        f"/api/products/{product.id}/codes",
        json=payload,
    )

    assert response.status_code == 400
    assert response.json["ok"] is False


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("code_type", 123),
        ("code_value", 123),
    ],
)
def test_update_product_code_rejects_non_string_fields(
    client, field, invalid_value
):
    product = add_product(
        "tenant-1",
        f"CODE-NONSTRING-UPDATE-{field}",
        "Non-string Update Product",
    )
    code = ProductCode(
        tenant_id="tenant-1",
        product_id=product.id,
        code_type="barcode",
        code_value=f"NONSTRING-UPDATE-{field}",
        is_primary=True,
        generated_by_system=False,
    )
    db.session.add(code)
    db.session.commit()

    response = client.patch(
        f"/api/products/{product.id}/codes/{code.id}",
        json={field: invalid_value},
    )

    assert response.status_code == 400
    assert response.json["ok"] is False

    db.session.expire_all()
    persisted = db.session.get(ProductCode, code.id)
    assert persisted is not None
    assert persisted.code_type == "barcode"
    assert persisted.code_value == f"NONSTRING-UPDATE-{field}"
