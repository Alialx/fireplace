import httpx
from orders_consumer.billing import next_order_id, order_total, total_with_tax
from orders_consumer.receipts import receipt_recipient, receipt_subject

ORDER = {"id": 7, "total": 20.0, "customer": {"email": "Sam@Example.com"}}


def client() -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/orders/7"
        return httpx.Response(200, json=ORDER)

    transport = httpx.MockTransport(respond)
    return httpx.Client(transport=transport, base_url="https://api.example.com")


def test_order_total() -> None:
    assert order_total(client(), 7) == 20.0


def test_total_with_tax() -> None:
    assert total_with_tax(client(), 7, 0.1) == 22.0


def test_next_order_id() -> None:
    assert next_order_id(client(), 7) == 8


def test_receipt_recipient() -> None:
    assert receipt_recipient(client(), 7) == "sam@example.com"


def test_receipt_subject() -> None:
    assert receipt_subject(7) == "Receipt for order 7"
