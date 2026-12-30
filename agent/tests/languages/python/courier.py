import httpx
import requests
from pydantic import BaseModel, Field

BASE = "https://api.courier.test/v1"
SHIPMENTS = "/shipments"


class Shipment(BaseModel):
    id: str
    tracking: str = Field(alias="tracking_number")
    status: str


def fetch_shipment(client: httpx.Client, number: str) -> Shipment:
    return Shipment.model_validate(client.get(f"{SHIPMENTS}/{number}").json())


def recipient_name(number: str) -> str:
    data = requests.get(BASE + "/shipments/" + number, timeout=5).json()
    return data["recipient"]["full_name"]


def shipping_quote(client: httpx.Client, zone: str) -> str:
    rate = client.get("/rates/%s" % zone).json()
    return f"{rate['amount']} {rate['currency']}"


def create_shipment(client: httpx.Client, body: dict) -> str:
    return client.post(SHIPMENTS, json=body).json()["id"]


def cancel_shipment(client: httpx.Client, number: str) -> None:
    client.request("DELETE", "/shipments/{}".format(number))
