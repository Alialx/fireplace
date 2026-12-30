const axios = require("axios");
const api = axios.create({ baseURL: process.env.COURIER_URL });
const SHIPMENTS = "/shipments";

// Same data as GET /rates/{zone}
async function fetchShipment(id) {
  const { data } = await api.get(`${SHIPMENTS}/${id}`);
  return data;
}

async function recipientName(id) {
  const response = await axios({ method: "get", url: "/shipments/" + id });
  return response.data.recipient.full_name;
}

const shippingQuote = async function (zone) {
  const rate = (await api.get(["/rates", zone].join("/"))).data;
  return rate.amount + " " + rate["currency"];
};

async function createShipment(body) {
  return (await api.post(SHIPMENTS, body)).data.id;
}

async function cancelShipment(id) {
  await api.delete(SHIPMENTS.concat("/", id));
}

module.exports = { fetchShipment, recipientName, shippingQuote, createShipment, cancelShipment };
