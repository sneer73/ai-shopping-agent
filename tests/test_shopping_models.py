from decimal import Decimal
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from app.db.base import Base
from app.shopping.models import ShoppingOrder, ShoppingOrderCost, ShoppingOrderEvidence, ShoppingOrderItem, ShoppingSourceConnection


def test_purchase_history_schema_creates_all_tables():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {"shopping_source_connections", "shopping_orders", "shopping_order_items",
            "shopping_order_costs", "shopping_order_evidence", "shopping_import_runs"} <= names


def test_order_graph_persists_structured_data_and_secret_reference_only():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = ShoppingSourceConnection(provider="gmail", external_account_id="google-subject-123",
            account_label="buyer@example.test", status="connected",
            granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
            token_secret_ref="secret-manager://shopping/gmail/account-123")
        session.add(source)
        session.flush()
        order = ShoppingOrder(source=source, deduplication_key="sha256:example",
            seller_name="Example Store", currency="PLN", status="unknown", needs_review=True)
        order.items.append(ShoppingOrderItem(title="Coffee filter", quantity=1, condition="new"))
        order.costs.append(ShoppingOrderCost(cost_type="delivery", amount=9.99, currency="PLN"))
        order.evidence.append(ShoppingOrderEvidence(source_connection_id=source.id,
            evidence_type="gmail_message", external_reference="gmail-message-id-123",
            content_fingerprint="sha256:message"))
        session.add(order)
        session.commit()
        saved = session.query(ShoppingOrder).one()
        assert saved.items[0].title == "Coffee filter"
        assert saved.items[0].condition == "new"
        assert saved.costs[0].amount == Decimal("9.99")
        assert saved.evidence[0].external_reference == "gmail-message-id-123"
        assert saved.source.token_secret_ref.startswith("secret-manager://")



def test_order_item_condition_defaults_to_unknown():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = ShoppingSourceConnection(
            provider="manual",
            status="connected",
            granted_scopes=[],
        )
        session.add(source)
        session.flush()
        order = ShoppingOrder(source=source, deduplication_key="sha256:condition-default")
        order.items.append(ShoppingOrderItem(title="Unclassified item", quantity=1))
        session.add(order)
        session.commit()
        saved = session.query(ShoppingOrderItem).one()
        assert saved.condition == "unknown"


def test_order_item_persists_optional_product_identity_fields():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = ShoppingSourceConnection(provider="manual", status="connected", granted_scopes=[])
        session.add(source)
        session.flush()
        order = ShoppingOrder(source=source, deduplication_key="product-identity")
        order.items.append(ShoppingOrderItem(
            title="Melvit płatki jaglane błyskawiczne 400 g",
            ean_gtin="5906827014532",
            manufacturer="Melvit",
            brand="Melvit",
            variant="błyskawiczne",
            package_size="400 g",
            normalized_title="melvit platki jaglane blyskawiczne 400 g",
        ))
        session.add(order)
        session.commit()
        item = session.query(ShoppingOrderItem).one()
        assert item.ean_gtin == "5906827014532"
        assert item.brand == "Melvit"
        assert item.variant == "błyskawiczne"
        assert item.package_size == "400 g"
