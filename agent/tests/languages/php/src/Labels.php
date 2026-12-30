<?php

namespace App;

class Labels
{
    public function __construct(private Courier $courier, private $billing) {}

    public function trackingLabel(string $id): string
    {
        $shipment = $this->courier->fetchShipment($id);
        return 'Tracking: ' . $shipment['tracking_number'];
    }

    public function labelText(string $id): string
    {
        return strtoupper($this->trackingLabel($id));
    }

    public function isDelivered(string $id): bool
    {
        return $this->courier->fetchShipment($id)['status'] === 'delivered';
    }

    public function invoiceTotal(string $id): float
    {
        return json_decode($this->billing->get("/invoices/$id")->getBody(), true)['total_cost'];
    }

    public function pickupNote(Parcel $parcel): string
    {
        return 'Pick up ' . $parcel->tracking_number;
    }

    public function sendGift(): string
    {
        return $this->courier->createShipment(['tracking_number' => null]);
    }
}
