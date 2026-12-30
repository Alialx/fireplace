const courier = require("./courier");

const trackingLabel = async (id) => {
  const { tracking_number: number } = await courier.fetchShipment(id);
  return `Tracking: ${number}`;
};

async function labelText(id) {
  return (await trackingLabel(id)).toUpperCase();
}

async function isDelivered(id) {
  const shipment = await courier.fetchShipment(id);
  return shipment.status === "delivered";
}

async function invoiceTotal(api, id) {
  const { data } = await api.get(`/invoices/${id}`);
  return data.total_cost;
}

const pickupNote = (parcel) => "Pick up " + parcel.tracking_number;

const sendGift = () => courier.createShipment({ tracking_number: null });
