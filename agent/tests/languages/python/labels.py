from courier import create_shipment, fetch_shipment


def tracking_label(client, number):
    shipment = fetch_shipment(client, number)
    return "Tracking: " + shipment.tracking


def label_text(client, number):
    return tracking_label(client, number).upper()


def is_delivered(client, number):
    return fetch_shipment(client, number).status == "delivered"


def invoice_total(client, number):
    return client.get(f"/invoices/{number}").json()["total_cost"]


def pickup_note(parcel):
    return "Pick up " + parcel.tracking_number


def send_gift(client):
    return create_shipment(client, {"tracking_number": None})
