"""Verify public test-token access is off in production and account auth works."""
import os
import socket
import subprocess
import sys
import time
import unittest

import httpx


class ProductionAuthTests(unittest.TestCase):
    def test_eval_token_is_disabled_and_accounts_work(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base_url = "http://127.0.0.1:" + str(port)
        child_env = {
            **os.environ,
            "DB": ":memory:",
            "EVAL_TOKEN_ENABLED": "false",
            "IGNORE_HOURS": "1",
            "LLM_BASE_URL": "",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
        }
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(port)],
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(timeout=5) as client:
                for _ in range(50):
                    try:
                        if client.get(base_url + "/healthz").status_code == 200:
                            break
                    except httpx.HTTPError:
                        time.sleep(0.2)
                else:
                    self.fail("Temporary server did not start.")

                profile = {"diet": "veg", "city": "Pune", "allergens": []}
                self.assertEqual(
                    client.post(base_url + "/api/eval/token", json=profile).status_code,
                    404,
                )
                blocked_host = client.get(
                    base_url + "/mcp",
                    headers={"Host": "attacker.example"},
                )
                self.assertEqual(blocked_host.status_code, 421)
                blocked_origin = client.get(
                    base_url + "/mcp",
                    headers={"Origin": "https://attacker.example"},
                )
                self.assertEqual(blocked_origin.status_code, 403)
                signup = client.post(base_url + "/api/signup", json={
                    "email": "test@example.test",
                    "password": "test-password-123",
                    "profile": profile,
                })
                self.assertEqual(signup.status_code, 200)
                token = signup.json()["token"]
                headers = {"Authorization": "Bearer " + token}
                self.assertEqual(client.get(base_url + "/api/cart", headers=headers).status_code, 200)
                self.assertEqual(client.get(base_url + "/api/cart").status_code, 401)
                self.assertEqual(client.get(base_url + "/api/profile", headers=headers).json()["city"], "Pune")
                updated = client.put(base_url + "/api/profile", headers=headers, json={
                    **profile, "budget": 900, "address": "Test address", "allergens": ["peanuts"],
                })
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(updated.json()["budget"], 900)
                self.assertEqual(updated.json()["address"], "Test address")
                self.assertEqual(client.put(base_url + "/api/profile", headers=headers, json={
                    **profile, "lat": 12.9,
                }).status_code, 400)
                self.assertEqual(client.post(base_url + "/api/login", json={
                    "email": "test@example.test",
                    "password": "wrong-password",
                }).status_code, 400)
                login = client.post(base_url + "/api/login", json={
                    "email": "test@example.test",
                    "password": "test-password-123",
                })
                self.assertEqual(login.status_code, 200)
                renewed_headers = {"Authorization": "Bearer " + login.json()["token"]}
                self.assertEqual(client.get(base_url + "/api/cart", headers=headers).status_code, 401)
                self.assertEqual(client.delete(base_url + "/api/session", headers=renewed_headers).status_code, 200)
                self.assertEqual(client.get(base_url + "/api/cart", headers=renewed_headers).status_code, 401)
                self.assertEqual(client.post(base_url + "/api/login", json={
                    "email": "test@example.test",
                    "password": "test-password-123",
                }).status_code, 200)
                other = client.post(base_url + "/api/signup", json={
                    "email": "other@example.test",
                    "password": "other-password-123",
                    "profile": {"diet": "jain", "city": "Chennai", "allergens": []},
                })
                self.assertEqual(other.status_code, 200)
                other_headers = {"Authorization": "Bearer " + other.json()["token"]}
                self.assertEqual(client.get(base_url + "/api/profile", headers=other_headers).json()["city"], "Chennai")
                self.assertEqual(client.get(base_url + "/api/orders", headers=other_headers).json(), [])
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    unittest.main()
