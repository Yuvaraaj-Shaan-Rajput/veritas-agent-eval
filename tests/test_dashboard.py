from fastapi.testclient import TestClient
from veritas.api import create_app


def test_dashboard_and_assets(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path / 'dashboard.db'}")) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Veritas" in response.text
        assert 'src="/assets/app.js"' in response.text
        assert 'id="inspector"' in response.text
        assert "script-src 'self'" in response.headers["content-security-policy"]
        assert client.get("/assets/style.css").status_code == 200
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/openapi.json").status_code == 200
        assert client.get("/assets/nonexistent").status_code == 404
