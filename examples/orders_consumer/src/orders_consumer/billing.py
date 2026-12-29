import httpx


def order_total(client: httpx.Client, order_id: int) -> float:
    response = client.get(f"/orders/{order_id}")
    response.raise_for_status()
    return float(response.json()["total"])


def total_with_tax(client: httpx.Client, order_id: int, rate: float) -> float:
    return round(order_total(client, order_id) * (1 + rate), 2)


def next_order_id(client: httpx.Client, order_id: int) -> int:
    response = client.get(f"/orders/{order_id}")
    response.raise_for_status()
    following: int = response.json()["id"] + 1
    return following
