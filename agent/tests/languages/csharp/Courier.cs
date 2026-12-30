using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Courier;

public record Shipment(string Id, [property: JsonPropertyName("tracking_number")] string Tracking, string Status);
public class Rate { public decimal Amount { get; set; } public string Currency { get; set; } = ""; }

public class CourierClient(HttpClient http)
{
    private const string Shipments = "/shipments";

    public async Task<Shipment?> FetchShipment(string id) =>
        await http.GetFromJsonAsync<Shipment>($"{Shipments}/{id}");

    public async Task<string?> RecipientName(string id)
    {
        using var response = await http.GetAsync("/shipments/" + id);
        using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return document.RootElement.GetProperty("recipient").GetProperty("full_name").GetString();
    }

    public async Task<string> ShippingQuote(string zone)
    {
        var rate = await http.GetFromJsonAsync<Rate>(string.Format("/rates/{0}", zone));
        return $"{rate!.Amount} {rate.Currency}";
    }

    public async Task<string> CreateShipment(object body)
    {
        var response = await http.PostAsJsonAsync(Shipments, body);
        var created = await response.Content.ReadFromJsonAsync<Shipment>();
        return created!.Id;
    }

    public async Task CancelShipment(string id)
    {
        var request = new HttpRequestMessage(HttpMethod.Delete, $"/shipments/{id}");
        await http.SendAsync(request);
    }
}
