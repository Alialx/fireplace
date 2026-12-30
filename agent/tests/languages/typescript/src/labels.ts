import { createShipment, fetchShipment } from "./courier";

export async function trackingLabel(id: string) {
  const shipment = await fetchShipment(id);
  return `Tracking: ${shipment.tracking_number}`;
}

export const labelText = async (id: string) => (await trackingLabel(id)).toUpperCase();

export const isDelivered = (id: string) => fetchShipment(id).then((s) => s.status === "delivered");

export async function invoiceTotal(id: string) {
  const response = await fetch(`https://billing.test/invoices/${id}`);
  return (await response.json()).total_cost;
}

export function pickupNote(parcel: { tracking_number: string }) {
  return "Pick up " + parcel.tracking_number;
}

export const sendGift = () => createShipment({ tracking_number: null });
