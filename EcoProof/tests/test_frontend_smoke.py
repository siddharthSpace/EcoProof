"""Smoke coverage for EcoProof's public frontend and access gates."""

from __future__ import annotations

import unittest

from app import create_app


class FrontendSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.client = cls.app.test_client()

    def test_public_pages_render(self) -> None:
        pages = {
            "/": "EcoProof",
            "/login": "Sign In",
            "/verify/ECP-2026-0001": "Public Partner Verification",
        }
        for path, expected_text in pages.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(expected_text, response.get_data(as_text=True))

    def test_protected_pages_redirect_to_login(self) -> None:
        for path in ("/dashboard", "/requests", "/batches"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/login", response.headers["Location"])

    def test_qr_endpoint_returns_png(self) -> None:
        response = self.client.get("/verify/ECP-2026-0001/qr.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/png")


if __name__ == "__main__":
    unittest.main()
