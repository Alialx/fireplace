package courier

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
)

const base = "https://api.courier.test/v1"
const shipmentsPath = "/shipments"

type Shipment struct {
	ID       string `json:"id"`
	Tracking string `json:"tracking_number"`
	Status   string `json:"status"`
	Recipient struct {
		Name string `json:"full_name"`
	} `json:"recipient"`
}

type Rate struct {
	Amount   float64 `json:"amount"`
	Currency string  `json:"currency"`
}

func FetchShipment(id string) (*Shipment, error) {
	resp, err := http.Get(fmt.Sprintf("%s/shipments/%s", base, id))
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var s Shipment
	return &s, json.NewDecoder(resp.Body).Decode(&s)
}

func RecipientName(id string) (string, error) {
	req, _ := http.NewRequest("GET", base+shipmentsPath+"/"+id, nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return "", err
	}
	var s Shipment
	err = json.NewDecoder(resp.Body).Decode(&s)
	return s.Recipient.Name, err
}

func ShippingQuote(zone string) string {
	resp, _ := http.Get(base + "/rates/" + zone)
	var r Rate
	_ = json.NewDecoder(resp.Body).Decode(&r)
	return fmt.Sprintf("%.2f %s", r.Amount, r.Currency)
}

func CreateShipment(body []byte) string {
	resp, _ := http.Post(base+shipmentsPath, "application/json", bytes.NewReader(body))
	var s Shipment
	_ = json.NewDecoder(resp.Body).Decode(&s)
	return s.ID
}

func (c *Client) CancelShipment(id string) error {
	req, err := http.NewRequest(http.MethodDelete, base+"/shipments/"+id, nil)
	if err != nil {
		return err
	}
	_, err = c.http.Do(req)
	return err
}
