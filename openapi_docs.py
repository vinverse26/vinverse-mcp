"""Swagger UI and OpenAPI for vinverse-mcp.

This module only adds documentation routes. It does not change the handlers,
authentication, or responses of any existing route, and it does not read
secret values into the document.
"""

from __future__ import annotations

import json
import textwrap
from typing import Any

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

# Swagger UI assets are loaded by the browser from a pinned CDN release.
# The page above that UI is rendered by this service, so the route and tool
# catalog is still readable when the CDN is unreachable.
_SWAGGER_UI_VERSION = "5.17.14"
_SWAGGER_UI_CSS = f"https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/{_SWAGGER_UI_VERSION}/swagger-ui.min.css"
_SWAGGER_UI_JS = f"https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/{_SWAGGER_UI_VERSION}/swagger-ui-bundle.min.js"

_SESSION = "sessionCookie"
_DEPLOY_KEY = "deployKey"
_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}
_MCP_METHODS = ("GET", "POST", "DELETE")

_AUTH_LABELS = {
    "none": "None",
    "session": "Session cookie",
    "session+admin": "Session cookie and admin check",
    "session-or-deploy-key": "Session cookie or deploy key",
    "mcp": "None (MCP protocol; not the session cookie, admin check, or deploy key)",
}


def iter_application_http_routes(mcp) -> list[tuple[str, str]]:
    """Every HTTP API this process serves, as ``(METHOD, path)``.

    Starlette synthesizes ``HEAD`` for each ``GET`` route. Those aliases are
    omitted here; ``GET`` already documents them. The streamable HTTP MCP
    endpoint is not a ``custom_route``, so it is added from the server
    settings. Its transport accepts GET, POST, and DELETE.
    """
    found: list[tuple[str, str]] = []
    for route in mcp._custom_starlette_routes:
        if not isinstance(route, Route):
            continue
        for method in sorted(route.methods or []):
            if method == "HEAD":
                continue
            found.append((method, route.path))
    mcp_path = mcp.settings.streamable_http_path
    for method in _MCP_METHODS:
        found.append((method, mcp_path))
    return found


def documented_operations(spec: dict) -> set[tuple[str, str]]:
    """``(METHOD, path)`` pairs declared as operations in an OpenAPI document."""
    found: set[tuple[str, str]] = set()
    for path, item in spec.get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        for method in item:
            if method.startswith("x-") or method not in _HTTP_METHODS:
                continue
            found.add((method.upper(), path))
    return found


def build_openapi_document(mcp) -> dict:
    """OpenAPI 3.0 document for the routes and MCP tools registered on ``mcp``."""
    tools = _mcp_tools(mcp)
    spec = _document(mcp.settings.streamable_http_path, tools)
    documented = documented_operations(spec)
    spec["x-undocumented-routes"] = [
        {"method": method, "path": path}
        for method, path in iter_application_http_routes(mcp)
        if (method, path) not in documented
    ]
    return spec


def register_docs_routes(mcp) -> None:
    """Serve ``GET /docs`` and ``GET /openapi.json``. Neither route requires auth."""

    @mcp.custom_route("/openapi.json", methods=["GET"], name="openapi_json")
    async def openapi_json(request: Request) -> JSONResponse:
        return JSONResponse(build_openapi_document(mcp))

    @mcp.custom_route("/docs", methods=["GET"], name="swagger_ui")
    async def swagger_ui(request: Request) -> HTMLResponse:
        return HTMLResponse(render_swagger_page(build_openapi_document(mcp)))


