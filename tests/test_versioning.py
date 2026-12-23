import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.server import PROJECTS_DIR, app
from backend.versioning import (
    activate_project_version,
    allocate_next_export_path,
    delete_project_version,
    ensure_legacy_v01_registered,
    finalize_export_version,
    list_project_versions,
    resolve_clean_project_id,
)

client = TestClient(app)


def _sample_project(project_id: str, **fx_overrides) -> dict:
    fx = {
        "visualMode": "code3d",
        "cameraMode": "congabuon-gimbal",
        "entranceMode": "congabuon-flow",
        "lyricStageMode": "pure-macro-code",
        "mood": "auto-dynamic",
        "targetFps": 60,
    }
    fx.update(fx_overrides)
    return {
        "projectId": project_id,
        "meta": {
            "title": "Thành Đô (Tuấn Siêu Remix)",
            "artist": "GUrbane",
            "language": "ts",
            "preset": "macro-3d-vscode",
            "aspect": "9:16",
            "fps": fx["targetFps"],
            "durationMs": 12000,
            "audioFile": "master_audio.wav",
            "fxConfig": fx,
        },
        "lines": [
            {
                "lineIndex": 0,
                "kind": "statement",
                "lyricSource": "Thành đô khác xưa nhiều",
                "rawCode": 'thanh.do("khác xưa nhiều");',
                "startMs": 1000,
                "endMs": 3200,
            }
        ],
    }


def test_resolve_clean_project_id_without_random_clock(tmp_path: Path):
    pid1 = resolve_clean_project_id("Thành Đô (Tuấn Siêu Remix)", projects_root=tmp_path, create_new=True)
    assert pid1 == "thanh-do-tuan-sieu-remix"
    (tmp_path / pid1).mkdir()

    pid2 = resolve_clean_project_id("Thành Đô (Tuấn Siêu Remix)", projects_root=tmp_path, create_new=True)
    assert pid2 == "thanh-do-tuan-sieu-remix-p2"
    (tmp_path / pid2).mkdir()

    pid3 = resolve_clean_project_id("Thành Đô (Tuấn Siêu Remix)", projects_root=tmp_path, create_new=True)
    assert pid3 == "thanh-do-tuan-sieu-remix-p3"

    # Generic upload/audio names normalize cleanly
    assert resolve_clean_project_id("upload", projects_root=tmp_path, create_new=True) == "project"
    assert resolve_clean_project_id("My Custom Slug!", explicit_id="Bai Hat #1") == "bai-hat-1"


