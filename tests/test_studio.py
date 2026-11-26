import unittest
from fastapi.testclient import TestClient

from app.main import STUDIO_ENV, app


class TestAssessorStudio(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_auth_and_isolated_projects(self):
        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        r = self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        self.assertEqual(r.status_code, 200)
        p = self.client.get("/api/projects")
        self.assertEqual(p.status_code, 200)
        self.assertIn("Projetos-Esposa", p.json()["workspace"])
        t = self.client.get("/api/telemetry")
        self.assertEqual(t.status_code, 200)
        self.assertIn("oauth", t.json())


if __name__ == "__main__":
    unittest.main()
