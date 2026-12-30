require_relative "courier"

class Labels
  def tracking_label(id)
    shipment = Courier.fetch_shipment(id)
    "Tracking: #{shipment[:tracking_number]}"
  end

  def label_text(id)
    tracking_label(id).upcase
  end

  def delivered?(id)
    Courier.fetch_shipment(id)[:status] == "delivered"
  end

  def invoice_total(conn, id)
    JSON.parse(conn.get("/invoices/#{id}").body)["total_cost"]
  end

  def pickup_note(parcel)
    "Pick up " + parcel.tracking_number
  end

  def send_gift(conn)
    Courier.create_shipment(conn, { tracking_number: nil })
  end
end
