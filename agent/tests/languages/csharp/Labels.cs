namespace Courier;

public class Labels(CourierClient courier, HttpClient billing)
{
    public async Task<string> TrackingLabel(string id)
    {
        var shipment = await courier.FetchShipment(id);
        return "Tracking: " + shipment!.Tracking;
    }

    public async Task<string> LabelText(string id) => (await TrackingLabel(id)).ToUpper();

    public async Task<bool> IsDelivered(string id) => (await courier.FetchShipment(id))?.Status == "delivered";

    public async Task<decimal> InvoiceTotal(string id)
    {
        var invoice = await billing.GetFromJsonAsync<Invoice>($"/invoices/{id}");
        return invoice!.TotalCost;
    }

    public string PickupNote(Parcel parcel) => "Pick up " + parcel.TrackingNumber;

    public Task<string> SendGift() => courier.CreateShipment(new { tracking_number = "" });
}
