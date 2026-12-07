"""Production provider adapters for common HTTP authentication dialects."""

from __future__ import annotations

from typing import Any

from .architecture import (
    ProviderAdapter,
)
from .provider_descriptor import ProviderDescriptor, ProviderDescriptorRegistry
from .registry import AdapterRegistry
from .runtime_constants import PROVIDER_ALIASES as LEGACY_PROVIDER_ALIASES
from .providers.base import (
    HttpBearerProviderAdapter,
    NoAuthProviderAdapter,
)
from .providers.anthropic import AnthropicProviderAdapter
from .providers.constants import PROVIDER_DEFAULT_BASE_URLS, ZAI_MODEL_FALLBACK_IDS
from .providers.native import AgyProviderAdapter, CodexProviderAdapter
from .providers.ollama import OllamaCloudProviderAdapter, OllamaProviderAdapter
from .providers.openrouter import OpenRouterProviderAdapter
from .providers.tabitoken import TabitokenProviderAdapter
from .providers.cielairouter import CielAiRouterProviderAdapter
from .providers.lm_studio import LMStudioProviderAdapter
from .providers.nim import SelfHostedNimProviderAdapter
from .providers.nvidia import NvidiaHostedProviderAdapter
from .providers.vllm import VllmProviderAdapter
from .providers.sglang import SglangProviderAdapter
from .providers.deepseek import DeepSeekProviderAdapter
from .providers.zai import (
    ZaiApiProviderAdapter,
    ZaiCodingPlanProviderAdapter,
    ZaiProviderAdapter,
    ZaiStartPlanProviderAdapter,
)
from .providers.kimi import KimiProviderAdapter
from .providers.fireworks import FireworksProviderAdapter
from .providers.meta import MetaModelProviderAdapter
from .providers.alibaba import (
    AlibabaIndividualTokenPlanProviderAdapter,
    AlibabaModelStudioProviderAdapter,
    AlibabaTokenPlanProviderAdapter,
)
from .providers.github_copilot_oauth import (
    GitHubCopilotOAuthProviderAdapter,
)
from .providers.opencode import OpenCodeProviderAdapter
from .providers.opencode_go import OpenCodeGoProviderAdapter
from .providers.xai import XaiProviderAdapter
from .providers.catalog import COMPATIBLE_PROVIDER_SPECS, catalog_provider_factory
from .providers.anthropic_catalog import (
    ANTHROPIC_COMPATIBLE_PROVIDER_SPECS,
    anthropic_catalog_provider_factory,
)
from .providers.cloud import AzureOpenAIProviderAdapter, CodeBuddyCnProviderAdapter


