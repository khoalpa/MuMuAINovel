# MuMuAINovel 1.5.9 — bản thử nghiệm đa ngôn ngữ

Fork từ [xiamuceer-j/MuMuAINovel](https://github.com/xiamuceer-j/MuMuAINovel), commit gốc `4bc17f57b790a3fd3340d88945d704ed035b9a00`. Giấy phép GPL-3.0 giữ nguyên.

## Cài trên Windows 11 (PowerShell 5.1)

Cài Git và bật WSL 2. Cài Docker Desktop với Linux containers, mở Docker Desktop và chờ engine hoạt động. Script có thể cài Docker Desktop qua winget nếu chưa có, nhưng cần mở ứng dụng, khởi động lại máy nếu được yêu cầu rồi chạy lại.

```powershell
cd D:\project
git clone --branch vietnamese-v1.5.9 https://github.com/khoalpa/MuMuAINovel.git
cd MuMuAINovel
powershell -NoProfile -File .\scripts\install-windows.ps1
```

Nếu có NVIDIA GPU tương thích WSL 2, thêm `-Gpu` vào script. Nếu chưa muốn chờ AI dịch toàn bộ danh mục, thêm `-SkipCatalogTranslation`. Mặc định chạy Ollama trong container CPU, tải Qwen3 8B; dùng `-Model qwen3:4b` với máy ít RAM. Lần đầu cần Internet để tải Docker images, LLM, npm/Python dependencies và embedding ONNX. Dịch danh mục có thể mất nhiều giờ trên CPU; tiến độ được lưu sau mỗi batch. Nếu bản dịch không đạt kiểm tra placeholder, chạy lại để tiếp tục. Không gửi truyện người dùng đến dịch vụ dịch.

Truy cập http://localhost:8000 ; tài khoản và mật khẩu được tạo ngẫu nhiên trong `.env`. Không commit `.env`. PostgreSQL và Ollama không ánh xạ cổng ra máy chủ; ứng dụng chỉ lắng nghe cục bộ. Docker volumes lưu data PostgreSQL, ChromaDB và mô hình Ollama. Không dùng `docker compose down -v` nếu cần giữ dữ liệu.

Đã chuẩn bị đầy đủ lần đầu thì chạy:
```powershell
powershell -NoProfile -File .\scripts\install-windows.ps1 -Offline
```

## Việt hóa

Bộ chọn ngôn ngữ ở góc dưới phải; mặc định vi-VN, hỗ trợ en-US và zh-CN. Đổi ngôn ngữ tải lại trang, lưu thiết lập cục bộ. Ant Design và Day.js đổi locale. Plugin build chỉ dịch text JSX, một số thuộc tính giao diện và thông báo tĩnh; không dịch trường dữ liệu, khóa API hoặc nội dung truyện động. Chữ chưa có bản dịch quay về bản gốc.

Danh mục nguồn: `frontend/src/i18n/source.json`. Seed VI/EN được soạn thủ công; trình dịch Ollama bổ sung bản dịch còn thiếu, kiểm tra giữ placeholder và từ chối kết quả còn chữ Hán. Hoàn thành danh mục **không đồng nghĩa kiểm định toàn bộ giao diện**: cần rà soát thủ công UI, các lỗi backend/SSE, dữ liệu mặc định, văn bản động và kiểm thử ngữ cảnh. Bản thử nghiệm này chưa có bản dịch con người đầy đủ cho cả 2.170 chuỗi, chưa nghiệm thu offline/Windows. Không thay đổi prompt gốc hoặc schema sinh truyện; có thể chọn prompt tiếng Việt riêng trong ứng dụng.

```powershell
docker compose up -d ollama
docker compose --profile tools run --rm -T ui-translator
docker compose build mumuainovel
docker compose up -d --no-build --pull never
```

Nếu cập nhật UI nguồn, chạy `node scripts/ui-localization.mjs` từ thư mục frontend sau npm ci để cập nhật danh mục. Chạy `npm run build` để kiểm tra.

## Ollama offline

API provider: Ollama (Local), endpoint `http://ollama:11434/v1`, key giả `ollama`, mô hình `qwen3:8b`. Chỉ whitelist host Docker `ollama`; vẫn giữ kiểm tra SSRF cho các host khác. Chức năng trực tuyến như cộng đồng prompt, đăng nhập OAuth, email, nguồn ảnh bìa và MCP từ xa không có sẵn khi ngắt Internet. Muốn kiểm tra offline, ngắt mạng sau chuẩn bị rồi chạy -Offline, đăng nhập, tạo chương và khởi động lại để xác nhận dữ liệu.

## Trạng thái
Bản thử nghiệm, chưa phải bản phát hành ổn định. Xem README gốc và LICENSE để biết thông tin upstream.
