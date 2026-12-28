import httpx

from demo_consumer.customers import greeting


def test_greeting_uses_the_customer_name() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/customers/c1"
        return httpx.Response(200, json={"id": "c1", "full_name": "Sam Example"})

    transport = httpx.MockTransport(respond)
    with httpx.Client(transport=transport, base_url="https://api.example.com") as client:
        assert greeting(client, "c1") == "Hello, Sam Example!"
