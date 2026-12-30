"""Connects to Claude and Pinecone, through Sprites connectors or with a key."""

from functools import cached_property

import anthropic
from pydantic import SecretStr

from fireplace.config import Settings
from fireplace.github.app import GitHub, GitHubApp
from fireplace.github.connector import GitHubConnector
from fireplace.memory import MemoryStore
from fireplace.memory.pinecone_store import PineconeConnector, PineconeMemory, create_index
from fireplace.runtime.gateway import Gateway, inside_sprite


class NotConfigured(Exception):
    pass


def require(secret: SecretStr | None) -> str:
    if secret is None:
        raise NotConfigured
    return secret.get_secret_value()


class Services:
    """A connector is used wherever there is one. A key is only needed for the others."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @cached_property
    def gateway(self) -> Gateway | None:
        return Gateway() if inside_sprite() else None

    def _connector(self, provider: str) -> str | None:
        return self.gateway.connectors.get(provider) if self.gateway else None

    def route(self, provider: str) -> str:
        return "connector" if self._connector(provider) else "key"

    def claude(self, timeout: float = 120) -> anthropic.Anthropic:
        address = self._connector("anthropic")
        if address and self.gateway:
            return anthropic.Anthropic(
                api_key="held-by-the-connector",
                base_url=address,
                http_client=self.gateway.client,
                timeout=timeout,
            )
        return anthropic.Anthropic(
            api_key=require(self._settings.anthropic_api_key), timeout=timeout
        )

    def github(self) -> GitHub:
        settings = self._settings
        if settings.github_route == "connector":
            address = self._connector("github")
            allowed = settings.github_repositories.replace(",", " ").split()
            if not (address and self.gateway and allowed):
                raise NotConfigured
            return GitHubConnector(self.gateway.client, address, allowed)
        if settings.github_app_id is None or settings.github_app_private_key_path is None:
            raise NotConfigured
        return GitHubApp.from_file(settings.github_app_id, settings.github_app_private_key_path)

    def memory(self) -> MemoryStore:
        address = self._connector("pinecone")
        if address and self.gateway:
            return PineconeConnector(self.gateway.client, address, self._settings.pinecone_index)
        return PineconeMemory(
            require(self._settings.pinecone_api_key), self._settings.pinecone_index
        )

    def create_index(self) -> bool:
        """Returns False if the index already exists."""
        address = self._connector("pinecone")
        if address and self.gateway:
            return PineconeConnector(
                self.gateway.client, address, self._settings.pinecone_index
            ).create()
        return create_index(require(self._settings.pinecone_api_key), self._settings.pinecone_index)

    def index_exists(self) -> bool:
        address = self._connector("pinecone")
        if address and self.gateway:
            return PineconeConnector(
                self.gateway.client, address, self._settings.pinecone_index
            ).exists()
        return PineconeMemory.exists(
            require(self._settings.pinecone_api_key), self._settings.pinecone_index
        )
