import httpx

RESOURCES = {"order": "orders"}


def resource_url(kind: str, identifier: int) -> str:
    return "/".join(["", RESOURCES[kind], str(identifier)])


def receipt_recipient(client: httpx.Client, order_id: int) -> str:
    """Where to email the receipt. The address is built at run time, so it can't be mapped."""
    url = resource_url("order", order_id)
    response = client.get(url)
    response.raise_for_status()
    email: str = response.json()["customer"]["email"]
    return email.lower()


def receipt_subject(order_id: int) -> str:
    return f"Receipt for order {order_id}"
