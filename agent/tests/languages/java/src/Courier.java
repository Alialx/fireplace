package test.courier;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.databind.*;
import java.net.URI;
import java.net.http.*;

public class Courier {
    private static final String BASE = "https://api.courier.test/v1";
    private static final String SHIPMENTS = "/shipments";
    private final HttpClient http = HttpClient.newHttpClient();
    private final ObjectMapper mapper = new ObjectMapper();

    public static class Shipment {
        public String id;
        @JsonProperty("tracking_number") private String tracking;
        public String status;
        public String getTracking() { return tracking; }
        public String getStatus() { return status; }
    }

    public Shipment fetchShipment(String id) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create(BASE + SHIPMENTS + "/" + id)).GET().build();
        return mapper.readValue(http.send(request, HttpResponse.BodyHandlers.ofString()).body(), Shipment.class);
    }

    public String recipientName(String id) throws Exception {
        String url = String.format("%s/shipments/%s", BASE, id);
        HttpResponse<String> response = http.send(HttpRequest.newBuilder().uri(URI.create(url)).build(), HttpResponse.BodyHandlers.ofString());
        return mapper.readTree(response.body()).get("recipient").get("full_name").asText();
    }

    public String shippingQuote(String zone) throws Exception {
        JsonNode rate = getJson("/rates/" + zone);
        return rate.path("amount").asDouble() + " " + rate.path("currency").asText();
    }

    public String createShipment(String body) throws Exception {
        HttpRequest request = HttpRequest.newBuilder().uri(URI.create(BASE + SHIPMENTS)).POST(HttpRequest.BodyPublishers.ofString(body)).build();
        return mapper.readTree(http.send(request, HttpResponse.BodyHandlers.ofString()).body()).get("id").asText();
    }

    public void cancelShipment(String id) throws Exception {
        http.send(HttpRequest.newBuilder(URI.create(BASE + "/shipments/" + id)).DELETE().build(), HttpResponse.BodyHandlers.discarding());
    }

    private JsonNode getJson(String path) throws Exception {
        return mapper.readTree(http.send(HttpRequest.newBuilder(URI.create(BASE + path)).build(), HttpResponse.BodyHandlers.ofString()).body());
    }
}
