"""LLM tool-calling copilot: supervisor, specialist agents, approvals, memory."""

import warnings

# LangChain's tool-input serialization inspects the injected ToolRuntime, whose context
# is our CopilotContext dataclass; pydantic warns that it expected None. Harmless noise.
warnings.filterwarnings(
    "ignore",
    message=(
        r"Pydantic serializer warnings:\s+"
        r"PydanticSerializationUnexpectedValue\(Expected `none`"
    ),
    category=UserWarning,
)
