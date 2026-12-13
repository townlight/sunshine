"""Records-ai LLM integration shim — re-exports townlight_core.llm public API.

Phase 2 Step 5c: records-ai no longer maintains its own LLM stack. All
provider, template, registry, and context-assembly logic lives in
``townlight_core.llm`` (>=0.2.0). This module re-exports the symbols that
records-ai application code historically imported from ``app.llm`` so
existing call sites continue to work unchanged.

The thin wrappers in :mod:`app.llm.client` and :mod:`app.llm.context_manager`
provide the small amount of records-ai-specific glue (lazy provider
construction bound to records-ai settings, and a no-arg
``get_active_model_context_window`` that opens its own session via
records-ai's ``async_session_maker``).
"""

from townlight_core.llm import (
    CONFIG_SCHEMAS,
    DEFAULT_CONTEXT_WINDOW,
    DEFAULT_MAX_ATTEMPTS,
    OVERRIDE_REGISTRY,
    PROVIDER_REGISTRY,
    TOWNLIGHT_CORE_DEFAULT_APP,
    AnthropicConfig,
    AnthropicProvider,
    ContextBlock,
    # Providers
    LLMProvider,
    MissingModelError,
    # Registry
    ModelRegistry,
    ModelRegistryCreate,
    ModelRegistryRead,
    ModelRegistryServiceError,
    ModelRegistryUpdate,
    OllamaConfig,
    OllamaProvider,
    OpenAIConfig,
    OpenAIProvider,
    # Templates
    PromptTemplate,
    PromptTemplateCreate,
    PromptTemplateError,
    PromptTemplateNotFoundError,
    PromptTemplateRead,
    PromptTemplateRenderError,
    RenderedPrompt,
    # Structured output
    StructuredOutput,
    StructuredOutputFailure,
    # Context utilities
    TokenBudget,
    assemble_context,
    blocks_to_prompt,
    build_provider,
    count_tokens,
    estimate_tokens,
    get_active_model,
    get_provider,
    list_providers,
    model_registry_router,
    register_provider,
    register_template_override,
    render_template,
    require_active_model,
    resolve_template,
    sanitize_for_llm,
    unregister_template_override,
)

from townlight_records.llm.client import generate

# Records-ai-specific glue surfaces.
from townlight_records.llm.context_manager import get_active_model_context_window

__all__ = [
    "CONFIG_SCHEMAS",
    "DEFAULT_CONTEXT_WINDOW",
    "DEFAULT_MAX_ATTEMPTS",
    "OVERRIDE_REGISTRY",
    "PROVIDER_REGISTRY",
    "TOWNLIGHT_CORE_DEFAULT_APP",
    "AnthropicConfig",
    "AnthropicProvider",
    "ContextBlock",
    # Providers
    "LLMProvider",
    "MissingModelError",
    # Registry
    "ModelRegistry",
    "ModelRegistryCreate",
    "ModelRegistryRead",
    "ModelRegistryServiceError",
    "ModelRegistryUpdate",
    "OllamaConfig",
    "OllamaProvider",
    "OpenAIConfig",
    "OpenAIProvider",
    # Templates
    "PromptTemplate",
    "PromptTemplateCreate",
    "PromptTemplateError",
    "PromptTemplateNotFoundError",
    "PromptTemplateRead",
    "PromptTemplateRenderError",
    "RenderedPrompt",
    # Structured output
    "StructuredOutput",
    "StructuredOutputFailure",
    # Context utilities
    "TokenBudget",
    "assemble_context",
    "blocks_to_prompt",
    "build_provider",
    "count_tokens",
    "estimate_tokens",
    # Records-ai-local
    "generate",
    "get_active_model",
    "get_active_model_context_window",
    "get_provider",
    "list_providers",
    "model_registry_router",
    "register_provider",
    "register_template_override",
    "render_template",
    "require_active_model",
    "resolve_template",
    "sanitize_for_llm",
    "unregister_template_override",
]
