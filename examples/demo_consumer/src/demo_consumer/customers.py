import httpx


def greeting(client: httpx.Client, customer_id: str) -> str:
    response = client.get(f"/customers/{customer_id}")
    response.raise_for_status()
    return f"Hello, {response.json()['full_name']}!"