PROVIDER_DESCRIPTORS = ProviderDescriptorRegistry(
    (
        ProviderDescriptor("anthropic", "Claude Native", AnthropicProviderAdapter),
        ProviderDescriptor("agy", "AGY", AgyProviderAdapter),
        ProviderDescriptor("codex", "Codex Native", CodexProviderAdapter),
        ProviderDescriptor("ollama", "Ollama", OllamaProviderAdapter),
        ProviderDescriptor("ollama-cloud", "Ollama Cloud", OllamaCloudProviderAdapter),
        ProviderDescriptor("deepseek", "DeepSeek.com", DeepSeekProviderAdapter),
        ProviderDescriptor("opencode", "OpenCode Console", OpenCodeProviderAdapter),
        ProviderDescriptor("opencode-go", "OpenCode Go", OpenCodeGoProviderAdapter),
        ProviderDescriptor("kimi", "Kimi.com", KimiProviderAdapter),
        ProviderDescriptor("zai", "Z.AI GLM", ZaiProviderAdapter),
        ProviderDescriptor(
            "zai-api",
            "Z.AI Model API (API Key)",
            ZaiApiProviderAdapter,
            aliases=("zai-general", "zai-payg"),
        ),
        ProviderDescriptor(
            "zai-coding-plan",
            "Z.AI Coding Plan",
            ZaiCodingPlanProviderAdapter,
            aliases=("zai-coding",),
        ),
        ProviderDescriptor(
            "zai-start-plan",
            "Z.AI Start Plan",
            ZaiStartPlanProviderAdapter,
            aliases=("zai-start",),
        ),
        ProviderDescriptor("vllm", "vLLM", VllmProviderAdapter),
        ProviderDescriptor(
            "sglang", "SGLang", SglangProviderAdapter, aliases=("sgl", "sglang-local")
        ),
        ProviderDescriptor("lm-studio", "LM Studio", LMStudioProviderAdapter),
        ProviderDescriptor("nvidia-hosted", "Nvidia Hosted", NvidiaHostedProviderAdapter),
        ProviderDescriptor("self-hosted-nim", "Self Hosted NIM", SelfHostedNimProviderAdapter),
        ProviderDescriptor("openrouter", "OpenRouter", OpenRouterProviderAdapter),
        ProviderDescriptor(
            "tabitoken",
            "TaBiAI (Tabitoken.com)",
            TabitokenProviderAdapter,
            aliases=("tabi", "tabiai", "tabi-token"),
        ),
        ProviderDescriptor(
            "cielairouter",
            "CielAiRouter",
            CielAiRouterProviderAdapter,
            aliases=("ciel-ai-router", "ciel-router"),
        ),
        ProviderDescriptor("xai", "xAI", XaiProviderAdapter, aliases=("grok",)),
        ProviderDescriptor("fireworks", "Fireworks.ai", FireworksProviderAdapter),
        ProviderDescriptor(
            "meta",
            "Meta Model API",
            MetaModelProviderAdapter,
            aliases=("muse", "muse-spark", "meta-model-api"),
        ),
        ProviderDescriptor(
            "alims-intl",
            "Alibaba Model Studio International",
            AlibabaModelStudioProviderAdapter,
            aliases=("dashscope-intl",),
        ),
        ProviderDescriptor(
            "alitoken",
            "Alibaba Model Studio Token Plan (Singapore)",
            AlibabaTokenPlanProviderAdapter,
            aliases=("alibaba-token", "alibaba-token-plan", "bailian-token"),
        ),
        ProviderDescriptor(
            "alitoken-individual",
            "Alibaba Token Plan Individual",
            AlibabaIndividualTokenPlanProviderAdapter,
            aliases=("alibaba-token-individual", "bailian-token-individual"),
        ),
        ProviderDescriptor(
            "github-copilot-oauth",
            "GitHub Copilot OAuth",
            GitHubCopilotOAuthProviderAdapter,
            aliases=("copilot-oauth", "github-oauth"),
        ),
        ProviderDescriptor(
            "azure",
            "Azure OpenAI",
            AzureOpenAIProviderAdapter,
            aliases=("azure-openai",),
        ),
        ProviderDescriptor(
            "codebuddy-cn",
            "CodeBuddy CN",
            CodeBuddyCnProviderAdapter,
            aliases=("cbcn", "codebuddy"),
        ),
        *(
            ProviderDescriptor(
                spec.name,
                spec.label,
                catalog_provider_factory(spec),
                aliases=spec.aliases,
            )
            for spec in COMPATIBLE_PROVIDER_SPECS
        ),
        *(
            ProviderDescriptor(
                spec.name,
                spec.label,
                anthropic_catalog_provider_factory(spec),
                aliases=spec.aliases,
            )
            for spec in ANTHROPIC_COMPATIBLE_PROVIDER_SPECS
        ),
    )
)
PROVIDER_ADAPTERS: AdapterRegistry[ProviderAdapter] = AdapterRegistry()
PROVIDER_LABELS: dict[str, str] = {
    descriptor.normalized_name: descriptor.label
    for descriptor in PROVIDER_DESCRIPTORS.descriptors()
}
PROVIDER_ALIASES: dict[str, str] = {
    **LEGACY_PROVIDER_ALIASES,
    **PROVIDER_DESCRIPTORS.aliases(),
}

for _descriptor in PROVIDER_DESCRIPTORS.descriptors():
    PROVIDER_ADAPTERS.register(
        _descriptor.normalized_name,
        _descriptor.create,
    )


def provider_default_configurations() -> dict[str, dict[str, Any]]:
    """Build fresh provider defaults from the registered concrete adapters."""

    return {
        name: dict(PROVIDER_ADAPTERS.create(name).default_configuration())
        for name in PROVIDER_ADAPTERS.names()
    }


__all__ = [
    "PROVIDER_ADAPTERS",
    "PROVIDER_ALIASES",
    "PROVIDER_DEFAULT_BASE_URLS",
    "PROVIDER_DESCRIPTORS",
    "PROVIDER_LABELS",
    "provider_default_configurations",
    "HttpBearerProviderAdapter",
    "NoAuthProviderAdapter",
    "AgyProviderAdapter",
    "AnthropicProviderAdapter",
    "CodexProviderAdapter",
    "DeepSeekProviderAdapter",
    "FireworksProviderAdapter",
    "KimiProviderAdapter",
    "GitHubCopilotOAuthProviderAdapter",
    "LMStudioProviderAdapter",
    "MetaModelProviderAdapter",
    "AlibabaModelStudioProviderAdapter",
    "AlibabaIndividualTokenPlanProviderAdapter",
    "AlibabaTokenPlanProviderAdapter",
    "NvidiaHostedProviderAdapter",
    "OllamaCloudProviderAdapter",
    "OllamaProviderAdapter",
    "OpenCodeGoProviderAdapter",
    "OpenCodeProviderAdapter",
    "OpenRouterProviderAdapter",
    "SelfHostedNimProviderAdapter",
    "VllmProviderAdapter",
    "SglangProviderAdapter",
    "XaiProviderAdapter",
    "ZaiProviderAdapter",
    "ZaiApiProviderAdapter",
    "ZaiCodingPlanProviderAdapter",
    "ZaiStartPlanProviderAdapter",
    "ZAI_MODEL_FALLBACK_IDS",
]
