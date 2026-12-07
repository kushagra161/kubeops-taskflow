import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "services"
CFG = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "JWT_SECRET": "test-secret-that-is-at-least-32-bytes-long"}


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / name / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def clients():
    auth = load("auth-service").create_app(CFG).test_client()
    tasks = load("task-service").create_app(CFG).test_client()
    return auth, tasks


def token(auth, email="a@b.com"):
    auth.post("/auth/signup", json={"email": email, "password": "password123"})
    return auth.post("/auth/login", json={"email": email, "password": "password123"}).json["access_token"]


def test_signup_validation_and_duplicates(clients):
    auth, _ = clients
    assert auth.post("/auth/signup", json={"email": "bad", "password": "x"}).status_code == 400
    assert auth.post("/auth/signup", json={"email": "u@x.com", "password": "password123"}).status_code == 201
    assert auth.post("/auth/signup", json={"email": "u@x.com", "password": "password123"}).status_code == 409
    assert auth.post("/auth/login", json={"email": "u@x.com", "password": "wrong"}).status_code == 401


def test_task_crud_with_jwt_from_auth_service(clients):
    auth, tasks = clients
    h = {"Authorization": f"Bearer {token(auth)}"}
    assert tasks.get("/tasks").status_code == 401
    t = tasks.post("/tasks", json={"title": "Deploy to EKS"}, headers=h).json
    assert tasks.patch(f"/tasks/{t['id']}", json={"status": "done"}, headers=h).json["status"] == "done"
    assert tasks.patch(f"/tasks/{t['id']}", json={"status": "nope"}, headers=h).status_code == 400
    assert len(tasks.get("/tasks?status=done", headers=h).json) == 1
    assert tasks.delete(f"/tasks/{t['id']}", headers=h).status_code == 204


def test_users_cannot_see_each_others_tasks(clients):
    auth, tasks = clients
    h1 = {"Authorization": f"Bearer {token(auth, 'one@x.com')}"}
    h2 = {"Authorization": f"Bearer {token(auth, 'two@x.com')}"}
    t = tasks.post("/tasks", json={"title": "private"}, headers=h1).json
    assert tasks.get("/tasks", headers=h2).json == []
    assert tasks.delete(f"/tasks/{t['id']}", headers=h2).status_code == 404


def test_health_endpoints(clients):
    auth, tasks = clients
    assert auth.get("/healthz").json["status"] == "ok"
    assert tasks.get("/readyz").json["ready"] is True