def test_legacy_backfill_hardlink_and_multi_version_lifecycle(tmp_path: Path):
    pdir = tmp_path / "demo-song"
    pdir.mkdir()
    proj_v1 = _sample_project("demo-song")
    (pdir / "project.json").write_text(json.dumps(proj_v1, ensure_ascii=False), encoding="utf-8")
    (pdir / "output.mp4").write_bytes(b"VIDEO_BYTES_V01")

    manifest = ensure_legacy_v01_registered(pdir)
    assert manifest["activeVersion"] == "v01"
    assert len(manifest["versions"]) == 1
    v01_entry = manifest["versions"][0]
    v01_mp4 = pdir / v01_entry["relPath"]
    assert v01_mp4.is_file()
    assert "__v01__" in v01_entry["filename"]
    assert v01_mp4.read_bytes() == b"VIDEO_BYTES_V01"
    # Hardlink shares exact inode (0 extra disk space) on POSIX/NTFS
    assert os.stat(pdir / "output.mp4").st_ino == os.stat(v01_mp4).st_ino

    # Export v02 with changed lyricStageMode & edited line (auto-diff detects changes)
    proj_v2 = _sample_project("demo-song", lyricStageMode="jizura-karaoke-sweep")
    proj_v2["lines"][0]["rawCode"] = 'thanh.do("em cũng vậy");'
    vid2, vnum2, path2, tag2, diff2 = allocate_next_export_path(pdir, proj_v2, tag=None)
    assert vid2 == "v02" and vnum2 == 2
    assert "karaoke-sweep" in tag2
    assert "lyricStageMode" in diff2
    assert "1 dòng" in diff2
    path2.write_bytes(b"VIDEO_BYTES_V02")
    finalize_export_version(pdir, path2, proj_v2, version_num=vnum2, tag=tag2, diff_summary=diff2, make_active=True)

    # Confirm v01 is completely intact while output.mp4 now points to v02
    assert v01_mp4.read_bytes() == b"VIDEO_BYTES_V01"
    assert (pdir / "output.mp4").read_bytes() == b"VIDEO_BYTES_V02"

    # Export v03 with explicit user tag & note
    proj_v3 = _sample_project("demo-song", lyricStageMode="jizura-karaoke-sweep", mood="glitch-cyber")
    vid3, vnum3, path3, tag3, diff3 = allocate_next_export_path(pdir, proj_v3, tag="TikTok Final!")
    assert vid3 == "v03" and tag3 == "tiktok-final"
    path3.write_bytes(b"VIDEO_BYTES_V03")
    finalize_export_version(
        pdir,
        path3,
        proj_v3,
        version_num=vnum3,
        tag=tag3,
        note="Bản đăng TikTok cuối",
        diff_summary=diff3,
        make_active=True,
    )
    info = list_project_versions(pdir)
    assert info["versionCount"] == 3
    assert info["activeVersion"] == "v03"
    assert [v["versionId"] for v in info["versions"]] == ["v03", "v02", "v01"]
    assert info["versions"][0]["note"] == "Bản đăng TikTok cuối"

    # Activate v01 and restore its snapshot
    act = activate_project_version(pdir, "v01", restore_project_json=True)
    assert act["activeVersion"] == "v01"
    assert (pdir / "output.mp4").read_bytes() == b"VIDEO_BYTES_V01"
    restored = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
    assert restored["meta"]["fxConfig"]["lyricStageMode"] == "pure-macro-code"

    # Delete active v01 -> promotes v03 (latest remaining)
    deleted = delete_project_version(pdir, "v01")
    assert deleted["versionCount"] == 2
    assert deleted["activeVersion"] == "v03"
    assert (pdir / "output.mp4").read_bytes() == b"VIDEO_BYTES_V03"

    # Delete v02 -> only v03 remains; deleting last remaining raises ValueError
    delete_project_version(pdir, "v02")
    with pytest.raises(ValueError):
        delete_project_version(pdir, "v03")


def test_versions_api_endpoints_on_existing_project():
    rp = client.get("/api/projects")
    assert rp.status_code == 200
    items = rp.json()
    target = next((x for x in items if x["hasVideo"]), None)
    assert target is not None
    pid = target["projectId"]
    assert target["versionCount"] >= 1
    assert target["activeVersion"] is not None
    assert target["activeExportFilename"] and target["activeExportFilename"].endswith(".mp4")

    rv = client.get(f"/api/projects/{pid}/versions")
    assert rv.status_code == 200
    vdata = rv.json()
    assert vdata["versionCount"] >= 1
    active_vid = vdata["activeVersion"]
    active_entry = next(v for v in vdata["versions"] if v["versionId"] == active_vid)
    assert active_entry["existsOnDisk"] is True

    # Verify /api/projects/{pid}/video returns versioned download filename
    vh = client.head(f"/api/projects/{pid}/video")
    assert vh.status_code == 200
    cd = vh.headers.get("content-disposition", "")
    assert active_entry["filename"] in cd

    # Verify direct version video endpoint works
    vvh = client.head(f"/api/projects/{pid}/versions/{active_vid}/video")
    assert vvh.status_code == 200
    assert active_entry["filename"] in vvh.headers.get("content-disposition", "")

    # Verify snapshot is portable (no absolute VM paths)
    snap_path = PROJECTS_DIR / pid / active_entry["snapshotPath"]
    assert snap_path.is_file()
    assert "/home/" + "antigravity" not in snap_path.read_text(encoding="utf-8")
