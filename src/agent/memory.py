import logging
import os
import re

from bedrock_agentcore.memory.integrations.strands.config import (
    AgentCoreMemoryConfig,
    RetrievalConfig,
)
from bedrock_agentcore.memory.integrations.strands.session_manager import (
    AgentCoreMemorySessionManager,
)
from botocore.config import Config

# Keep the SDK's recall count, but not its raw queries, record data, or service errors.
logging.getLogger("bedrock_agentcore.memory").setLevel(logging.CRITICAL + 1)
recall_log = logging.getLogger(AgentCoreMemorySessionManager.__module__)
recall_log.setLevel(logging.INFO)
recall_log.addFilter(lambda record: record.msg == "Retrieved %s customer context items")
recall_log.addHandler(logging.StreamHandler())
recall_log.propagate = False


def open_memory(session_id, actor_id):
    if not os.getenv("SUPPORT_MEMORY_ID") or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{32,99}", session_id or ""
    ):
        return None
    return AgentCoreMemorySessionManager(
        AgentCoreMemoryConfig(
            memory_id=os.environ["SUPPORT_MEMORY_ID"],
            actor_id=actor_id,
            session_id=session_id,
            retrieval_config={
                f"/users/{actor_id}/preferences/": RetrievalConfig(top_k=3)
            },
            async_mode=True,
            filter_restored_tool_context=True,
        ),
        region_name=os.environ["SUPPORT_REGION"],
        boto_client_config=Config(
            connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1}
        ),
    )
