import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError
from botocore.stub import Stubber
from starlette.testclient import TestClient

from src.agent import main, memory

MEMORY = "support_memory-0123456789"
ACTOR = "f418f498-e091-7039-8bce-ee7f8a052b06"
NAMESPACE = f"/users/{ACTOR}/preferences/"
A = "phase3-a-00000000-0000-4000-8000-000000000001"
B = "phase3-b-00000000-0000-4000-8000-000000000002"
HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                "os.environ",
                {
                    "SUPPORT_REGION": "us-east-1",
                    "SUPPORT_MODEL_ID": "us.anthropic.claude-haiku-5-5",
                    "SUPPORT_MEMORY_ID": MEMORY,
                    "AWS_ACCESS_KEY_ID": "offline",
                    "AWS_SECRET_ACCESS_KEY": "offline",
                },
                clear=True,
            )
        )
        self.enterContext(patch.object(main, "buyer_identity", return_value=ACTOR))
        self.enterContext(patch.object(main, "buyer_has_profile", return_value=True))
        self.enterContext(patch.object(main, "check_prompt", return_value=True))
        model = main.create_agent().model
        self.bedrock = self.enterContext(Stubber(model.client))
        self.converse = self.enterContext(
            patch.object(model.client, "converse", wraps=model.client.converse)
        )
        self.enterContext(patch.object(main, "BedrockModel", return_value=model))
        self.client = self.enterContext(TestClient(main.app))
        self.events = []
        self.aws = Mock()
        self.session = self.enterContext(
            patch(
                "bedrock_agentcore.memory.integrations.strands.session_manager.boto3.Session"
            )
        )
        self.session.return_value.client.return_value = self.aws
        self.aws.create_event.side_effect = self.store_event
        self.aws.list_events.side_effect = self.list_events
        self.aws.retrieve_memory_records.return_value = {"memoryRecordSummaries": []}

    def store_event(self, **event):
        self.assertEqual((event["memoryId"], event["actorId"]), (MEMORY, ACTOR))
        event = {
            **event,
            "eventId": f"event-{len(self.events)}",
            "eventTimestamp": datetime.now(UTC),
        }
        self.events.append(event)
        return {"event": event}

    def list_events(self, memoryId, actorId, sessionId, filter=None, **_):
        self.assertEqual(memoryId, MEMORY)
        self.assertIn(actorId, (ACTOR, "agent_default", f"session_{sessionId}"))
        filters = (filter or {}).get("eventMetadata", [])
        return {
            "events": [
                event
                for event in reversed(self.events)
                if (event["actorId"], event["sessionId"]) == (actorId, sessionId)
                and all(
                    event.get("metadata", {}).get(item["left"]["metadataKey"])
                    == item["right"]["metadataValue"]
                    for item in filters
                )
            ]
        }

    def post(self, prompt, session=None, answer=None):
        if answer:
            self.bedrock.add_response(
                "converse",
                {
                    "output": {
                        "message": {"role": "assistant", "content": [{"text": answer}]}
                    },
                    "stopReason": "end_turn",
                    "usage": {"inputTokens": 5, "outputTokens": 3, "totalTokens": 8},
                    "metrics": {"latencyMs": 1},
                },
            )
        response = self.client.post(
            "/invocations",
            headers={HEADER: session} if session else {},
            json={
                "prompt": prompt,
                "actorId": "forged",
                "sessionId": A,
            },
        )
        self.bedrock.assert_no_pending_responses()
        return response.json()["answer"].strip()

    def test_native_manager_restores_session_and_injects_preference_across_sessions(
        self,
    ):
        statement = "My preferred AWS region is eu-west-1."
        self.assertEqual(self.post(statement, A, "Understood."), "Understood.")
        self.assertEqual(self.post("Which one did I say?", A, "eu-west-1"), "eu-west-1")
        history = self.converse.call_args.kwargs["messages"]
        self.assertEqual(
            [block["text"] for message in history for block in message["content"]],
            [statement, "Understood.", "Which one did I say?"],
        )
        self.assertTrue(
            any(
                call.kwargs["actorId"] == f"session_{A}"
                for call in self.aws.list_events.call_args_list
            )
        )

        self.aws.retrieve_memory_records.return_value = {
            "memoryRecordSummaries": [
                {"content": {"text": "User prefers eu-west-1."}, "score": 0.9}
            ],
        }
        question = "What is my preferred region?"
        self.assertEqual(self.post(question, B, "eu-west-1"), "eu-west-1")
        self.aws.retrieve_memory_records.assert_called_with(
            memoryId=MEMORY,
            namespacePath=NAMESPACE,
            searchCriteria={"searchQuery": question, "topK": 3},
        )
        messages = self.converse.call_args.kwargs["messages"]
        self.assertEqual(len(messages), 1)
        self.assertEqual(
            messages[0]["content"],
            [
                {"text": "<user_context>User prefers eu-west-1.</user_context>"},
                {"text": question},
            ],
        )
        self.aws.delete_event.assert_not_called()

    def test_same_session_is_scoped_to_each_buyer(self):
        other_actor = "575ad40d-f98e-4847-90fc-897772471902"
        with patch.object(memory, "AgentCoreMemorySessionManager") as manager:
            memory.open_memory(A, ACTOR)
            memory.open_memory(A, other_actor)
        for call, actor in zip(
            manager.call_args_list, (ACTOR, other_actor), strict=True
        ):
            config = call.args[0]
            self.assertEqual(config.actor_id, actor)
            self.assertEqual(config.session_id, A)
            self.assertEqual(
                set(config.retrieval_config), {f"/users/{actor}/preferences/"}
            )

    def test_payload_cannot_supply_missing_runtime_session(self):
        self.assertEqual(self.post("Hello", answer="Hello!"), "Hello!")
        self.session.assert_not_called()

    def test_memory_read_failure_does_not_invent_context(self):
        self.aws.retrieve_memory_records.side_effect = ClientError(
            {
                "Error": {"Code": "AccessDeniedException", "Message": "private"},
            },
            "RetrieveMemoryRecords",
        )
        self.assertEqual(
            self.post("Which region do I prefer?", A, "I cannot recall."),
            "I cannot recall.",
        )
        self.assertEqual(
            self.converse.call_args.kwargs["messages"],
            [
                {"role": "user", "content": [{"text": "Which region do I prefer?"}]},
            ],
        )

    def test_memory_write_failure_does_not_invoke_model_again(self):
        def reject_assistant_event(**event):
            if any(
                item.get("conversational", {}).get("role") == "ASSISTANT"
                for item in event["payload"]
            ):
                raise ClientError(
                    {"Error": {"Code": "AccessDeniedException"}}, "CreateEvent"
                )
            return self.store_event(**event)

        self.aws.create_event.side_effect = reject_assistant_event
        self.assertEqual(self.post("Hello", A, "Hello!"), main.UNAVAILABLE)
        self.converse.assert_called_once()
