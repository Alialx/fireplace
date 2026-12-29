"""Sends model requests within a spending limit."""

from collections.abc import Callable
from typing import Any

import anthropic
from anthropic.types import Message, Usage

# US dollars per million tokens: input, output. Models not listed here are refused.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}
CACHE_WRITE = 1.25
CACHE_READ = 0.10

Record = Callable[[str, str, Usage, float], None]


class BudgetExceeded(Exception):
    pass


def cost(model: str, usage: Usage) -> float:
    price_in, price_out = PRICES[model]
    written = (usage.cache_creation_input_tokens or 0) * CACHE_WRITE
    read = (usage.cache_read_input_tokens or 0) * CACHE_READ
    return (
        (usage.input_tokens + written + read) * price_in + usage.output_tokens * price_out
    ) / 1e6


class Model:
    """A Claude model that stops accepting requests when its budget could run out."""

    def __init__(
        self, client: anthropic.Anthropic, name: str, budget_usd: float, record: Record
    ) -> None:
        if name not in PRICES:
            raise ValueError(f"no price is known for {name}, so its spending can't be limited")
        self.name = name
        self.spent = 0.0
        self._client = client
        self._budget = budget_usd
        self._record = record

    def _reserve(self, max_tokens: int, messages: list[Any]) -> None:
        # Characters / 3 overstates the token count of most code, which is the safe direction.
        price_in, price_out = PRICES[self.name]
        size = len(str(messages)) / 3
        worst = (size * price_in * CACHE_WRITE + max_tokens * price_out) / 1e6
        if self.spent + worst > self._budget:
            raise BudgetExceeded(f"${self.spent:.4f} of ${self._budget:.2f} used")

    def _account(self, purpose: str, message: Message) -> None:
        amount = cost(self.name, message.usage)
        self.spent += amount
        self._record(purpose, self.name, message.usage, amount)

    def send(
        self, purpose: str, *, system: str, messages: list[Any], tools: list[Any], max_tokens: int
    ) -> Message:
        self._reserve(max_tokens, messages)
        message = self._client.messages.create(
            model=self.name,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            tools=tools,
            cache_control={"type": "ephemeral"},
        )
        self._account(purpose, message)
        return message

    def extract[T](
        self, purpose: str, *, system: str, prompt: str, output: type[T], max_tokens: int
    ) -> T:
        messages: list[Any] = [{"role": "user", "content": prompt}]
        self._reserve(max_tokens, messages)
        message = self._client.messages.parse(
            model=self.name,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_format=output,
        )
        self._account(purpose, message)
        if message.stop_reason != "end_turn" or message.parsed_output is None:
            raise RuntimeError(f"no usable output: {message.stop_reason}")
        return message.parsed_output
