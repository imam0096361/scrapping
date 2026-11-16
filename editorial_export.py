"""Versioned, cache-only news evidence scoped to the Editorial Desk."""
import hmac
import os

from flask import Blueprint, jsonify, request


def editorial_blueprint(snapshot):
    routes = Blueprint("editorial_export", __name__)

    @routes.get("/api/internal/editorial/v1/news")
    def editorial_news():
        token = os.getenv("EDITORIAL_NEWS_READ_TOKEN", "").strip()
        if len(token) < 32:
            return jsonify(error="Unavailable"), 503
        provided = request.headers.get("Authorization", "")
        if not hmac.compare_digest(provided.encode(), f"Bearer {token}".encode()):
            return jsonify(error="Unauthorized"), 401
        response = jsonify(snapshot())
        response.headers["Cache-Control"] = "no-store"
        return response

    return routes
