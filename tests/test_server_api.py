from fastapi.testclient import TestClient

from backend.server import app

client = TestClient(app)


def test_health_and_favicon():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    fg = client.get("/favicon.ico")
    assert fg.status_code == 200
    assert "image/svg+xml" in fg.headers.get("content-type", "")

    fh = client.head("/favicon.ico")
    assert fh.status_code == 200


def test_projects_and_media_head_range():
    rp = client.get("/api/projects")
    assert rp.status_code == 200
    items = rp.json()
    ids = [item["projectId"] for item in items]
    assert "anh-chi-la-nguoi-thay-the" in ids

    ah = client.head("/api/projects/anh-chi-la-nguoi-thay-the/audio")
    assert ah.status_code == 200
    assert "audio/wav" in ah.headers.get("content-type", "")

    ar = client.get("/api/projects/anh-chi-la-nguoi-thay-the/audio", headers={"Range": "bytes=0-1023"})
    assert ar.status_code == 206
    assert len(ar.content) == 1024

    vh = client.head("/api/projects/anh-chi-la-nguoi-thay-the/video")
    assert vh.status_code == 200
    assert "video/mp4" in vh.headers.get("content-type", "")
