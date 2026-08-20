from fastapi.testclient import TestClient

from gigachat_openai_proxy.app import create_app
from gigachat_openai_proxy.settings import Settings


def test_health_does_not_need_gigachat() -> None:
    settings = Settings.model_validate(
        {
            "GIGACHAT_CREDENTIALS": "dGVzdA==",
            "HOST": "127.0.0.1",
            "PORT": 8080,
        }
    )
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

        unauthorized = client.get("/v1/models")
        assert unauthorized.status_code == 401