def render_swagger_page(spec: dict) -> str:
    """HTML page: MCP tool catalog, HTTP route index, then Swagger UI."""
    tools_html = "\n".join(_tool_card(tool) for tool in spec.get("x-mcp-tools", []))
    rows = "\n".join(_route_row(method, path, operation) for method, path, operation in _iter_operations(spec))
    mcp_path = _mcp_path(spec)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>vinverse-mcp API</title>
  <link rel="stylesheet" href="{_SWAGGER_UI_CSS}">
  <style>
    .vinverse-docs {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #1b1b1b; background: #fff; }}
    .vinverse-docs header, .vinverse-docs section {{ padding: 20px 28px; }}
    .vinverse-docs header {{ background: #0f172a; color: #f8fafc; }}
    .vinverse-docs header a {{ color: #93c5fd; }}
    .vinverse-docs h1, .vinverse-docs h2, .vinverse-docs h3 {{ margin: 0 0 8px; }}
    .vinverse-docs .badge {{ display: inline-block; font-size: 12px; font-weight: 700; letter-spacing: 0.02em; background: #ffedd5; color: #9a3412; border-radius: 999px; padding: 2px 8px; vertical-align: middle; }}
    .vinverse-docs .note {{ background: #fff7ed; border: 1px solid #fdba74; padding: 12px 14px; border-radius: 8px; }}
    .vinverse-docs .tool {{ border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; margin: 12px 0; }}
    .vinverse-docs .tool pre {{ white-space: pre-wrap; font-family: inherit; margin: 8px 0; }}
    .vinverse-docs table {{ border-collapse: collapse; width: 100%; font-size: 14px; }}
    .vinverse-docs th, .vinverse-docs td {{ border-bottom: 1px solid #e5e7eb; text-align: left; padding: 8px 10px; vertical-align: top; }}
    .vinverse-docs code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.92em; }}
    #swagger-fallback {{ display: none; margin: 16px 28px; padding: 12px 14px; background: #fef2f2; border: 1px solid #fecaca; }}
  </style>
</head>
<body>
  <div class="vinverse-docs">
    <header>
      <h1>vinverse-mcp</h1>
      <p>HTTP APIs are listed below and in Swagger UI. <strong>MCP tools are not REST endpoints.</strong>
      They are called through the streamable HTTP endpoint <code>{_escape(mcp_path)}</code>.
      Machine-readable document: <a href="/openapi.json">/openapi.json</a>.</p>
    </header>
    <section>
      <h2><span class="badge">MCP tools</span> Not REST endpoints</h2>
      <div class="note">
        <p>The tools below are Model Context Protocol tools. Invoke one with a JSON-RPC
        <code>tools/call</code> message on <code>POST {_escape(mcp_path)}</code>.
        <code>GET {_escape(mcp_path)}</code> opens the server-to-client event stream.
        <code>DELETE {_escape(mcp_path)}</code> ends a session.
        The session id, when the server issues one, is the <code>mcp-session-id</code> header.</p>
        <p>Authentication: none. This protocol endpoint does not use the session cookie,
        the admin check, or the deploy key. No secret, key, cookie, or environment value
        is published on this page.</p>
      </div>
      {tools_html}
    </section>
    <section>
      <h2>HTTP routes</h2>
      <table>
        <thead>
          <tr><th>Method</th><th>Path</th><th>Summary</th><th>Authentication</th></tr>
        </thead>
        <tbody>
          {rows}
        </tbody>
      </table>
    </section>
  </div>
  <p id="swagger-fallback">Swagger UI did not load from the CDN. The tables above and <a href="/openapi.json">/openapi.json</a> are the API document.</p>
  <div id="swagger-ui"></div>
  <script src="{_SWAGGER_UI_JS}" onload="bootSwagger()" onerror="showSwaggerFallback()"></script>
  <script>
    function showSwaggerFallback() {{
      var node = document.getElementById("swagger-fallback");
      if (node) node.style.display = "block";
    }}
    function bootSwagger() {{
      if (!window.SwaggerUIBundle) {{
        showSwaggerFallback();
        return;
      }}
      window.ui = SwaggerUIBundle({{
        url: "/openapi.json",
        dom_id: "#swagger-ui",
        deepLinking: true,
        docExpansion: "list",
        defaultModelsExpandDepth: 1,
        persistAuthorization: false
      }});
    }}
  </script>
</body>
</html>
"""


def _document(mcp_path: str, tools: list[dict]) -> dict:
    tool_names = ", ".join(f"`{tool['name']}`" for tool in tools) or "(none registered)"
    info_description = "\n".join(
        [
            "HTTP API and MCP tool reference for vinverse-mcp.",
            "",
            "REST routes are the operations under `/health`, `/api/*`, `/docs`, and `/openapi.json`.",
            f"MCP tools are not REST endpoints. They are invoked with JSON-RPC `tools/call` on `POST {mcp_path}`.",
            f"`GET {mcp_path}` opens the server stream and `DELETE {mcp_path}` ends a session.",
            "",
            f"Registered MCP tools: {tool_names}.",
            "Full tool descriptions and input schemas are in `x-mcp-tools` and in the description of `POST` on the MCP path.",
            "",
            "Starlette also answers `HEAD` for every `GET` route with the same headers and an empty body. `HEAD` is not listed separately.",
            "",
            "This document describes authentication requirements. It does not contain secret values, cookie values, keys, or environment values.",
            "",
            _tools_markdown(mcp_path, tools),
        ]
    )
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "vinverse-mcp",
            "version": "1.0.0",
            "description": info_description,
        },
        "servers": [{"url": "/", "description": "This vinverse-mcp server"}],
        "tags": [
            {"name": "Health", "description": "Load-balancer health check. No authentication."},
            {
                "name": "Auth",
                "description": (
                    "Google sign-in, the session cookie, and the access-request queue. "
                    "These are REST routes used by the web app."
                ),
            },
            {
                "name": "Deploy",
                "description": (
                    "REST wrappers that start a deploy or read its status. "
                    "A valid session cookie or the deploy key authorizes them. "
                    "The same actions exist as MCP tools on the MCP endpoint; those tools are not these paths."
                ),
            },
            {
                "name": "MCP",
                "description": (
                    "Model Context Protocol streamable HTTP endpoint. "
                    "The operations on this tag are the protocol transport. "
                    "The tools themselves are not REST endpoints; they are listed in x-mcp-tools "
                    "and in the POST operation description."
                ),
            },
            {"name": "Documentation", "description": "Swagger UI and this OpenAPI document. No authentication."},
        ],
        "paths": _paths(mcp_path, tools),
        "components": _components(),
        "x-mcp-tools": tools,
        "x-mcp-endpoint": mcp_path,
    }


def _paths(mcp_path: str, tools: list[dict]) -> dict:
    reg_id = _path_param(
        "reg_id",
        "Registration id returned by POST /api/auth/register.",
    )
    session_header = _header_param(
        "mcp-session-id",
        "MCP session id returned by the server during initialize. This is not the browser session cookie.",
        required=False,
    )
    return {
        "/health": {
            "get": _operation(
                operation_id="healthCheck",
                tag="Health",
                summary="Health check",
                description=(
                    "Authentication: none.\n\n"
                    "Plain HTTP health check for the load balancer. The body is the text OK. "
                    "This route is separate from the MCP protocol."
                ),
                auth="none",
                responses={
                    "200": {
                        "description": "The process is serving HTTP.",
                        "content": {"text/plain": {"schema": {"type": "string"}, "example": "OK"}},
                    }
                },
            )
        },
        "/api/auth/register": {
            "post": _operation(
                operation_id="createRegistration",
                tag="Auth",
                summary="Request access",
                description=(
                    "Authentication: none.\n\n"
                    "Records a request for someone to be allowed to sign in. "
                    "Submitting this form does not grant access. An admin reviews the queue "
                    "and approves or rejects the registration. The response `id` is the value "
                    "used by the approve and reject routes. Email is stored trimmed and lowercased."
                ),
                auth="none",
                request_body=_json_body(
                    {"$ref": "#/components/schemas/RegistrationRequest"},
                    "Access request. Only email is required.",
                ),
                responses={
                    "200": _json(
                        "The request was stored and is pending review.",
                        {"$ref": "#/components/schemas/RegistrationAccepted"},
                        {
                            "status": "pending",
                            "message": "Request recorded. Admin approval required.",
                            "id": "abc123def456",
                        },
                    ),
                    "400": _error("The body is not JSON, or email is missing."),
                    "500": _error("The request could not be stored."),
                },
            ),
            "get": _operation(
                operation_id="listRegistrations",
                tag="Auth",
                summary="List access requests",
                description=(
                    "Authentication: session cookie, and the caller must be an admin.\n\n"
                    "Returns stored access requests, most recent first. "
                    "A signed-in caller who is not an admin receives 403. "
                    "When no admins are configured, every caller receives 403."
                ),
                auth="session+admin",
                admin=True,
                responses={
                    "200": _json(
                        "The access-request queue.",
                        {"$ref": "#/components/schemas/RegistrationList"},
                    ),
                    "401": _error("The session cookie is missing, expired, or invalid."),
                    "403": _error("The caller is not an admin, or no admins are configured."),
                    "500": _error("The queue could not be read."),
                },
            ),
            "options": _preflight("registerPreflight", "Auth", "Content-Type"),
        },
        "/api/auth/register/{reg_id}/approve": {
            "post": _operation(
                operation_id="approveRegistration",
                tag="Auth",
                summary="Approve an access request",
                description=(
                    "Authentication: session cookie, and the caller must be an admin.\n\n"
                    "Marks the registration approved and adds that email to the live sign-in allow-list. "
                    "No request body."
                ),
                auth="session+admin",
                admin=True,
                parameters=[reg_id],
                responses={
                    "200": _json(
                        "The registration is approved.",
                        {"$ref": "#/components/schemas/RegistrationDecision"},
                    ),
                    "401": _error("The session cookie is missing, expired, or invalid."),
                    "403": _error("The caller is not an admin, or no admins are configured."),
                    "404": _error("No registration has this id."),
                    "500": _error("The registration could not be updated."),
                },
            ),
            "options": _preflight("approvePreflight", "Auth", "Content-Type"),
        },
        "/api/auth/register/{reg_id}/reject": {
            "post": _operation(
                operation_id="rejectRegistration",
                tag="Auth",
                summary="Reject an access request",
                description=(
                    "Authentication: session cookie, and the caller must be an admin.\n\n"
                    "Marks the registration rejected. Does not change the sign-in allow-list. "
                    "No request body."
                ),
                auth="session+admin",
                admin=True,
                parameters=[reg_id],
                responses={
                    "200": _json(
                        "The registration is rejected.",
                        {"$ref": "#/components/schemas/RegistrationDecision"},
                    ),
                    "401": _error("The session cookie is missing, expired, or invalid."),
                    "403": _error("The caller is not an admin, or no admins are configured."),
                    "404": _error("No registration has this id."),
                    "500": _error("The registration could not be updated."),
                },
            ),
            "options": _preflight("rejectPreflight", "Auth", "Content-Type"),
        },
        "/api/auth/google": {
            "post": _operation(
                operation_id="googleLogin",
                tag="Auth",
                summary="Sign in with Google",
                description=(
                    "Authentication: none. The body carries a Google ID token, which the server verifies. "
                    "This route does not accept the session cookie as a credential.\n\n"
                    "On success the JSON field `token` is the literal string `session-cookie`. "
                    "The session itself is an HttpOnly cookie (`Secure`, `SameSite=None`, `Path=/`, 7-day lifetime). "
                    "The cookie value is not returned in the body and is not included in this document. "
                    "A verified Google account is rejected with 403 when a sign-in allow-list is configured "
                    "and the account is not on it. When that allow-list is empty, any verified Google account is accepted."
                ),
                auth="none",
                request_body=_json_body(
                    {"$ref": "#/components/schemas/GoogleLoginRequest"},
                    "Google ID token from the sign-in client. Do not store a token in this document.",
                ),
                responses={
                    "200": {
                        "description": "Sign-in succeeded. The session cookie is set on the response.",
                        "headers": {
                            "Set-Cookie": {
                                "description": (
                                    "Sets the HttpOnly session cookie. The cookie value is not shown in this document."
                                ),
                                "schema": {"type": "string"},
                            }
                        },
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/GoogleLoginResponse"},
                                "example": {
                                    "token": "session-cookie",
                                    "user": {
                                        "name": "Example Fellow",
                                        "email": "person@example.com",
                                        "picture": "",
                                        "provider": "google",
                                        "role": "intelligence_fellow",
                                        "isAdmin": False,
                                    },
                                },
                            }
                        },
                    },
                    "400": _error("The body is not JSON, or credential is missing."),
                    "401": _error("The Google token is invalid, or the Google account email is not verified."),
                    "403": _error("The Google account is verified but is not on the sign-in allow-list."),
                },
            ),
            "options": _preflight("googleLoginPreflight", "Auth", "Content-Type"),
        },
        "/api/auth/session": {
            "get": _operation(
                operation_id="getSession",
                tag="Auth",
                summary="Read the current session",
                description=(
                    "Authentication: session cookie.\n\n"
                    "Returns the signed-in user represented by the session cookie. "
                    "`isAdmin` is true when that user is an admin."
                ),
                auth="session",
                responses={
                    "200": _json("The signed-in user.", {"$ref": "#/components/schemas/SessionResponse"}),
                    "401": _error("The session cookie is missing, expired, or invalid."),
                },
            ),
            "options": _preflight("sessionPreflight", "Auth", "Content-Type"),
        },
        "/api/auth/logout": {
            "post": _operation(
                operation_id="logout",
                tag="Auth",
                summary="Sign out",
                description=(
                    "Authentication: none.\n\n"
                    "Clears the session cookie. A missing cookie still succeeds. No request body."
                ),
                auth="none",
                responses={
                    "200": _json(
                        "The session cookie is cleared.",
                        {"$ref": "#/components/schemas/LogoutResponse"},
                        {"ok": True},
                    )
                },
            ),
            "options": _preflight("logoutPreflight", "Auth", "Content-Type"),
        },
        "/api/deploy": {
            "post": _operation(
                operation_id="deployApp",
                tag="Deploy",
                summary="Deploy an application",
                description=(
                    "Authentication: session cookie or deploy key. Either one is enough. "
                    "The deploy key is sent in the `X-Deploy-Key` header. The key value is not part of this document.\n\n"
                    "Starts a deploy. `python` and `java` provision an ECS Express pipeline. "
                    "`react` provisions Amplify. This is the REST form of the `deploy_app` MCP tool. "
                    "The tool itself is not this path; call it through the MCP endpoint."
                ),
                auth="session-or-deploy-key",
                request_body=_json_body(
                    {"$ref": "#/components/schemas/DeployRequest"},
                    "Application to deploy.",
                ),
                responses={
                    "200": _json("The deploy was started, or the pipeline was already up to date.", {"$ref": "#/components/schemas/DeployResult"}),
                    "400": _error("The body is not JSON, a required field is missing, or project_type is unsupported."),
                    "401": _error("The caller has neither a valid session cookie nor a valid deploy key."),
                    "500": _json(
                        "The deploy failed after authentication. The error string describes the failure and is not a sample secret.",
                        {"$ref": "#/components/schemas/DeployFailure"},
                    ),
                },
            ),
            "options": _preflight("deployPreflight", "Deploy", "Content-Type, X-Deploy-Key"),
        },
        "/api/deploy/status": {
            "get": _operation(
                operation_id="deployStatus",
                tag="Deploy",
                summary="Read deploy status",
                description=(
                    "Authentication: session cookie or deploy key. Either one is enough. "
                    "The deploy key is sent in the `X-Deploy-Key` header. The key value is not part of this document.\n\n"
                    "Reports progress for an application previously started with the deploy route or the "
                    "`deploy_app` MCP tool. `repo_name` and `project_type` are required query parameters. "
                    "`github_repo` is optional and, when present for a python or java app, adds the latest workflow run. "
                    "This is the REST form of the `deploy_app_status` MCP tool, not the tool itself."
                ),
                auth="session-or-deploy-key",
                parameters=[
                    _query_param("repo_name", "Short application name used when the deploy was started.", required=True),
                    _query_param(
                        "project_type",
                        "python, java, or react.",
                        required=True,
                        schema={"type": "string", "enum": ["python", "java", "react"]},
                    ),
                    _query_param(
                        "github_repo",
                        "Repository URL. When set for a python or java app, the response can include the latest workflow run.",
                        required=False,
                    ),
                ],
                responses={
                    "200": _json("Current deploy status. The shape depends on project_type.", {"$ref": "#/components/schemas/DeployStatus"}),
                    "400": _error("repo_name or project_type is missing."),
                    "401": _error("The caller has neither a valid session cookie nor a valid deploy key."),
                },
            ),
            "options": _preflight("deployStatusPreflight", "Deploy", "Content-Type, X-Deploy-Key"),
        },
        "/docs": {
            "get": _operation(
                operation_id="swaggerUi",
                tag="Documentation",
                summary="Swagger UI",
                description=(
                    "Authentication: none.\n\n"
                    "HTML page with Swagger UI for this API, an HTTP route index, and a section that lists "
                    "MCP tools. MCP tools are marked as MCP tools rather than REST endpoints. "
                    "The page does not embed secret values, cookie values, keys, or environment values."
                ),
                auth="none",
                responses={
                    "200": {
                        "description": "Swagger UI HTML.",
                        "content": {"text/html": {"schema": {"type": "string"}}},
                    }
                },
            )
        },
        "/openapi.json": {
            "get": _operation(
                operation_id="openApiDocument",
                tag="Documentation",
                summary="OpenAPI document",
                description=(
                    "Authentication: none.\n\n"
                    "This OpenAPI document. It lists every HTTP route and, in `x-mcp-tools`, every MCP tool. "
                    "It does not contain secret values, cookie values, keys, or environment values."
                ),
                auth="none",
                responses={
                    "200": {
                        "description": "The OpenAPI document.",
                        "content": {"application/json": {"schema": {"type": "object"}}},
                    }
                },
            )
        },
        mcp_path: _mcp_path_item(mcp_path, tools, session_header),
    }


def _mcp_path_item(mcp_path: str, tools: list[dict], session_header: dict) -> dict:
    catalog = _tools_markdown(mcp_path, tools)
    return {
        "post": _operation(
            operation_id="mcpPost",
            tag="MCP",
            summary="MCP streamable HTTP messages",
            description=(
                "Authentication: none. This endpoint does not use the session cookie, the admin check, or the deploy key.\n\n"
                "Model Context Protocol streamable HTTP endpoint, not a REST collection. "
                "The body is a JSON-RPC 2.0 message. Call a tool with method `tools/call`. "
                f"`Content-Type` must be `application/json`. `Accept` must include both `application/json` and `text/event-stream`. "
                "The server responds with JSON or a `text/event-stream` body.\n\n"
                "The tools below are MCP tools, not separate REST paths.\n\n"
                f"{catalog}"
            ),
            auth="mcp",
            parameters=[session_header],
            request_body=_json_body(
                {"$ref": "#/components/schemas/JsonRpcMessage"},
                "One JSON-RPC 2.0 message.",
            ),
            responses={
                "200": {
                    "description": "JSON-RPC response, either application/json or a text/event-stream body.",
                    "content": {
                        "application/json": {"schema": {"type": "object"}},
                        "text/event-stream": {"schema": {"type": "string"}},
                    },
                },
                "202": {"description": "The message was a notification or a response and was accepted."},
                "400": {
                    "description": (
                        "The body is not valid JSON or not a valid JSON-RPC message, "
                        "or a required mcp-session-id header is missing."
                    )
                },
                "404": {"description": "The MCP session id is unknown, expired, or the session was terminated."},
                "406": {"description": "Accept does not include the media types this endpoint requires."},
                "415": {"description": "Content-Type is not application/json."},
                "500": {"description": "The MCP transport failed while handling the message."},
            },
        ),
        "get": _operation(
            operation_id="mcpGet",
            tag="MCP",
            summary="MCP server-to-client stream",
            description=(
                "Authentication: none. This is the MCP server-to-client stream, not a REST resource, "
                "and it does not use the session cookie, the admin check, or the deploy key.\n\n"
                f"`Accept` must include `text/event-stream`. One open stream is allowed per session. "
                "Optional header `Last-Event-ID` resumes a stream."
            ),
            auth="mcp",
            parameters=[
                session_header,
                _header_param(
                    "Last-Event-ID",
                    "When present, the server replays events after this id.",
                    required=False,
                ),
            ],
            responses={
                "200": {
                    "description": "Server-sent event stream.",
                    "content": {"text/event-stream": {"schema": {"type": "string"}}},
                },
                "406": {"description": "Accept does not include text/event-stream."},
                "409": {"description": "This session already has an open event stream."},
            },
        ),
        "delete": _operation(
            operation_id="mcpDelete",
            tag="MCP",
            summary="End an MCP session",
            description=(
                "Authentication: none. This ends an MCP session. It is not a REST resource and does not use "
                "the session cookie, the admin check, or the deploy key.\n\n"
                "Send the session's `mcp-session-id` header. After the session ends, further requests for it return 404."
            ),
            auth="mcp",
            parameters=[session_header],
            responses={
                "200": {"description": "The MCP session was ended."},
                "400": {"description": "The server has a session and the request did not send mcp-session-id."},
                "404": {"description": "The session id is unknown or already ended."},
                "405": {"description": "This transport has no session to terminate."},
            },
        ),
    }


def _components() -> dict:
    registration = {
        "type": "object",
        "description": "One stored access request.",
        "properties": {
            "id": {"type": "string"},
            "name": {"type": "string"},
            "email": {"type": "string"},
            "phone": {"type": "string"},
            "requestedAt": {"type": "string", "description": "Timestamp supplied by the client, or the time the server stored the request."},
            "status": {"type": "string", "enum": ["pending", "approved", "rejected"]},
        },
        "additionalProperties": True,
    }
    user = {
        "type": "object",
        "required": ["name", "email", "picture", "provider", "role", "isAdmin"],
        "properties": {
            "name": {"type": "string"},
            "email": {"type": "string"},
            "picture": {"type": "string"},
            "provider": {"type": "string", "enum": ["google"]},
            "role": {"type": "string", "enum": ["intelligence_fellow"]},
            "isAdmin": {"type": "boolean", "description": "True when the signed-in user is an admin."},
        },
    }
    return {
        "securitySchemes": {
            _SESSION: {
                "type": "apiKey",
                "in": "cookie",
                "name": "vinverse_session",
                "description": (
                    "HttpOnly session cookie issued by POST /api/auth/google. "
                    "Send the cookie the server set for this browser. "
                    "No cookie value, signing secret, or example token is included in this document."
                ),
            },
            _DEPLOY_KEY: {
                "type": "apiKey",
                "in": "header",
                "name": "X-Deploy-Key",
                "description": (
                    "Deploy key for server-to-server calls to the deploy routes. "
                    "A valid session cookie is accepted instead. "
                    "The key itself is not included in this document."
                ),
            },
        },
        "schemas": {
            "ErrorDetail": {
                "type": "object",
                "required": ["detail"],
                "properties": {"detail": {"type": "string"}},
            },
            "RegistrationRequest": {
                "type": "object",
                "required": ["email"],
                "properties": {
                    "name": {"type": "string"},
                    "email": {"type": "string"},
                    "phone": {"type": "string"},
                    "requestedAt": {"type": "string", "description": "Optional client timestamp. The server fills one in when it is omitted."},
                },
            },
            "RegistrationAccepted": {
                "type": "object",
                "required": ["status", "message", "id"],
                "properties": {
                    "status": {"type": "string", "enum": ["pending"]},
                    "message": {"type": "string"},
                    "id": {"type": "string", "description": "Registration id to pass to approve or reject."},
                },
            },
            "Registration": registration,
            "RegistrationList": {
                "type": "object",
                "required": ["registrations"],
                "properties": {
                    "registrations": {"type": "array", "items": {"$ref": "#/components/schemas/Registration"}},
                },
            },
            "RegistrationDecision": {
                "type": "object",
                "required": ["status", "registration"],
                "properties": {
                    "status": {"type": "string", "enum": ["approved", "rejected"]},
                    "registration": {"$ref": "#/components/schemas/Registration"},
                },
            },
            "GoogleLoginRequest": {
                "type": "object",
                "required": ["credential"],
                "properties": {
                    "credential": {
                        "type": "string",
                        "description": "Google ID token from the sign-in client. Send the caller's own token; this document has no sample token.",
                    }
                },
            },
            "FellowUser": user,
            "GoogleLoginResponse": {
                "type": "object",
                "required": ["token", "user"],
                "properties": {
                    "token": {
                        "type": "string",
                        "enum": ["session-cookie"],
                        "description": "Literal marker. The session is the cookie, not this field.",
                    },
                    "user": {"$ref": "#/components/schemas/FellowUser"},
                },
            },
            "SessionResponse": {
                "type": "object",
                "required": ["user"],
                "properties": {"user": {"$ref": "#/components/schemas/FellowUser"}},
            },
            "LogoutResponse": {
                "type": "object",
                "required": ["ok"],
                "properties": {"ok": {"type": "boolean"}},
            },
            "DeployRequest": {
                "type": "object",
                "required": ["repo_name", "project_type", "github_repo"],
                "properties": {
                    "repo_name": {"type": "string", "description": "Short application name, for example vinverse_quant."},
                    "project_type": {"type": "string", "enum": ["python", "java", "react"]},
                    "github_repo": {"type": "string", "description": "Repository URL, for example https://github.com/example/app."},
                    "branch": {"type": "string", "description": "Branch the pipeline tracks. Defaults to main when omitted."},
                    "container_port": {
                        "type": "integer",
                        "nullable": True,
                        "description": "Port inside the container. Defaults by project type for python and java. Ignored for react.",
                    },
                    "health_check_path": {
                        "type": "string",
                        "description": "Load-balancer health path for python and java. Defaults to /. Ignored for react.",
                    },
                },
            },
            "DeployResult": {
                "type": "object",
                "description": "Deploy result. Python and java responses include pipeline fields. React responses include Amplify fields.",
                "properties": {
                    "status": {"type": "string", "description": "triggered or unchanged."},
                    "github_repo_created": {"type": "boolean"},
                    "ecr_repo_uri": {"type": "string"},
                    "service_name": {"type": "string"},
                    "workflow_runs_url": {"type": "string"},
                    "note": {"type": "string"},
                    "amplify_app_id": {"type": "string"},
                    "job_id": {"type": "string"},
                    "pipeline_console_url": {"type": "string"},
                    "url": {"type": "string"},
                },
                "additionalProperties": True,
            },
            "DeployFailure": {
                "type": "object",
                "required": ["repo_name", "status", "error"],
                "properties": {
                    "repo_name": {"type": "string"},
                    "status": {"type": "string", "enum": ["error"]},
                    "error": {"type": "string"},
                },
            },
            "DeployStatus": {
                "type": "object",
                "description": "Status payload. Which fields are present depends on project_type and how far the deploy has progressed.",
                "properties": {
                    "repo_name": {"type": "string"},
                    "service_name": {"type": "string"},
                    "workflow_status": {"type": "string"},
                    "workflow_conclusion": {"type": "string", "nullable": True},
                    "workflow_run_url": {"type": "string"},
                    "endpoint": {"type": "string", "nullable": True},
                    "dns_instructions": {"type": "string"},
                    "job_status": {"type": "string"},
                    "url": {"type": "string"},
                    "error": {"type": "string"},
                },
                "additionalProperties": True,
            },
            "JsonRpcMessage": {
                "type": "object",
                "description": "A JSON-RPC 2.0 message. Tool calls use method tools/call. This is the MCP protocol, not a REST body for a tool path.",
                "required": ["jsonrpc"],
                "properties": {
                    "jsonrpc": {"type": "string", "enum": ["2.0"]},
                    "id": {"description": "Request id. Omitted for notifications."},
                    "method": {"type": "string", "description": "For example initialize, tools/list, or tools/call."},
                    "params": {"type": "object"},
                },
                "example": {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "get_project_state", "arguments": {"project_id": "example-project"}},
                },
            },
        },
    }


def _operation(
    *,
    operation_id: str,
    tag: str,
    summary: str,
    description: str,
    auth: str,
    responses: dict,
    parameters: list | None = None,
    request_body: dict | None = None,
    admin: bool = False,
) -> dict:
    security = {
        "none": [],
        "mcp": [],
        "session": [{_SESSION: []}],
        "session+admin": [{_SESSION: []}],
        "session-or-deploy-key": [{_SESSION: []}, {_DEPLOY_KEY: []}],
    }[auth]
    operation: dict[str, Any] = {
        "operationId": operation_id,
        "tags": [tag],
        "summary": summary,
        "description": description,
        "security": security,
        "x-auth": auth,
        "responses": responses,
    }
    if admin:
        operation["x-admin-required"] = True
    if parameters:
        operation["parameters"] = parameters
    if request_body:
        operation["requestBody"] = request_body
    return operation


def _preflight(operation_id: str, tag: str, allow_headers: str) -> dict:
    return _operation(
        operation_id=operation_id,
        tag=tag,
        summary="CORS preflight",
        description=(
            "Authentication: none.\n\n"
            "Browser CORS preflight for this path. No session cookie, admin check, or deploy key is required. "
            "Access-Control-Allow-Origin is returned only when the request Origin is on the server allow-list. "
            "That allow-list is not part of this document."
        ),
        auth="none",
        responses={
            "204": {
                "description": "Preflight accepted. No response body.",
                "headers": {
                    "Access-Control-Allow-Methods": {
                        "schema": {"type": "string"},
                        "description": "GET, POST, OPTIONS",
                    },
                    "Access-Control-Allow-Headers": {
                        "schema": {"type": "string"},
                        "description": allow_headers,
                    },
                    "Access-Control-Allow-Origin": {
                        "schema": {"type": "string"},
                        "description": "Present only for an allowed Origin.",
                    },
                    "Access-Control-Allow-Credentials": {
                        "schema": {"type": "string"},
                        "description": "true when the Origin is allowed.",
                    },
                    "Vary": {"schema": {"type": "string"}, "description": "Origin"},
                },
            }
        },
    )


def _json(description: str, schema: dict, example: Any = None) -> dict:
    media: dict[str, Any] = {"schema": schema}
    if example is not None:
        media["example"] = example
    return {"description": description, "content": {"application/json": media}}


def _error(description: str) -> dict:
    return _json(description, {"$ref": "#/components/schemas/ErrorDetail"})


def _json_body(schema: dict, description: str, required: bool = True) -> dict:
    return {
        "required": required,
        "description": description,
        "content": {"application/json": {"schema": schema}},
    }


def _path_param(name: str, description: str) -> dict:
    return {
        "name": name,
        "in": "path",
        "required": True,
        "schema": {"type": "string"},
        "description": description,
    }


def _query_param(name: str, description: str, *, required: bool, schema: dict | None = None) -> dict:
    return {
        "name": name,
        "in": "query",
        "required": required,
        "schema": schema or {"type": "string"},
        "description": description,
    }


def _header_param(name: str, description: str, *, required: bool) -> dict:
    return {
        "name": name,
        "in": "header",
        "required": required,
        "schema": {"type": "string"},
        "description": description,
    }


def _mcp_tools(mcp) -> list[dict]:
    tools = []
    for tool in mcp._tool_manager.list_tools():
        input_schema = _jsonable(tool.parameters)
        output_schema = _jsonable(tool.output_schema) if tool.output_schema is not None else None
        tools.append(
            {
                "name": tool.name,
                "kind": "mcp-tool",
                "protocol": "Model Context Protocol",
                "endpoint": mcp.settings.streamable_http_path,
                "invocation": (
                    "JSON-RPC tools/call on POST "
                    f"{mcp.settings.streamable_http_path}. Not a REST endpoint."
                ),
                "description": textwrap.dedent(tool.description or "").strip(),
                "input_schema": input_schema,
                "parameters": _flatten_params(input_schema),
                "output_schema": output_schema,
            }
        )
    return tools


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _flatten_params(schema: dict | None) -> list[dict]:
    if not schema:
        return []
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    params = []
    for name, prop in properties.items():
        if not isinstance(prop, dict):
            prop = {}
        item: dict[str, Any] = {
            "name": name,
            "type": _type_label(prop),
            "required": name in required,
        }
        if prop.get("description"):
            item["description"] = prop["description"]
        if "default" in prop:
            item["default"] = prop["default"]
        params.append(item)
    return params


def _type_label(prop: dict) -> str:
    if not isinstance(prop, dict):
        return "any"
    if "type" in prop:
        kind = prop["type"]
        if kind == "array":
            items = prop.get("items") or {}
            return f"array of {_type_label(items) if isinstance(items, dict) else 'any'}"
        if isinstance(kind, list):
            return " or ".join(str(part) for part in kind)
        return str(kind)
    if "anyOf" in prop:
        return " or ".join(_type_label(part) for part in prop["anyOf"])
    if "enum" in prop:
        return "enum(" + ", ".join(str(item) for item in prop["enum"]) + ")"
    if "$ref" in prop:
        return str(prop["$ref"])
    return "any"


def _tools_markdown(mcp_path: str, tools: list[dict]) -> str:
    lines = [
        f"MCP tools (not REST endpoints), invoked via POST {mcp_path}:",
        "",
    ]
    if not tools:
        lines.append("No MCP tools are registered.")
        return "\n".join(lines)
    for tool in tools:
        lines.append(f"### {tool['name']}")
        lines.append("")
        lines.append(tool["description"] or "No description.")
        lines.append("")
        lines.append("Parameters:")
        lines.append("")
        if not tool["parameters"]:
            lines.append("- none")
        else:
            for param in tool["parameters"]:
                requirement = "required" if param["required"] else "optional"
                detail = f" — {param['description']}" if param.get("description") else ""
                default = f", default `{_default_text(param['default'])}`" if "default" in param else ""
                lines.append(f"- `{param['name']}` ({param['type']}, {requirement}{default}){detail}")
        lines.append("")
    return "\n".join(lines)


def _iter_operations(spec: dict):
    for path, item in spec.get("paths", {}).items():
        for method, operation in item.items():
            if method.startswith("x-") or method not in _HTTP_METHODS:
                continue
            yield method.upper(), path, operation


def _mcp_path(spec: dict) -> str:
    return spec.get("x-mcp-endpoint") or "/mcp"


def _tool_card(tool: dict) -> str:
    if tool["parameters"]:
        items = []
        for param in tool["parameters"]:
            requirement = "required" if param["required"] else "optional"
            default = f", default {_default_text(param['default'])}" if "default" in param else ""
            description = f" — {_escape(param['description'])}" if param.get("description") else ""
            items.append(
                f"<li><code>{_escape(param['name'])}</code> ({_escape(param['type'])}, {_escape(requirement)}{_escape(default)}){description}</li>"
            )
        params = "<ul>" + "".join(items) + "</ul>"
    else:
        params = "<p>No parameters.</p>"
    description = tool["description"] or "No description."
    return (
        '<article class="tool">'
        f"<h3><code>{_escape(tool['name'])}</code></h3>"
        '<p><span class="badge">MCP tool</span> '
        f"Call with JSON-RPC <code>tools/call</code> on <code>POST {_escape(tool['endpoint'])}</code>. Not a REST endpoint.</p>"
        f"<pre>{_escape(description)}</pre>"
        f"<p>Parameters:</p>{params}"
        "</article>"
    )


def _route_row(method: str, path: str, operation: dict) -> str:
    auth = _AUTH_LABELS.get(operation.get("x-auth", ""), operation.get("x-auth", ""))
    return (
        "<tr>"
        f"<td><code>{_escape(method)}</code></td>"
        f"<td><code>{_escape(path)}</code></td>"
        f"<td>{_escape(operation.get('summary', ''))}</td>"
        f"<td>{_escape(auth)}</td>"
        "</tr>"
    )


def _default_text(value: Any) -> str:
    if value is None:
        return "null"
    return str(value)


def _escape(value: Any) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
