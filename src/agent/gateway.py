import os
from contextlib import asynccontextmanager

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import NoCredentialsError
from botocore.session import get_session
from httpx import URL, AsyncClient, Auth
from mcp.client.streamable_http import streamable_http_client
from strands.tools.mcp import MCPClient

GATEWAY_TIMEOUT = 7


class GatewayAuth(Auth):
    requires_request_body = True

    def __init__(self, region):
        self.region = region
        self.credentials = get_session().get_credentials()
        if self.credentials is None:
            raise NoCredentialsError()

    def auth_flow(self, request):
        # Botocore signs; the MCP SDK handles HTTP.
        headers = dict(request.headers)
        headers.pop("connection", None)
        aws_request = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers=headers,
        )
        SigV4Auth(
            self.credentials.get_frozen_credentials(), "bedrock-agentcore", self.region
        ).add_auth(aws_request)
        request.headers.update(dict(aws_request.headers))
        yield request


@asynccontextmanager
async def gateway_transport(url, invocation_id, actor_id):
    if URL(url).scheme != "https":
        raise ValueError("Gateway requires HTTPS")
    async with (
        AsyncClient(
            auth=GatewayAuth(os.environ["SUPPORT_REGION"]),
            headers={
                "x-support-invocation-id": invocation_id,
                "x-support-actor-id": actor_id,
            },
            timeout=GATEWAY_TIMEOUT,
        ) as client,
        streamable_http_client(url, http_client=client) as streams,
    ):
        yield streams


def connect_gateway(url, invocation_id, actor_id):
    return MCPClient(
        lambda: gateway_transport(url, invocation_id, actor_id),
        startup_timeout=GATEWAY_TIMEOUT,
    )
