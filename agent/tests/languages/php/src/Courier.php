<?php

namespace App;

use GuzzleHttp\Client;

class Courier
{
    private const BASE = 'https://api.courier.test/v1';
    private const SHIPMENTS = '/shipments';

    public function __construct(private Client $client) {}

    public function fetchShipment(string $id): array
    {
        $response = $this->client->get(self::SHIPMENTS . '/' . $id);
        return json_decode((string) $response->getBody(), true);
    }

    public function recipientName(string $id): string
    {
        $curl = curl_init(self::BASE . "/shipments/{$id}");
        curl_setopt($curl, CURLOPT_RETURNTRANSFER, true);
        $data = json_decode(curl_exec($curl));
        return $data->recipient->full_name;
    }

    public function shippingQuote(string $zone): string
    {
        $rate = json_decode($this->client->request('GET', sprintf('/rates/%s', $zone))->getBody(), true);
        return $rate['amount'] . ' ' . $rate['currency'];
    }

    public function createShipment(array $body): string
    {
        $response = $this->client->post('/shipments', ['json' => $body]);
        return json_decode($response->getBody(), true)['id'];
    }

    public function cancelShipment(string $id): void
    {
        $this->client->request('DELETE', "/shipments/$id");
    }
}
