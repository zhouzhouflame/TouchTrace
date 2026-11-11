"""Explicit chat and decision API services, grouped by vendor.

provider_base owns credentials and client lifecycle. chat/ owns history,
cache/accounting and generation protocols. decision/ owns bounded choices.
vendors/<vendor>/chat.py and decision.py contain service-specific adapters.

Use make_chat_provider or make_decision_provider to select the API kind.
Each service owns its client and context; neither factory substitutes the
other service.
"""

from touchtrace.contract.decision import DecisionProvider
from touchtrace.provider.chat import discovered
from touchtrace.provider.chat.anthropic_compat import AnthropicCompatibleProvider
from touchtrace.provider.chat.base import BaseChatProvider, ChatProvider
from touchtrace.provider.chat.openai_compat import OpenAICompatibleProvider
from touchtrace.provider.chat.wire import (
    assistant_to_wire,
    mcp_blocks_to_content_blocks,
    tool_result_to_wire,
    tool_to_wire,
    user_content_to_openai,
)
from touchtrace.provider.decision.base import BaseDecisionProvider
from touchtrace.provider.provider_base import BaseAPIProvider
from touchtrace.provider.registry import (
    DecisionProviderSpec,
    VendorServices,
    decision_provider_capabilities,
    in_process_provider_ids,
    is_known,
    make_chat_provider,
    make_decision_provider,
    provider_capabilities,
    provider_class,
    provider_key_status,
    register_decision_provider,
    validate_model_ref,
)
from touchtrace.provider.vendors.anthropic.chat import AnthropicChatProvider
from touchtrace.provider.vendors.deepseek.chat import DeepSeekChatProvider
from touchtrace.provider.vendors.google.chat import GoogleChatProvider
from touchtrace.provider.vendors.liquid.decision import LiquidDecisionProvider
from touchtrace.provider.vendors.moonshot.chat import MoonshotChatProvider
from touchtrace.provider.vendors.openai.chat import OpenAIChatProvider
from touchtrace.provider.vendors.openai.decision import OpenAIDecisionProvider
from touchtrace.provider.vendors.openrouter.chat import OpenRouterChatProvider
from touchtrace.provider.vendors.openrouter.decision import OpenRouterDecisionProvider
from touchtrace.provider.vendors.qwen.chat import QwenChatProvider
from touchtrace.provider.vendors.typesafe.decision import TypeSafeDecisionProvider

__all__ = [
    "AnthropicChatProvider",
    "AnthropicCompatibleProvider",
    "BaseAPIProvider",
    "BaseChatProvider",
    "BaseDecisionProvider",
    "ChatProvider",
    "DecisionProvider",
    "DecisionProviderSpec",
    "VendorServices",
    "DeepSeekChatProvider",
    "GoogleChatProvider",
    "LiquidDecisionProvider",
    "MoonshotChatProvider",
    "OpenAIChatProvider",
    "OpenAICompatibleProvider",
    "OpenAIDecisionProvider",
    "OpenRouterChatProvider",
    "OpenRouterDecisionProvider",
    "QwenChatProvider",
    "TypeSafeDecisionProvider",
    "assistant_to_wire",
    "decision_provider_capabilities",
    "discovered",
    "in_process_provider_ids",
    "is_known",
    "make_chat_provider",
    "make_decision_provider",
    "mcp_blocks_to_content_blocks",
    "provider_capabilities",
    "provider_class",
    "provider_key_status",
    "register_decision_provider",
    "tool_result_to_wire",
    "tool_to_wire",
    "user_content_to_openai",
    "validate_model_ref",
]
