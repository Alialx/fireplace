require "net/http"
require "json"
require "faraday"

module Courier
  BASE = "https://api.courier.test/v1"
  SHIPMENTS = "/shipments"

  def self.fetch_shipment(id)
    JSON.parse(Net::HTTP.get(URI("#{BASE}#{SHIPMENTS}/#{id}")), symbolize_names: true)
  end

  def self.recipient_name(id)
    response = Faraday.get(BASE + "/shipments/" + id)
    JSON.parse(response.body).dig("recipient", "full_name")
  end

  def self.shipping_quote(conn, zone)
    rate = JSON.parse(conn.get(format("/rates/%s", zone)).body)
    "#{rate["amount"]} #{rate.fetch("currency")}"
  end

  def self.create_shipment(conn, body)
    JSON.parse(conn.post(SHIPMENTS, body.to_json).body)["id"]
  end

  def self.cancel_shipment(conn, id)
    conn.delete("/shipments/#{id}")
  end
end
