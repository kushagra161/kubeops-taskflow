"""Task microservice: CRUD on tasks, protected by JWT issued by auth-service."""
import functools
import os
import time

import jwt
from flask import Flask, g, jsonify, request
from flask_sqlalchemy import SQLAlchemy
from prometheus_flask_exporter import PrometheusMetrics
from sqlalchemy.exc import OperationalError, SQLAlchemyError

db = SQLAlchemy()
VALID_STATUS = {"todo", "in_progress", "done"}


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.String(64), index=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(20), default="todo")

    def to_dict(self):
        return {"id": self.id, "title": self.title, "status": self.status}


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///tasks.db"),
        JWT_SECRET=os.getenv("JWT_SECRET", "dev-secret-change-me"),
    )
    if config:
        app.config.update(config)
    db.init_app(app)
    metrics = None if app.config.get("TESTING") else PrometheusMetrics(app, group_by="endpoint")
    if metrics:
        metrics.info("task_service_info", "Task service", version=os.getenv("APP_VERSION", "dev"))

    with app.app_context():
        for attempt in range(30):  # wait for the database (e.g. Postgres pod still starting)
            try:
                db.create_all()
                break
            except OperationalError:
                if attempt == 29:
                    raise
                time.sleep(2)

    def auth_required(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                return jsonify(error="missing token"), 401
            try:
                claims = jwt.decode(header[7:], app.config["JWT_SECRET"], algorithms=["HS256"])
            except jwt.PyJWTError:
                return jsonify(error="invalid or expired token"), 401
            g.user_id = claims["sub"]
            return fn(*args, **kwargs)
        return wrapper

    @app.get("/healthz")
    def health():
        return {"status": "ok", "service": "tasks"}

    @app.get("/readyz")
    def ready():
        try:
            db.session.execute(db.text("SELECT 1"))
            return {"ready": True}
        except SQLAlchemyError:  # pragma: no cover
            return {"ready": False}, 503

    @app.get("/tasks")
    @auth_required
    def list_tasks():
        q = Task.query.filter_by(owner_id=g.user_id)
        if s := request.args.get("status"):
            q = q.filter_by(status=s)
        return jsonify([t.to_dict() for t in q.order_by(Task.id).all()])

    @app.post("/tasks")
    @auth_required
    def create_task():
        data = request.get_json(silent=True) or {}
        title = (data.get("title") or "").strip()
        if not title:
            return jsonify(error="title required"), 400
        t = Task(owner_id=g.user_id, title=title[:200])
        db.session.add(t)
        db.session.commit()
        return jsonify(t.to_dict()), 201

    @app.patch("/tasks/<int:task_id>")
    @auth_required
    def update_task(task_id):
        t = Task.query.filter_by(id=task_id, owner_id=g.user_id).first_or_404()
        data = request.get_json(silent=True) or {}
        if "status" in data:
            if data["status"] not in VALID_STATUS:
                return jsonify(error=f"status must be one of {sorted(VALID_STATUS)}"), 400
            t.status = data["status"]
        if data.get("title"):
            t.title = data["title"][:200]
        db.session.commit()
        return jsonify(t.to_dict())

    @app.delete("/tasks/<int:task_id>")
    @auth_required
    def delete_task(task_id):
        t = Task.query.filter_by(id=task_id, owner_id=g.user_id).first_or_404()
        db.session.delete(t)
        db.session.commit()
        return "", 204

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5002)
