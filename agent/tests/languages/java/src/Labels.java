package test.courier;

public class Labels {
    private final Courier courier;
    private final Billing billing;

    public Labels(Courier courier, Billing billing) { this.courier = courier; this.billing = billing; }

    public String trackingLabel(String id) throws Exception {
        return "Tracking: " + courier.fetchShipment(id).getTracking();
    }

    public String labelText(String id) throws Exception { return trackingLabel(id).toUpperCase(); }

    public boolean isDelivered(String id) throws Exception {
        return courier.fetchShipment(id).getStatus().equals("delivered");
    }

    public double invoiceTotal(String id) throws Exception {
        return billing.load("/invoices/" + id).get("total_cost").asDouble();
    }

    public String pickupNote(Parcel parcel) { return "Pick up " + parcel.getTrackingNumber(); }

    public String sendGift() throws Exception { return courier.createShipment("{}"); }
}
