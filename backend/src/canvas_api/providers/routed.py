"""One generator per provider, chosen by the job's provider."""

from __future__ import annotations

from ..contract import Provider
from .base import GenerationRequest, GenerationResult, Generator, ProviderError


class ByProvider:
    def __init__(self, generators: dict[Provider, Generator]) -> None:
        self._generators = generators
        # The worker asks this before knowing the job's provider: true if any
        # can resume, and a provider that can't says so when run.
        self.resumable = any(getattr(g, "resumable", False) for g in generators.values())

    async def run(self, request: GenerationRequest) -> GenerationResult:
        generator = self._generators.get(request.provider)
        if generator is None:
            raise ProviderError(f"no {request.provider} generator is set up")
        return await generator.run(request)
