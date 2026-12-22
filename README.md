# Lyrics Code Studio V3 (`SEEK2MP4` + Anti-Flash QA)

Công cụ tự động biến **link nhạc / video** (TikTok, SoundCloud, YouTube, v.v.) hoặc **file âm thanh / video local** thành video **Lyrics Code 3D Macro IDE (`1080×1920 @ 60fps`)** đúng nhịp trống, chuẩn chính tả tiếng Việt (Unicode **NFC**), **0 frame nháy text tương lai**, và xuất siêu tốc bằng engine **`seek2mp4@0.2.9`** (nhanh gấp **4.7× – 4.8×** `@remotion/renderer`).

> **Hướng dẫn chạy chi tiết trên Laptop cá nhân (Windows / macOS / Linux / Docker):** xem [`HUONG_DAN_CHAY_LOCAL.md`](HUONG_DAN_CHAY_LOCAL.md).

---

## 1. Chạy Nhanh 1-Chạm (Auto-Bootstrap — Không Cần Cài Thủ Công)

- **Windows 10/11 (64-bit):** Giải nén file `.zip` rồi **bấm đúp `CHAY_NGAY_WINDOWS.bat`**.
  - Lần đầu chạy tự động chuẩn bị `.venv` Python 3.12 (qua `uv` portable nếu thiếu), Node.js `v22.14.0` portable, FFmpeg static, PyTorch CUDA/CPU, `seek2mp4`, và tự mở trình duyệt.
  - Hỗ trợ thêm: `TAI_MODEL_OFFLINE.bat` (cache model AI offline) và `KIEM_TRA_HE_THONG.bat` (kiểm tra hệ thống & GPU).
- **macOS (Apple Silicon / Intel):** Cấp quyền (`chmod +x lcs setup.sh run_studio.sh CHAY_NGAY_MAC.command`) rồi **bấm đúp `CHAY_NGAY_MAC.command`**.
- **Linux:**
  ```bash
  chmod +x lcs setup.sh run_studio.sh CHAY_NGAY_MAC.command
  ./setup.sh && ./run_studio.sh
  ```
- **Docker:**
  ```bash
  docker compose up --build
  ```

---

## 2. Web Studio V3 & 5 Dự Án Mẫu Đã Xác Minh

Trong gói đầy đủ (**`LyricsCodeStudio-V3-Full-Local-Laptop.zip`**) gồm sẵn 5 dự án kèm MP4 + WAV + `.lrc`/`.srt`:
1. `khuc-hat-mung-sinh-nhat` — **Khúc Hát Mừng Sinh Nhật** (Phan Đinh Tùng, `60fps`, `seek2mp4`, `0` flashes)
2. `nhu-mot-nguoi-rung` — **Như Một Người Rưng** (OSAD x Hà An Huy, `60fps`, `seek2mp4`, `0` flashes)
3. `my-nguyet-quang-remix` — **Mỹ Nguyệt Quang Remix** (PhiLongAura x Yamix Hầu Ca, `30fps`, `seek2mp4`, `0` flashes)
4. `khong-cam-xuc-diep-khuc` — **Không Cảm Xúc (Điệp Khúc)** (Hồ Quang Hiếu, `30fps`, `seek2mp4`, `0` flashes)
5. `anh-chi-la-nguoi-thay-the` — **Anh Chỉ Là Người Thay Thế (House Remix)** (`demo gốc`)

---

## 3. Lệnh CLI Chính (`./lcs` hoặc `lcs.bat`)

```bash
# Kiểm tra môi trường, FFmpeg, GPU, SEEK2MP4 & model offline
./lcs doctor

# Tải trước model AI (htdemucs + faster-whisper large-v3-turbo) vào runtime/models/
./lcs preload-models --whisper-model large-v3-turbo

# Chạy trọn gói từ URL / file nhạc -> tách vocal -> đối chiếu lời -> căn nhịp -> xuất MP4 60fps
./lcs build "https://soundcloud.com/..." --preset macro-3d-vscode --fps 60 --renderer seek2mp4 --workers 4

# Render lại dự án có sẵn (có thể bật shutter motion blur 2x)
./lcs render projects/khuc-hat-mung-sinh-nhat --fps 60 --renderer seek2mp4 --subframes 2

# Kiểm định chống nháy text 2 tầng (Toán học timeline + Quét pixel 100% H.264 stream)
./lcs verify-video projects/khuc-hat-mung-sinh-nhat

# Xuất 1 ảnh PNG kiểm tra
./lcs still projects/khuc-hat-mung-sinh-nhat --time 3.9 --out frame.png

# Khởi động Web Studio (tự chọn cổng trống & mở trình duyệt)
./lcs studio --host 127.0.0.1 --port 6868 --auto-port --open-browser

# Đóng gói lại bộ source (.zip) và full bundle (.zip) vào thư mục releases/
./lcs package --out-dir releases
```

---

## 4. Kiến Trúc & Các Module Chính

| Thành phần | Vai trò |
| :--- | :--- |
| `backend/runtime_env.py` | Tự cấu hình UTF-8, dò `runtime/` binaries, `seek2mp4` state đa nền tảng & `doctor` |
| `backend/pipeline/ingest.py` | Tải media đa nền tảng (`yt-dlp`), cắt đoạn & chuẩn hóa `48kHz WAV` |
| `backend/pipeline/separate.py` | Tách stem `vocals.wav` / `no_vocals.wav` bằng Demucs `htdemucs` (auto CUDA / CPU) |
| `backend/pipeline/lyrics_verifier.py` | `faster-whisper` (auto CUDA `float16` / CPU `int8`), đối chiếu `LRCLIB` & chuẩn hóa NFC |
| `backend/pipeline/align_and_beat.py` | Forced alignment (`stable-ts`), vocal onset snap & Multiband Ellis DP Beat Tracker |
| `backend/transpiler/code_transpiler.py` | Biên dịch lời sang AST TypeScript/Python kèm timestamp từng ký tự |
| `backend/transpiler/fx_director.py` | Auto-Director V3, 6 Mood Omakase, quy tắc `Unify` & điểm nổ `kime` |
| `backend/qa/video_flash_detector.py` | Kiểm định Anti-Flash 2 tầng (Layer 1 đơn điệu + Layer 2 quét morphological MP4) |
| `backend/packager.py` | Đóng gói `source.zip` & `full-bundle.zip` portable (CRLF `.bat`, LF+`0755` `.sh`/`.command`, SHA256) |
| `frontend/scripts/render.mjs` | Dual-engine renderer (`seek2mp4` mặc định + fallback `@remotion/renderer` + Edge/Chrome) |

---

## 5. Kiểm thử

```bash
.venv/bin/python -m pytest tests -v
npm --prefix frontend run typecheck && npm --prefix frontend run build
```
