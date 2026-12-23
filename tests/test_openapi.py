"""The OpenAPI document must list every HTTP route this service exposes."""

import os

os.environ.setdefault("GOOGLE_CLIENT_ID", "test-google-client-id-do-not-leak")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-do-not-leak")

import json
import unittest

from starlette.applications import Starlette
from starlette.testclient import TestClient

import server
from openapi_docs import documented_operations, iter_application_http_routes

# Starlette adds HEAD for every GET. Those aliases share the GET operation
# and are intentionally not separate OpenAPI operations.
REQUIRED_ROUTES = {
    ("GET", "/health"),
    ("POST", "/api/auth/register"),
    ("GET", "/api/auth/register"),
    ("OPTIONS", "/api/auth/register"),
    ("POST", "/api/auth/register/{reg_id}/approve"),
    ("OPTIONS", "/api/auth/register/{reg_id}/approve"),
    ("POST", "/api/auth/register/{reg_id}/reject"),
    ("OPTIONS", "/api/auth/register/{reg_id}/reject"),
    ("POST", "/api/auth/google"),
    ("OPTIONS", "/api/auth/google"),
    ("GET", "/api/auth/session"),
    ("OPTIONS", "/api/auth/session"),
    ("POST", "/api/auth/logout"),
    ("OPTIONS", "/api/auth/logout"),
    ("POST", "/api/deploy"),
    ("OPTIONS", "/api/deploy"),
    ("GET", "/api/deploy/status"),
    ("OPTIONS", "/api/deploy/status"),
    ("GET", "/docs"),
    ("GET", "/openapi.json"),
    ("GET", "/mcp"),
    ("POST", "/mcp"),
    ("DELETE", "/mcp"),
}

REQUIRED_TOOLS = {
    "get_project_state",
    "list_project_documents",
    "get_document",
    "list_project_members",
    "deploy_app",
    "deploy_app_status",
}

SECRET_ENV_KEYS = (
    "GOOGLE_CLIENT_ID",
    "SESSION_SECRET",
    "INTERNAL_API_KEY",
    "GITHUB_TOKEN",
    "DEPLOY_API_KEY",
    "ALLOWED_EMAILS",
    "ADMIN_EMAILS",
)


def _assert_secrets_absent(blob: str) -> None:
    for key in SECRET_ENV_KEYS:
        value = os.environ.get(key) or ""
        if len(value) >= 8 and value in blob:
            raise AssertionError(f"{key} value appeared in the published API document")
    for marker in ("dev-internal-key-change-me", "github_pat_", "BEGIN PRIVATE KEY"):
        if marker in blob:
            raise AssertionError(f"secret-like marker {marker!r} appeared in the published API document")


class OpenApiCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = None
        cls.page = None
        cls.client = TestClient(Starlette(routes=list(server.mcp._custom_starlette_routes)))
        openapi = cls.client.get("/openapi.json")
        docs = cls.client.get("/docs")
        cls.openapi_response = openapi
        cls.docs_response = docs
        cls.spec = openapi.json()
        cls.page = docs.text

    def test_docs_routes_are_public(self):
        self.assertEqual(self.openapi_response.status_code, 200)
        self.assertIn("application/json", self.openapi_response.headers["content-type"])
        self.assertEqual(self.docs_response.status_code, 200)
        self.assertIn("text/html", self.docs_response.headers["content-type"])

    def test_registered_routes_match_the_known_surface(self):
        self.assertEqual(server.mcp.settings.streamable_http_path, "/mcp")
        self.assertEqual(set(iter_application_http_routes(server.mcp)), REQUIRED_ROUTES)

    def test_openapi_includes_every_http_route(self):
        self.assertEqual(self.spec["x-undocumented-routes"], [])
        self.assertEqual(documented_operations(self.spec), REQUIRED_ROUTES)

    def test_every_operation_documents_auth_and_responses(self):
        for method, path, operation in _operations(self.spec):
            self.assertTrue(operation.get("summary"), f"{method} {path} missing summary")
            description = operation.get("description") or ""
            self.assertIn("Authentication:", description, f"{method} {path} missing auth description")
            self.assertTrue(operation.get("responses"), f"{method} {path} missing responses")
            self.assertIn(operation.get("x-auth"), {
                "none",
                "session",
                "session+admin",
                "session-or-deploy-key",
                "mcp",
            })
            self.assertIsInstance(operation.get("security"), list)

        expectations = {
            ("GET", "/health"): "none",
            ("POST", "/api/auth/register"): "none",
            ("GET", "/api/auth/register"): "session+admin",
            ("OPTIONS", "/api/auth/register"): "none",
            ("POST", "/api/auth/register/{reg_id}/approve"): "session+admin",
            ("POST", "/api/auth/register/{reg_id}/reject"): "session+admin",
            ("POST", "/api/auth/google"): "none",
            ("GET", "/api/auth/session"): "session",
            ("POST", "/api/auth/logout"): "none",
            ("POST", "/api/deploy"): "session-or-deploy-key",
            ("GET", "/api/deploy/status"): "session-or-deploy-key",
            ("OPTIONS", "/api/deploy"): "none",
            ("OPTIONS", "/api/deploy/status"): "none",
            ("GET", "/docs"): "none",
            ("GET", "/openapi.json"): "none",
            ("POST", "/mcp"): "mcp",
            ("GET", "/mcp"): "mcp",
            ("DELETE", "/mcp"): "mcp",
        }
        operations = {(method, path): operation for method, path, operation in _operations(self.spec)}
        for key, auth in expectations.items():
            self.assertEqual(operations[key]["x-auth"], auth, key)
            if auth == "session+admin":
                self.assertTrue(operations[key].get("x-admin-required"), key)
                self.assertEqual(operations[key]["security"], [{"sessionCookie": []}])
            elif auth == "session":
                self.assertEqual(operations[key]["security"], [{"sessionCookie": []}])
            elif auth == "session-or-deploy-key":
                self.assertEqual(
                    operations[key]["security"],
                    [{"sessionCookie": []}, {"deployKey": []}],
                )
            else:
                self.assertEqual(operations[key]["security"], [])

        self.assertIn("requestBody", operations[("POST", "/api/auth/register")])
        self.assertIn("requestBody", operations[("POST", "/api/auth/google")])
        self.assertIn("requestBody", operations[("POST", "/api/deploy")])
        self.assertIn("requestBody", operations[("POST", "/mcp")])
        self.assertNotIn("requestBody", operations[("POST", "/api/auth/logout")])
        self.assertNotIn("requestBody", operations[("POST", "/api/auth/register/{reg_id}/approve")])
        approve_params = {param["name"] for param in operations[("POST", "/api/auth/register/{reg_id}/approve")]["parameters"]}
        self.assertIn("reg_id", approve_params)
        status_params = {param["name"]: param["required"] for param in operations[("GET", "/api/deploy/status")]["parameters"]}
        self.assertTrue(status_params["repo_name"])
        self.assertTrue(status_params["project_type"])
        self.assertFalse(status_params["github_repo"])

    def test_mcp_tools_are_documented_as_tools_not_rest_paths(self):
        registered = {tool.name for tool in server.mcp._tool_manager.list_tools()}
        documented = {tool["name"]: tool for tool in self.spec["x-mcp-tools"]}
        self.assertEqual(set(documented), registered)
        self.assertTrue(REQUIRED_TOOLS <= set(documented))
        self.assertEqual(self.spec["x-mcp-endpoint"], "/mcp")

        rest_paths = set(self.spec["paths"])
        for name, tool in documented.items():
            self.assertEqual(tool["kind"], "mcp-tool")
            self.assertEqual(tool["endpoint"], "/mcp")
            self.assertIn("Not a REST endpoint", tool["invocation"])
            self.assertTrue(tool["description"])
            self.assertNotIn(f"/{name}", rest_paths)
            self.assertIn(name, self.spec["info"]["description"])
            self.assertIn(name, self.spec["paths"]["/mcp"]["post"]["description"])
            self.assertIn(name, self.page)
            self.assertIn("input_schema", tool)

        self.assertIn("Not REST endpoints", self.page)
        self.assertIn("POST /mcp", self.page)
        by_name = documented
        self.assertIn("project_id", _param_names(by_name["get_project_state"]))
        self.assertIn("project_id", _param_names(by_name["list_project_documents"]))
        self.assertIn("document_id", _param_names(by_name["get_document"]))
        self.assertIn("project_id", _param_names(by_name["list_project_members"]))
        deploy_params = _param_names(by_name["deploy_app"])
        self.assertTrue({"repo_name", "project_type", "github_repo", "branch", "container_port", "health_check_path"} <= deploy_params)
        status_params = _param_names(by_name["deploy_app_status"])
        self.assertTrue({"repo_name", "project_type", "github_repo"} <= status_params)

    def test_document_does_not_publish_secrets(self):
        blob = json.dumps(self.spec) + self.page
        _assert_secrets_absent(blob)
        for name in ("SESSION_SECRET", "INTERNAL_API_KEY", "DEPLOY_API_KEY", "GOOGLE_CLIENT_ID", "GITHUB_TOKEN", "ADMIN_EMAILS", "ALLOWED_EMAILS"):
            self.assertNotIn(name, blob)

    def test_existing_route_behavior_is_unchanged(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.text, "OK")

        session = self.client.get("/api/auth/session")
        self.assertEqual(session.status_code, 401)
        self.assertEqual(session.json()["detail"], "Not authenticated")

        invalid = self.client.post("/api/auth/register", content=b"not-json", headers={"content-type": "application/json"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["detail"], "Invalid request body")

        missing_email = self.client.post("/api/auth/register", json={"name": "Example"})
        self.assertEqual(missing_email.status_code, 400)
        self.assertEqual(missing_email.json()["detail"], "Email is required")

        preflight = self.client.options("/api/auth/logout")
        self.assertEqual(preflight.status_code, 204)
        self.assertIn("Content-Type", preflight.headers["access-control-allow-headers"])

        deploy_preflight = self.client.options("/api/deploy")
        self.assertEqual(deploy_preflight.status_code, 204)
        self.assertIn("X-Deploy-Key", deploy_preflight.headers["access-control-allow-headers"])

        deploy = self.client.post(
            "/api/deploy",
            json={
                "repo_name": "example",
                "project_type": "python",
                "github_repo": "https://github.com/example/example",
            },
        )
        self.assertEqual(deploy.status_code, 401)

        status = self.client.get("/api/deploy/status", params={"repo_name": "example", "project_type": "python"})
        self.assertEqual(status.status_code, 401)

        approve = self.client.post("/api/auth/register/example/approve")
        self.assertEqual(approve.status_code, 401)

    def test_streamable_app_mounts_docs_beside_existing_routes(self):
        # The production server builds this app inside mcp.run(transport="streamable-http").
        # Session manager startup can run once per FastMCP instance, so this test is the only caller.
        app = server.mcp.streamable_http_app()
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").text, "OK")
            spec = client.get("/openapi.json")
            self.assertEqual(spec.status_code, 200)
            self.assertEqual(documented_operations(spec.json()), REQUIRED_ROUTES)
            self.assertEqual(client.get("/docs").status_code, 200)
            self.assertEqual(client.get("/api/auth/session").status_code, 401)


def _operations(spec):
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method.startswith("x-"):
                continue
            yield method.upper(), path, operation


def _param_names(tool: dict) -> set[str]:
    return {param["name"] for param in tool["parameters"]}


if __name__ == "__main__":
    unittest.main()
