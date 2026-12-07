"""Auth microservice: user signup/login, issues JWT tokens consumed by other services."""
import datetime as dt
import os
import time

import jwt
from flask import Flask, jsonify, request
from flask_sqlalchemy import SQLAlchemy
from prometheus_flask_exporter import PrometheusMetrics
from sqlalchemy.exc import OperationalError
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///auth.db"),
        JWT_SECRET=os.getenv("JWT_SECRET", "dev-secret-change-me"),
        JWT_TTL_MIN=int(os.getenv("JWT_TTL_MIN", "60")),
    )
    if config:
        app.config.update(config)
    db.init_app(app)
    if not app.config.get("TESTING"):
        PrometheusMetrics(app, group_by="endpoint")

    with app.app_context():
        for attempt in range(30):  # wait for the database (e.g. Postgres pod still starting)
            try:
                db.create_all()
                break
            except OperationalError:
                if attempt == 29:
                    raise
                time.sleep(2)

    @app.get("/healthz")
    def health():
        return {"status": "ok", "service": "auth"}

    @app.post("/auth/signup")
    def signup():
        data = request.get_json(silent=True) or {}
        email, pwd = data.get("email", "").strip().lower(), data.get("password", "")
        if "@" not in email or len(pwd) < 8:
            return jsonify(error="valid email and password (8+ chars) required"), 400
        if User.query.filter_by(email=email).first():
            return jsonify(error="user already exists"), 409
        db.session.add(User(email=email, password_hash=generate_password_hash(pwd)))
        db.session.commit()
        return jsonify(message="created"), 201

    @app.post("/auth/login")
    def login():
        data = request.get_json(silent=True) or {}
        user = User.query.filter_by(email=data.get("email", "").lower()).first()
        if not user or not check_password_hash(user.password_hash, data.get("password", "")):
            return jsonify(error="invalid credentials"), 401
        exp = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=app.config["JWT_TTL_MIN"])
        token = jwt.encode({"sub": str(user.id), "email": user.email, "exp": exp},
                           app.config["JWT_SECRET"], algorithm="HS256")
        return jsonify(access_token=token, token_type="Bearer")

    return app


app = None  # gunicorn uses "app:create_app()"

if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5001)
