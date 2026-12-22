# Hướng dẫn Chạy Local Trên Laptop — Lyrics Code Studio V3

Tài liệu này giúp bạn tải gói **Lyrics Code Studio V3** về máy tính cá nhân (**Windows 10/11 64-bit**, **macOS M1/M2/M3/M4 & Intel**, **Linux** hoặc **Docker**), giải nén và chạy ngay — **tự động cài đặt những phần còn thiếu mà không cần quyền Admin/sudo**.

---

## 1. Trong gói đầy đủ (`LyricsCodeStudio-V3-Full-Local-Laptop.zip`) có sẵn những gì?

- Toàn bộ mã nguồn Backend FastAPI + Pipeline AI (Demucs `htdemucs` + `faster-whisper` + `stable-ts` + đối chiếu lời `LRCLIB` + `Ellis DP Beat Tracker` + `Code Transpiler` + `FX Director V3`).
- Giao diện Web Studio V3 **đã build sẵn** (`frontend/dist/`) kèm dual-engine **`seek2mp4@0.2.9`** (nhanh gấp **4.7× – 4.8×** Remotion) và fallback `@remotion/renderer`.
- Bộ kiểm định **Anti-Flash QA 2 tầng** (`./lcs verify-video` / `lcs.bat verify-video`) đảm bảo **0 frame nháy text tương lai**.
- **Đầy đủ 5 dự án mẫu đã render sẵn `output.mp4` + `master_audio.wav` + `project.json` + `.lrc/.srt`:**
  1. `khuc-hat-mung-sinh-nhat` — *Khúc Hát Mừng Sinh Nhật* (Phan Đinh Tùng, `60fps`, `seek2mp4`, `0` flashes)
  2. `nhu-mot-nguoi-rung` — *Như Một Người Rưng* (OSAD x Hà An Huy, `60fps`, `seek2mp4`, `0` flashes)
  3. `my-nguyet-quang-remix` — *Mỹ Nguyệt Quang Remix* (PhiLongAura x Yamix Hầu Ca, `30fps`, `seek2mp4`, `0` flashes)
  4. `khong-cam-xuc-diep-khuc` — *Không Cảm Xúc (Điệp Khúc)* (Hồ Quang Hiếu, `30fps`, `seek2mp4`, `0` flashes)
  5. `anh-chi-la-nguoi-thay-the` — *Anh Chỉ Là Người Thay Thế (House Remix)* (`demo gốc`)
- File kết quả benchmark `projects/seek2mp4_benchmark_report.json`.
- Bộ launcher **1-chạm** cho mọi hệ điều hành (`CHAY_NGAY_WINDOWS.bat`, `CHAY_NGAY_MAC.command`, `run_studio.sh`, `setup.bat`, `setup.sh`, `TAI_MODEL_OFFLINE.bat`, `KIEM_TRA_HE_THONG.bat`).

*(Gói **Source nhẹ** `lyrics-code-studio-v2-source.zip` chứa đầy đủ code + UI + metadata 5 dự án nhưng lược bỏ file `.mp4`/`.wav` nặng để tải siêu nhanh.)*

---

## 2. Cấu hình Laptop Khuyến nghị

| Thành phần | Tối thiểu | Khuyến nghị |
| :--- | :--- | :--- |
| **Hệ điều hành** | Windows 10 64-bit / macOS 12+ / Ubuntu 22.04+ | Windows 11 / macOS Apple Silicon (M1–M4) |
| **RAM** | `8 GB` | `16 GB+` (cho `htdemucs` + `faster-whisper large-v3-turbo`) |
| **Dung lượng trống** | `8 GB` | `12 GB+` (gồm `.venv`, `node_modules`, Electron runtime & model AI) |
| **GPU (tùy chọn)** | CPU đa nhân | NVIDIA RTX/GTX (CUDA + NVENC) hoặc Apple Silicon (VideoToolbox) |

---

## 3. Cách Chạy Nhanh Nhất Theo Hệ Điều Hành

