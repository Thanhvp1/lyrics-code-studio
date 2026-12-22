import zipfile

from fastapi.testclient import TestClient

from backend.packager import FULL_FILENAME, SOURCE_FILENAME
from backend.server import RELEASES_DIR, app

client = TestClient(app)

EXPECTED_PROJECTS = (
    "khuc-hat-mung-sinh-nhat",
    "nhu-mot-nguoi-rung",
    "my-nguyet-quang-remix",
    "khong-cam-xuc-diep-khuc",
    "anh-chi-la-nguoi-thay-the",
)


def test_source_and_full_zip_integrity_and_portability():
    src_zip = RELEASES_DIR / SOURCE_FILENAME
    full_zip = RELEASES_DIR / FULL_FILENAME
    assert src_zip.exists(), "Run `./lcs package` before running packager tests"
    assert full_zip.exists(), "Run `./lcs package` before running packager tests"

    with zipfile.ZipFile(src_zip, "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        for req in (
            "lyrics-code-studio/setup.sh",
            "lyrics-code-studio/setup.bat",
            "lyrics-code-studio/lcs",
            "lyrics-code-studio/lcs.bat",
            "lyrics-code-studio/run_studio.sh",
            "lyrics-code-studio/run_studio.bat",
            "lyrics-code-studio/CHAY_NGAY_WINDOWS.bat",
            "lyrics-code-studio/TAI_MODEL_OFFLINE.bat",
            "lyrics-code-studio/KIEM_TRA_HE_THONG.bat",
            "lyrics-code-studio/CHAY_NGAY_MAC.command",
            "lyrics-code-studio/requirements.txt",
            "lyrics-code-studio/Dockerfile",
            "lyrics-code-studio/docker-compose.yml",
            "lyrics-code-studio/README.md",
            "lyrics-code-studio/HUONG_DAN_CHAY_LOCAL.md",
            "lyrics-code-studio/frontend/dist/index.html",
            "lyrics-code-studio/backend/server.py",
            "lyrics-code-studio/backend/runtime_env.py",
        ):
            assert req in names, f"Missing {req} in source zip"

        # Ensure heavy/ephemeral/machine-specific dirs are never bundled
        for bad in (".venv/", "node_modules/", ".cache/", ".remotion-bundle/", "__pycache__/", "runtime/"):
            assert not any(bad in n for n in names), f"Unexpected {bad} inside source zip"

        # Verify CRLF line endings for .bat, LF + 0755 for POSIX launchers, and zero hardcoded VM paths
        for info in zf.infolist():
            if info.is_dir():
                continue
            raw = zf.read(info.filename)
            if info.filename.endswith(".bat"):
                assert b"\r\n" in raw, f"Missing CRLF in {info.filename}"
                stripped = raw.replace(b"\r\n", b"")
                assert b"\n" not in stripped and b"\r" not in stripped, f"Mixed line endings in {info.filename}"
            elif info.filename.endswith((".sh", ".command")) or info.filename.endswith("/lcs"):
                assert b"\r" not in raw, f"Unexpected CR in POSIX script {info.filename}"
                mode = (info.external_attr >> 16) & 0o777
                assert mode & 0o111, f"POSIX script {info.filename} missing executable bit (mode={oct(mode)})"

            if info.filename.endswith((".py", ".ts", ".tsx", ".mjs", ".js", ".json", ".md", ".sh", ".bat", ".command", ".yml", ".txt", "Dockerfile")):
                if info.filename.endswith("tests/test_packager.py"):
                    continue
                content = raw.decode("utf-8", errors="ignore")
                assert "/home/" + "antigravity" not in content, f"Hardcoded path in {info.filename}"

    with zipfile.ZipFile(full_zip, "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        for pid in EXPECTED_PROJECTS:
            assert f"lyrics-code-studio/projects/{pid}/project.json" in names, f"Missing project.json for {pid}"
            assert f"lyrics-code-studio/projects/{pid}/master_audio.wav" in names, f"Missing master_audio.wav for {pid}"
            assert f"lyrics-code-studio/projects/{pid}/output.mp4" in names, f"Missing output.mp4 for {pid}"
        assert "lyrics-code-studio/projects/seek2mp4_benchmark_report.json" in names
        assert not any(".venv/" in n or "node_modules/" in n or "runtime/" in n for n in names)


def test_packages_doctor_and_download_endpoints():
    dr = client.get("/api/system/doctor")
    assert dr.status_code == 200
    ddata = dr.json()
    assert ddata["python"]["ok"] is True
    assert ddata["ffmpeg"]["ok"] is True
    assert ddata["projects"]["count"] >= 5

    r = client.get("/api/packages")
    assert r.status_code == 200
    data = r.json()
    assert "source" in data["packages"]
    assert "full" in data["packages"]
    assert data.get("projectsCount", 0) >= 5

    for kind in ("source", "full", "laptop"):
        hr = client.head(f"/api/download/{kind}")
        assert hr.status_code == 200
        assert "application/zip" in hr.headers.get("content-type", "")
        assert int(hr.headers.get("content-length", "0")) > 10000
