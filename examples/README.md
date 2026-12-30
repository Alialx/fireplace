# Examples

- `demo_api/`: two versions of a small OpenAPI specification. Version 2 replaces the response field `full_name` with `display_name`, which is a breaking change.
- `demo_consumer/`: a Python project that depends on `full_name`, so version 2 breaks it.
- `orders_consumer/` and `orders_consumer_ts/`: the same small project in Python and TypeScript. The Orders API in `demo_api/` breaks both with its version 2.
- `bookshop_api/`: the eight APIs of [fireplace-example](https://github.com/Alialx/fireplace-example), with a new version for six of them.

Run the consumer's tests with `uv run pytest` from `demo_consumer/`.