### A. Windows 10 / 11 (64-bit) — Bấm đúp 1 chạm
1. Giải nén file `.zip` ra thư mục ngắn, không chứa ký tự đặc biệt (ví dụ: `D:\LyricsCodeStudio`).
2. **Bấm đúp `CHAY_NGAY_WINDOWS.bat`**.
3. Lần đầu chạy (chỉ 1 lần duy nhất), script sẽ **tự động**:
   - Tạo `.venv` Python 3.12 (tự tải `uv` portable vào `runtime\uv\` nếu máy chưa có Python 3.10–3.12, bỏ qua stub Microsoft Store `WindowsApps`).
   - Tự tải **Node.js `v22.14.0` portable** vào `runtime\node\` nếu máy chưa có Node `>= 22.12`.
   - Tự tải **FFmpeg + FFprobe GPL static** vào `runtime\ffmpeg\` nếu máy chưa có FFmpeg.
   - Tự nhận diện **`nvidia-smi`**: có GPU NVIDIA sẽ cài **PyTorch CUDA 12.4** (nhanh hơn 5–8×), không có GPU sẽ cài bản CPU gọn nhẹ.
   - Cài thư viện Frontend, chạy `seek2mp4 setup --apply-gpu-pref`, build UI và pre-warm `.remotion-bundle`.
4. Sau khi xong, **trình duyệt sẽ tự động mở Web Studio** (`http://127.0.0.1:6868` hoặc cổng trống tiếp theo).
5. *(Tùy chọn)* Bấm đúp:
   - **`TAI_MODEL_OFFLINE.bat`** để tải trước trọng số `htdemucs` + `faster-whisper large-v3-turbo` vào `runtime\models\` phục vụ chạy offline.
   - **`KIEM_TRA_HE_THONG.bat`** để kiểm tra Python, Node.js, FFmpeg, GPU, `SEEK2MP4` và model AI.

### B. macOS (Apple Silicon M1–M4 & Intel)
1. Giải nén `.zip` (ví dụ vào `~/LyricsCodeStudio`).
2. Mở Terminal một lần để cấp quyền chạy & gỡ cờ kiểm dịch (quarantine):
   ```bash
   cd ~/LyricsCodeStudio
   chmod +x lcs setup.sh run_studio.sh CHAY_NGAY_MAC.command
   xattr -dr com.apple.quarantine . 2>/dev/null || true
   ```
3. **Bấm đúp `CHAY_NGAY_MAC.command`** trong Finder (hoặc chạy `./run_studio.sh` trong Terminal).
4. Lần đầu chạy sẽ tự chuẩn bị `.venv`, Node.js `v22.14.0` (nếu thiếu), FFmpeg (qua Homebrew nếu có), `seek2mp4` và tự mở trình duyệt.

### C. Linux (Ubuntu / Debian / Arch / Fedora)
```bash
unzip LyricsCodeStudio-V3-Full-Local-Laptop.zip
cd lyrics-code-studio
chmod +x lcs setup.sh run_studio.sh CHAY_NGAY_MAC.command
./setup.sh
./run_studio.sh
```
*(Nếu dùng `seek2mp4` trên Linux tối giản bị thiếu thư viện Chromium, chạy: `sudo apt-get install -y libnss3 libgtk-3-0t64 libgbm1 libasound2t64 libxkbcommon0 libdrm2`.)*

### D. Docker (Không cần cài gì trên máy ngoài Docker Desktop)
```bash
unzip LyricsCodeStudio-V3-Full-Local-Laptop.zip
cd lyrics-code-studio
docker compose up --build
```
Mở trình duyệt tại `http://127.0.0.1:6868`.

---

## 4. Tăng tốc GPU & Chạy Offline 100%

- **Tách vocal (`Demucs`) & Nhận diện lời (`faster-whisper`):** Tự động dùng **CUDA (`float16`)** nếu laptop có card NVIDIA và CUDA DLL đầy đủ; nếu thiếu sẽ tự fallback mượt sang **CPU (`int8`, 4 luồng)**.
- **Xuất MP4 (`SEEK2MP4`):**
  - Windows có NVIDIA: tự bật `NVENC` phần cứng + `--apply-gpu-pref` (đẩy Chromium Electron sang GPU rời).
  - macOS Apple Silicon: tận dụng phần cứng VideoToolbox / GPU compositor.
  - Máy không có GPU rời: dùng `libx264` + `wasm-simd`, vẫn nhanh gấp ~4.7× so với Remotion cũ.
- **Tải trước Model AI Offline:**
  ```bash
  # Windows
  TAI_MODEL_OFFLINE.bat
  # macOS / Linux
  ./lcs preload-models --whisper-model large-v3-turbo
  ```
  Model sẽ lưu cố định tại `runtime/models/` (`HF_HOME` & `TORCH_HOME`) và được tự động nhận diện mỗi lần chạy.

---

## 5. Các Lệnh CLI Thường Dùng

*(Trên Windows thay `./lcs` bằng `lcs.bat`.)*

```bash
# Kiểm tra toàn bộ môi trường & GPU trên laptop
./lcs doctor

# Dựng video trọn gói từ link TikTok/YouTube/SoundCloud hoặc file MP3/MP4 local
./lcs build "https://soundcloud.com/..." --preset macro-3d-vscode --fps 60 --renderer seek2mp4 --workers 4

# Cắt riêng đoạn điệp khúc
./lcs build "bai_hat.mp3" --trim-start 62 --trim-duration 35 --mood pop-kinetic --fps 60

# Render lại dự án có sẵn sang preset / hiệu ứng mới
./lcs render projects/khuc-hat-mung-sinh-nhat --fps 60 --renderer seek2mp4 --subframes 2 --out output_blur.mp4

# Kiểm định chống nháy text 2 tầng (bắt cả 1-frame flash ẩn!)
./lcs verify-video projects/khuc-hat-mung-sinh-nhat

# Xuất 1 khung hình PNG kiểm tra
./lcs still projects/khuc-hat-mung-sinh-nhat --time 3.9 --out check.png

# Tự động đóng gói lại file .zip chia sẻ
./lcs package --out-dir releases
```

---

## 6. Xử lý Sự cố Thường gặp

| Tình huống | Cách khắc phục |
| :--- | :--- |
| Windows báo `ExecutionPolicy` khi tải tự động | Chạy `setup.bat` trực tiếp (đã kèm `-ExecutionPolicy Bypass` sẵn). |
| Cổng `6868` đang bị ứng dụng khác chiếm | `CHAY_NGAY_WINDOWS.bat`, `CHAY_NGAY_MAC.command` và `run_studio.sh` đã bật `--auto-port` để tự nhảy sang `6869`, `6870`... |
| Tải link YouTube báo lỗi ở một số IP | Dùng link **SoundCloud** / **TikTok** hoặc tải file `.mp3`/`.mp4` rồi kéo thả trực tiếp vào Web Studio. |
| Muốn xuất nhanh không cần Demucs tách nhạc | Thêm cờ `--fast-no-sep` khi chạy `./lcs analyze` hoặc `./lcs build`. |
| Lỗi hiển thị `seek2mp4` sau khi chuyển máy | Chạy lại `npx --prefix frontend seek2mp4 setup` (hoặc dùng nút chuyển sang **Remotion** ngay trên giao diện). |
| Kiểm tra tổng thể cấu hình máy | Bấm đúp `KIEM_TRA_HE_THONG.bat` hoặc chạy `./lcs doctor`. |
