# Examples

- `demo_api/`: two versions of a small OpenAPI specification. Version 2 replaces the response field `full_name` with `display_name`, which is a breaking change.
- `demo_consumer/`: a Python project that depends on `full_name`, so version 2 breaks it.

Run the consumer's tests with `uv run pytest` from `demo_consumer/`.
