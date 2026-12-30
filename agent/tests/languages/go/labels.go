package courier

import "strings"

func TrackingLabel(id string) string {
	s, _ := FetchShipment(id)
	return "Tracking: " + s.Tracking
}

func LabelText(id string) string { return strings.ToUpper(TrackingLabel(id)) }

func IsDelivered(id string) bool {
	s, _ := FetchShipment(id)
	return s.Status == "delivered"
}

func InvoiceTotal(c *Client, id string) float64 {
	var out struct {
		TotalCost float64 `json:"total_cost"`
	}
	c.getJSON("/invoices/"+id, &out)
	return out.TotalCost
}

func PickupNote(p Parcel) string { return "Pick up " + p.TrackingNumber }

func SendGift() string { return CreateShipment([]byte("{}")) }
