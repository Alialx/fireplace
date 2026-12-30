const BASE = "https://api.courier.test/v1";

export interface Shipment { id: string; tracking_number: string; status: string; recipient: { full_name: string } }

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${BASE}${path}`, { method, body: JSON.stringify(body) });
  if (response.status >= 400) throw new Error("failed");
  return response.json() as Promise<T>;
}

export const fetchShipment = (id: string) => request<Shipment>("GET", `/shipments/${id}`);

export async function recipientName(id: string): Promise<string> {
  const response = await fetch(`${BASE}/shipments/${encodeURIComponent(id)}`);
  const { recipient: { full_name: name } } = (await response.json()) as Shipment;
  return name;
}

export async function shippingQuote(zone: string) {
  const { amount, currency } = await request<{ amount: number; currency: string }>("GET", "/rates/" + zone);
  return `${amount} ${currency}`;
}

export async function createShipment(body: object) {
  const response = await fetch(`${BASE}/shipments`, { method: "POST", body: JSON.stringify(body) });
  return ((await response.json()) as Shipment).id;
}

export class Courier {
  async cancelShipment(id: string) {
    await fetch(`${BASE}/shipments/${id}`, { method: "DELETE" });
  }
}
