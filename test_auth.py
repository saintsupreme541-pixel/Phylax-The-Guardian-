"""Tests for authentication, session lifecycle, lockout, RBAC, and public routes."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import auth
import database as db
from proxy import app


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "auth-test.db")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "false")
    monkeypatch.delenv("DEMO_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("DEMO_ADMIN_PASSWORD", raising=False)
    db.initialize()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        db.close_connections()


def test_register_and_exclude_password_hash(auth_client):
    res = auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "  Ada   Lovelace ",
            "email": "ADA@Example.COM ",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["token"]
    user = body["user"]
    assert user["email"] == "ada@example.com"
    assert user["full_name"] == "Ada Lovelace"
    assert user["role"] == "engineer"
    assert "password_hash" not in user
    assert "password_hash" not in str(body)


def test_duplicate_email_registration_returns_409(auth_client):
    payload = {
        "full_name": "Grace Hopper",
        "email": "grace@example.com",
        "password": "Password123",
        "confirm_password": "Password123",
    }
    assert auth_client.post("/api/auth/register", json=payload).status_code == 200
    dup = auth_client.post(
        "/api/auth/register",
        json={**payload, "email": "GRACE@EXAMPLE.COM"},
    )
    assert dup.status_code == 409


def test_password_validation_and_mismatch(auth_client):
    weak = auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Test User",
            "email": "weak@example.com",
            "password": "onlyletters",
            "confirm_password": "onlyletters",
        },
    )
    assert weak.status_code == 422

    mismatch = auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Test User",
            "email": "mismatch@example.com",
            "password": "Password123",
            "confirm_password": "Password456",
        },
    )
    assert mismatch.status_code == 422


def test_login_me_and_logout_revocation(auth_client):
    auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Alan Turing",
            "email": "alan@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    login = auth_client.post(
        "/api/auth/login",
        json={"email": "alan@example.com", "password": "Password123"},
    )
    assert login.status_code == 200
    token = login.json()["token"]
    assert "password_hash" not in login.json()["user"]

    me = auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "alan@example.com"

    out = auth_client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert out.status_code == 200

    after_logout = auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert after_logout.status_code == 401


def test_lockout_after_five_consecutive_failures(auth_client):
    auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Lock Test",
            "email": "lock@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    for _ in range(4):
        fail = auth_client.post(
            "/api/auth/login",
            json={"email": "lock@example.com", "password": "WrongPassword9"},
        )
        assert fail.status_code == 401

    locked = auth_client.post(
        "/api/auth/login",
        json={"email": "lock@example.com", "password": "WrongPassword9"},
    )
    assert locked.status_code == 429

    # Even the correct password is rejected while locked out.
    blocked_valid = auth_client.post(
        "/api/auth/login",
        json={"email": "lock@example.com", "password": "Password123"},
    )
    assert blocked_valid.status_code == 429


def test_public_routes_and_role_based_access(auth_client):
    assert auth_client.get("/").status_code == 200
    assert auth_client.get("/health").status_code == 200
    chat = auth_client.post(
        "/v1/chat/completions",
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Hello"}],
            "guardian_input_tokens": 100,
            "guardian_output_tokens": 50,
        },
    )
    assert chat.status_code == 200

    # Protected management endpoints reject unauthenticated requests.
    assert auth_client.put("/api/budgets/Support-Bot", json={"limit_usd": 7.0}).status_code == 401
    assert auth_client.post("/api/reset").status_code == 401

    viewer = auth.register_user(
        full_name="Viewer User",
        email="viewer@example.com",
        password="Password123",
        confirm_password="Password123",
        role="viewer",
    )
    viewer_headers = {"Authorization": f"Bearer {viewer['token']}"}
    assert auth_client.get("/api/metrics", headers=viewer_headers).status_code == 200
    assert auth_client.put("/api/budgets/Support-Bot", json={"limit_usd": 7.0}, headers=viewer_headers).status_code == 403
    assert auth_client.post("/api/reset", headers=viewer_headers).status_code == 403

    engineer = auth.register_user(
        full_name="Engineer User",
        email="eng@example.com",
        password="Password123",
        confirm_password="Password123",
        role="engineer",
    )
    eng_headers = {"Authorization": f"Bearer {engineer['token']}"}
    assert auth_client.put("/api/budgets/Support-Bot", json={"limit_usd": 7.0}, headers=eng_headers).status_code == 200
    assert auth_client.post("/api/reset", headers=eng_headers).status_code == 403

    admin = auth.register_user(
        full_name="Admin User",
        email="admin@example.com",
        password="Password123",
        confirm_password="Password123",
        role="admin",
    )
    admin_headers = {"Authorization": f"Bearer {admin['token']}"}
    assert auth_client.post("/api/reset", headers=admin_headers).status_code == 200
    # Resetting demo telemetry must preserve active user sessions.
    assert auth_client.get("/api/auth/me", headers=admin_headers).status_code == 200


def test_seeded_admin_and_demo_gate(auth_client, monkeypatch):
    monkeypatch.setenv("DEMO_ADMIN_EMAIL", "seeded@example.com")
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "SeededPass123")
    auth.ensure_seeded_admin()
    login = auth_client.post(
        "/api/auth/login",
        json={"email": "seeded@example.com", "password": "SeededPass123"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "admin"

    assert auth_client.post("/api/auth/demo").status_code == 403
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "true")
    demo = auth_client.post("/api/auth/demo")
    assert demo.status_code == 200
    assert demo.json()["user"]["role"] == "engineer"


def test_streamlit_auth_gate_blocks_until_signed_in(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "st-auth.db")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "false")
    monkeypatch.setenv("GUARDIAN_API_URL", "")
    db.initialize()
    try:
        ui = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()
        assert not ui.exception
        assert not any(b.key == "scenario_learning_curve" for b in ui.button)
        assert not any(b.key == "auth_demo_btn" for b in ui.button)

        ui.text_input(key="signup_name").set_value("Streamlit Engineer")
        ui.text_input(key="signup_email").set_value("st-eng@example.com")
        ui.text_input(key="signup_password").set_value("Password123")
        ui.text_input(key="signup_confirm").set_value("Password123")
        next(b for b in ui.button if b.label == "Create Account").click().run()
        assert not ui.exception
        assert any(b.key == "auth_sign_out" for b in ui.button)
    finally:
        db.close_connections()
