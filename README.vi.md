# AI Novel 📚✨

[简体中文](README.md) | **Tiếng Việt**

<div align="center">

<img src="frontend/public/logo.svg" alt="Logo AI Novel" width="120" />

![Version](https://img.shields.io/badge/version-1.5.9-blue.svg)
![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109.0-green.svg)
![React](https://img.shields.io/badge/react-18.3.1-blue.svg)
![License](https://img.shields.io/badge/license-GPL%20v3-blue.svg)

**Trợ lý viết tiểu thuyết bằng AI**

[Bản fork tiếng Việt](#ban-fork) • [Tính năng](#tinh-nang) • [Bắt đầu nhanh](#bat-dau) • [Cấu hình](#cau-hinh) • [Cấu trúc dự án](#cau-truc)

</div>

---

<a id="ban-fork"></a>

## AI Novel 1.5.9 — bản thử nghiệm đa ngôn ngữ

AI Novel là bản sửa đổi của [xiamuceer-j/MuMuAINovel](https://github.com/xiamuceer-j/MuMuAINovel), commit gốc `4bc17f57b790a3fd3340d88945d704ed035b9a00`. Giấy phép GPL-3.0 giữ nguyên.

### Cài trên Windows 11 (PowerShell 5.1)

Cài Git và bật WSL 2. Cài Docker Desktop với Linux containers, mở Docker Desktop và chờ engine hoạt động. Script có thể cài Docker Desktop qua winget nếu chưa có, nhưng cần mở ứng dụng, khởi động lại máy nếu được yêu cầu rồi chạy lại.

```powershell
cd D:\project
git clone --branch main https://github.com/khoalpa/ai.novel.git ai.novel
cd ai.novel
powershell -NoProfile -File .\scripts\install-windows.ps1
```

Nếu có NVIDIA GPU tương thích WSL 2, thêm `-Gpu` vào script. Nếu chưa muốn chờ AI dịch toàn bộ danh mục, thêm `-SkipCatalogTranslation`. Mặc định chạy Ollama trong container CPU, tải Qwen3 8B; dùng `-Model qwen3:4b` với máy ít RAM. Lần đầu cần Internet để tải Docker images, LLM, npm/Python dependencies và embedding ONNX. Dịch danh mục có thể mất nhiều giờ trên CPU; tiến độ được lưu sau mỗi batch. Nếu bản dịch không đạt kiểm tra placeholder, chạy lại để tiếp tục. Không gửi truyện người dùng đến dịch vụ dịch.

Truy cập http://localhost:8000 ; tài khoản và mật khẩu được tạo ngẫu nhiên trong `.env`. Không commit `.env`. PostgreSQL và Ollama không ánh xạ cổng ra máy chủ; ứng dụng chỉ lắng nghe cục bộ. Docker volumes lưu data PostgreSQL, ChromaDB và mô hình Ollama. Không dùng `docker compose down -v` nếu cần giữ dữ liệu.

Container, volume và database vẫn mang tên cũ `mumuainovel`/`mumuai` để dữ liệu hiện có tiếp tục dùng được. Dòng `name: mumuainovel` trong `docker-compose.yml` giữ tên volume cố định dù thư mục đổi tên, nên đừng xóa dòng này.

Đã chuẩn bị đầy đủ lần đầu thì chạy:
```powershell
powershell -NoProfile -File .\scripts\install-windows.ps1 -Offline
```

### Việt hóa

Bộ chọn ngôn ngữ ở góc dưới phải; mặc định vi-VN, hỗ trợ en-US và zh-CN. Đổi ngôn ngữ tải lại trang, lưu thiết lập cục bộ. Ant Design và Day.js đổi locale. Plugin build chỉ dịch text JSX, một số thuộc tính giao diện và thông báo tĩnh; không dịch trường dữ liệu, khóa API hoặc nội dung truyện động. Chữ chưa có bản dịch quay về bản gốc.

Danh mục nguồn: `frontend/src/i18n/source.json`. Seed VI/EN được soạn thủ công; trình dịch Ollama bổ sung bản dịch còn thiếu, kiểm tra giữ placeholder và từ chối kết quả còn chữ Hán. Hoàn thành danh mục **không đồng nghĩa kiểm định toàn bộ giao diện**: cần rà soát thủ công UI, các lỗi backend/SSE, dữ liệu mặc định, văn bản động và kiểm thử ngữ cảnh. Bản thử nghiệm này chưa có bản dịch con người đầy đủ cho cả 2.170 chuỗi, chưa nghiệm thu offline/Windows. Không thay đổi prompt gốc hoặc schema sinh truyện; có thể chọn prompt tiếng Việt riêng trong ứng dụng.

```powershell
docker compose up -d ollama
docker compose --profile tools run --rm -T ui-translator
docker compose build mumuainovel
docker compose up -d --no-build --pull never
```

Nếu cập nhật UI nguồn, chạy `node scripts/ui-localization.mjs` từ thư mục frontend sau npm ci để cập nhật danh mục. Chạy `npm run build` để kiểm tra.

### Ollama offline

API provider: Ollama (Local), endpoint `http://ollama:11434/v1`, key giả `ollama`, mô hình `qwen3:8b`. Chỉ whitelist host Docker `ollama`; vẫn giữ kiểm tra SSRF cho các host khác. Chức năng trực tuyến như cộng đồng prompt, đăng nhập OAuth, email, nguồn ảnh bìa trực tuyến và MCP từ xa không có sẵn khi ngắt Internet; muốn tạo ảnh bìa offline, xem mục dưới. Muốn kiểm tra offline, ngắt mạng sau chuẩn bị rồi chạy -Offline, đăng nhập, tạo chương và khởi động lại để xác nhận dữ liệu.

### Ảnh bìa và ảnh nhân vật offline

Cần GPU NVIDIA và khoảng 7 GB bộ nhớ GPU trống khi vẽ. Thêm `-Cover` vào script cài đặt:

```powershell
powershell -NoProfile -File .\scripts\install-windows.ps1 -Gpu -Cover
```

Hoặc chạy trực tiếp (image ứng dụng phải được dựng trước):

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.cover.yml up -d
```

Lần đầu tải khoảng 9 GB: image [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) và mô hình FLUX.2 klein 4B (Apache 2.0), có kiểm tra SHA-256. Sau đó không cần Internet.

Trong **Cài đặt API → Cấu hình mô hình hình ảnh**, bật tạo ảnh bìa và chọn **Stable Diffusion (Local)**; không cần khóa API. Mô hình chỉ vẽ tranh, ứng dụng ghép tên truyện lên bìa bằng phông Playfair Display nên dấu tiếng Việt luôn đúng. Tên có ký tự phông không hỗ trợ (chữ Hán, emoji) thì để mô hình tự vẽ, có thể sai chữ. Có thể sửa prompt vẽ tranh trong **Quản lý prompt**.

Trước khi vẽ bìa, ứng dụng mở hộp thoại để bạn chọn tối đa 4 nhân vật, tổ chức và xem, sửa prompt. Ban đầu ứng dụng chọn nhân vật chính, những người được nhắc trong phần giới thiệu và tổ chức của nhân vật chính; lần sau giữ lựa chọn và phần prompt bạn đã sửa. Với mô hình cục bộ nên chọn tối đa 2 nhân vật, vì từ 3 người trở lên mô hình có lúc vẽ thừa. Bìa theo **Phong cách vẽ** của dự án. Khi vẽ kèm ảnh mẫu bằng mô hình cục bộ, bìa có cỡ 832×1248 thay vì 1024×1536 để đủ bộ nhớ GPU cùng với Ollama.

Cùng mô hình này vẽ chân dung nhân vật và khung cảnh tổ chức ở trang **Nhân vật**: từng ảnh bằng biểu tượng bức tranh trên thẻ, hoặc tất cả bằng **Vẽ ảnh còn thiếu**. Trong hộp thoại ảnh cũng có nút **Tải ảnh lên** để dùng ảnh của bạn (PNG, JPEG hoặc WebP, tối đa 20 MB). Nút **Phong cách vẽ** chọn phong cách cho cả dự án và có thể vẽ lại các ảnh đã có; ảnh bạn tải lên được giữ nguyên.

Ở trang **Chương**, nút **Ảnh cảnh** vẽ một cảnh với tối đa 4 nhân vật và tổ chức. Nhân vật đã có ảnh được giữ khuôn mặt, kiểu tóc và trang phục, ảnh tổ chức làm bối cảnh; nhân vật chưa có ảnh chỉ được vẽ theo hồ sơ. Với Gemini và Grok, các ảnh này được gửi tới nhà cung cấp để làm mẫu, khi vẽ cảnh cũng như vẽ bìa.

Ảnh nằm trong `storage/generated_portraits` và `storage/generated_scenes`; hãy sao lưu hai thư mục này cùng cơ sở dữ liệu. Tệp xuất dự án cũng chứa ảnh, tệp nhập tối đa 200 MB.

`sd-server` không mở cổng ra máy chủ. Nó chỉ chiếm GPU trong lúc vẽ và giải phóng RAM sau 10 phút không dùng. Nếu muốn dùng một `sd-server` khác, sửa địa chỉ API trong cài đặt và thêm tên máy đó vào `ALLOWED_AI_HOSTS`. Địa chỉ của mọi nhà cung cấp ảnh bìa nay đều được kiểm tra SSRF như mô hình văn bản.

### Trạng thái
Bản thử nghiệm, chưa phải bản phát hành ổn định. Xem README gốc và LICENSE để biết thông tin upstream.

---

## Tài liệu dự án gốc

> Các lệnh bên dưới dùng kho mã và ảnh Docker của dự án gốc. Để cài bản tiếng Việt với Ollama trên Windows 11, hãy làm theo [hướng dẫn của bản fork](#ban-fork).

<div align="center">

## 💬 Tham gia nhóm thảo luận

Quét mã để tham gia nhóm QQ, chia sẻ kinh nghiệm viết tiểu thuyết bằng AI, báo lỗi và cập nhật tin tức mới nhất!

<img src="frontend/public/qq.jpg" alt="Mã QR tham gia nhóm QQ" width="300" />

</div>

---

<div align="center">

## 💖 Ủng hộ dự án

Nếu thấy dự án hữu ích, bạn có thể ủng hộ tác giả bằng những cách sau.

**[☕ Mời tôi một ly cà phê](https://mumuverse.space:1588/)**

**[🌐 Cổng API của MuMu](https://ai.mumuverse.space/register?aff=Ob92)**

> Khi nạp từ 50 nhân dân tệ vào cổng API của MuMu, bạn cũng được hưởng các quyền lợi dành cho nhà tài trợ dưới đây.

### 🎁 Quyền lợi dành cho nhà tài trợ

| Quyền lợi | Mô tả |
|------|------|
| 📋 **Ưu tiên xử lý yêu cầu** | Tác giả ưu tiên xem xét đề xuất tính năng và phản hồi về lỗi của bạn |
| 🚀 **Khởi chạy nhanh trên Windows** | Nhận tệp EXE chạy trực tiếp bằng cách nhấp đúp, không cần cài đặt |
| 💬 **Hỗ trợ kỹ thuật riêng** | Tham gia nhóm riêng của nhà tài trợ để được hỗ trợ từ xa và hướng dẫn cấu hình |

Sự ủng hộ của bạn là động lực để tôi tiếp tục phát triển dự án! 🙏

</div>

---

## 🤝 Nhà tài trợ

<table>
<tr>
<td width="200" align="center" valign="middle"><a href="https://teamorouter.com/?i=5ec8b85172"><img src="images/TeamoRouter.png" alt="TeamoRouter" width="180"></a></td>
<td valign="middle"><strong>Hợp tác và quảng bá dịch vụ trung chuyển API TeamoRouter</strong><br>🎉 TeamoRouter cung cấp quyền truy cập các mô hình AI trên toàn cầu. Trong thời gian ưu đãi, Gemini-4-hydrogen chỉ còn 0,1% giá gốc.<br>Dịch vụ còn có Claude, GPT, Grok, DeepSeek và nhiều phiên bản mô hình khác, với độ sẵn sàng từ 99,8%.<br>Nhiều mô hình phổ biến chỉ còn 10–20% giá gốc.<br>TeamoRouter cam kết không khóa tài khoản hay giảm chất lượng mô hình. Mời bạn dùng thử!<br>➡️ <a href="https://teamorouter.com/?i=5ec8b85172">Truy cập ngay</a></td>
</tr>
<tr>
<td width="200" align="center" valign="middle"><a href="https://www.aiyoyoo.com/register?aff=4AXY9WGE2C5Q"><img src="images/CrazyToken.png" alt="CrazyToken" width="180"></a></td>
<td valign="middle">Cảm ơn <strong>CrazyToken</strong> đã tài trợ cho dự án! CrazyToken cung cấp các dòng mô hình phổ biến như Claude, GPT, Gemini, Kimi, GLM, DeepSeek, Qwen và Grok. Bạn có thể chọn mô hình phù hợp cho từng bước, từ lên dàn ý, viết tiếp nội dung, trau chuốt những đoạn cao trào đến chỉnh sửa bản thảo. Giá có thể chỉ bằng 5% giá chính thức (<code>0.05×</code>), với hóa đơn chi tiết đến từng token. CrazyToken sử dụng kênh chính thức, cam kết giữ nguyên chất lượng đầu ra, không trộn mô hình hay nén ngữ cảnh dài. Dịch vụ có tốc độ cao, ổn định, không giới hạn tốc độ khi có nhiều yêu cầu đồng thời, hỗ trợ viết nhiều truyện và tạo chương hàng loạt. Người dùng mới đăng ký qua <a href="https://www.aiyoyoo.com/register?aff=4AXY9WGE2C5Q">liên kết riêng</a> nhận ngay <code>$20</code> tín dụng dùng thử, được tặng thêm khi nạp tiền và có nhân viên hướng dẫn cấu hình từ xa theo hình thức 1 kèm 1 cho đến khi dùng được.</td>
</tr>
<tr>
<td width="200" align="center" valign="middle"><strong>Mời tài trợ</strong></td>
<td valign="middle">Hãy ủng hộ để MuMuAINovel tiếp tục phát triển!<br><a href="https://qm.qq.com/q/YZScNlOa66">Liên hệ tài trợ hoặc hợp tác</a>.</td>
</tr>
</table>

<br>

---

<a id="tinh-nang"></a>

## ✨ Tính năng

- 🤖 **Nhiều mô hình AI** – Hỗ trợ OpenAI, Gemini, Claude và các mô hình phổ biến khác.
- 📝 **Trình hướng dẫn thông minh** – AI tự tạo dàn ý, nhân vật và thế giới truyện.
- 👥 **Quản lý nhân vật** – Xem và quản lý trực quan quan hệ giữa các nhân vật và cơ cấu tổ chức.
- 📖 **Biên tập chương** – Tạo, chỉnh sửa, viết lại và trau chuốt từng chương.
- 🌐 **Xây dựng thế giới** – Thiết lập bối cảnh hoàn chỉnh cho câu chuyện.
- 🔐 **Nhiều cách đăng nhập** – Dùng LinuxDO OAuth hoặc tài khoản cục bộ.
- 💾 **PostgreSQL** – Cơ sở dữ liệu phục vụ môi trường vận hành thực tế, tách biệt dữ liệu của từng người dùng.
- 🐳 **Triển khai bằng Docker** – Khởi chạy trong một bước và sử dụng ngay.

## 📸 Giao diện ứng dụng

<details>

<summary>Mở để xem nhiều ảnh chụp màn hình</summary>

<div align="center">

### Màn hình đăng nhập
![Màn hình đăng nhập](images/1.png)

![Màn hình đăng nhập](images/1-1.png)

### Giao diện chính
![Giao diện chính](images/2.png)

![Giao diện chính (chế độ tối)](images/2-1.png)

### Quản lý dự án
![Quản lý dự án](images/3.png)

![Quản lý dự án](images/3-1.png)

</div>

</details>

## 📋 Danh sách công việc

### ✅ Tính năng đã hoàn thành

- [x] **Chế độ tìm cảm hứng** – Gợi ý ý tưởng sáng tác.
- [x] **Tùy chỉnh văn phong** – Chọn cách viết cho AI.
- [x] **Nhập và xuất dữ liệu** – Chuyển dữ liệu dự án vào và ra khỏi ứng dụng.
- [x] **Giao diện chỉnh sửa prompt** – Chỉnh sửa trực quan các mẫu câu lệnh cho AI.
- [x] **Giới hạn độ dài chương** – Đặt số chữ cần tạo.
- [x] **Chuỗi suy luận và sơ đồ liên kết chương** – Hiển thị mối liên hệ logic giữa các chương.
- [x] **Viết lại bằng một lần nhấp** – Tạo lại nội dung theo đề xuất từ kết quả phân tích.
- [x] **Tự tạo tài khoản Linux DO** – Tạo tài khoản khi đăng nhập qua OAuth.
- [x] **Hệ thống nghề nghiệp và cấp bậc** – Tùy chỉnh nghề nghiệp, cảnh giới tu tiên, cấp độ phép thuật và các hệ thống khác.
- [x] **Nhập và xuất thẻ nhân vật, tổ chức** – Xuất từng thẻ riêng để dùng chung giữa các dự án.
- [x] **Quản lý tình tiết báo trước** – Tự động theo dõi các manh mối, nhắc những chi tiết chưa được giải đáp và hiển thị chúng trên dòng thời gian.
- [x] **Kho prompt cộng đồng** – Chia sẻ mẫu prompt và nhập mẫu yêu thích bằng một lần nhấp.
- [x] **Phân tích cấu trúc truyện** – Tính năng được nhiều người mong đợi. Chỉ với một lần nhấp, bạn có thể phân tích tác phẩm để viết một cái kết trọn vẹn cho nhân vật mình từng yêu thích.

### 📝 Tính năng dự kiến

......

> 💡 Mời bạn mở issue hoặc gửi pull request!

## 💻 Yêu cầu phần cứng

### Cấu hình tối thiểu cho cá nhân hoặc môi trường phát triển

| Thành phần | Yêu cầu |
|------|------|
| **CPU** | 2 nhân |
| **Bộ nhớ** | 2 GB RAM |
| **Ổ đĩa** | 10 GB trống |
| **Mạng** | Kết nối Internet ổn định để gọi API của dịch vụ AI |

### Cấu hình khuyến nghị cho nhóm nhỏ hoặc môi trường sản xuất

| Thành phần | Yêu cầu |
|------|------|
| **CPU** | 4 nhân |
| **Bộ nhớ** | 8 GB RAM |
| **Ổ đĩa** | SSD 20 GB |
| **Mạng** | Kết nối Internet ổn định |

### Cấu hình cho 80–150 người dùng đồng thời

| Thành phần | Yêu cầu |
|------|------|
| **CPU** | 8 nhân |
| **Bộ nhớ** | 16 GB RAM |
| **Ổ đĩa** | SSD từ 50 GB |
| **Mạng** | Kết nối băng thông cao |

> **📌 Lưu ý**
> - **Mô hình embedding** chiếm khoảng 400 MB trên đĩa và được nạp vào RAM khi chạy.
> - **PostgreSQL** mặc định đặt `shared_buffers` ở 256 MB và `effective_cache_size` ở 1 GB.
> - **Docker** cần thêm khoảng 1–2 GB RAM dự phòng cho môi trường chạy container.
> - Dự án gốc chủ yếu gọi API bên ngoài (OpenAI, Claude, Gemini) nên không cần GPU cục bộ.

<a id="bat-dau"></a>

## 🚀 Bắt đầu nhanh

### Điều kiện tiên quyết

- Docker và Docker Compose
- Khóa API của ít nhất một dịch vụ AI (OpenAI, Gemini hoặc Claude)

### Triển khai bằng Docker Compose (khuyến nghị)

```bash
# 1. Sao chép kho mã nguồn
git clone https://github.com/xiamuceer-j/MuMuAINovel.git
cd MuMuAINovel

# 2. Cấu hình biến môi trường (bắt buộc)
cp backend/.env.example .env
# Chỉnh sửa .env để điền khóa API, mật khẩu cơ sở dữ liệu và các thông tin cần thiết khác

# 3. Kiểm tra các tệp cần thiết
# ⚠️ Đảm bảo có đủ các tệp sau
# - .env (tệp cấu hình bắt buộc phải gắn vào container)
# - backend/scripts/init_postgres.sql (script khởi tạo cơ sở dữ liệu)

# 4. Khởi động dịch vụ
docker-compose up -d

# 5. Truy cập ứng dụng
# Mở http://localhost:8000 trong trình duyệt
```

> **📌 Lưu ý**
>
> 1. **Gắn tệp `.env`** – Đảm bảo tệp này tồn tại để `docker-compose.yml` tự động gắn vào container.
> 2. **Khởi tạo cơ sở dữ liệu** – Khi khởi động lần đầu, `init_postgres.sql` tự chạy để cài các phần mở rộng cần thiết cho PostgreSQL.
> 3. **Tự dựng từ mã nguồn** – Tải trước các tệp mô hình embedding ([tham gia nhóm để lấy liên kết](frontend/public/qq.jpg)).

### Dùng ảnh Docker từ Docker Hub (khuyến nghị cho người mới)

```bash
# 1. Tải ảnh Docker mới nhất (đã có sẵn các tệp mô hình)
docker pull mumujie/mumuainovel:latest

# 2. Tạo docker-compose.yml (mở phần bên dưới để xem cấu hình đầy đủ)
```

<details>
<summary>📄 Xem toàn bộ cấu hình docker-compose.yml</summary>

```yaml
services:
  postgres:
    image: postgres:18-alpine
    container_name: mumuainovel-postgres
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-mumuai_novel}
      POSTGRES_USER: ${POSTGRES_USER:-mumuai}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-123456}
      POSTGRES_INITDB_ARGS: "--encoding=UTF8 --locale=C"
      TZ: ${TZ:-Asia/Shanghai}
    volumes:
      - postgres_data:/var/lib/postgresql
      - ./backend/scripts/init_postgres.sql:/docker-entrypoint-initdb.d/init.sql:ro
    ports:
      - "${POSTGRES_PORT:-5432}:5432"
    restart: unless-stopped
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-mumuai} -d ${POSTGRES_DB:-mumuai_novel}"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 10s
    networks:
      - ai-story-network
    command:
      - postgres
      - -c
      - max_connections=${POSTGRES_MAX_CONNECTIONS:-200}
      - -c
      - shared_buffers=${POSTGRES_SHARED_BUFFERS:-256MB}
      - -c
      - effective_cache_size=${POSTGRES_EFFECTIVE_CACHE_SIZE:-1GB}
      - -c
      - maintenance_work_mem=${POSTGRES_MAINTENANCE_WORK_MEM:-64MB}
      - -c
      - checkpoint_completion_target=${POSTGRES_CHECKPOINT_COMPLETION_TARGET:-0.9}
      - -c
      - wal_buffers=${POSTGRES_WAL_BUFFERS:-16MB}
      - -c
      - default_statistics_target=${POSTGRES_DEFAULT_STATISTICS_TARGET:-100}
      - -c
      - random_page_cost=${POSTGRES_RANDOM_PAGE_COST:-1.1}
      - -c
      - effective_io_concurrency=${POSTGRES_EFFECTIVE_IO_CONCURRENCY:-200}
      - -c
      - work_mem=${POSTGRES_WORK_MEM:-4MB}
      - -c
      - min_wal_size=${POSTGRES_MIN_WAL_SIZE:-1GB}
      - -c
      - max_wal_size=${POSTGRES_MAX_WAL_SIZE:-4GB}

  mumuainovel:
    image: mumujie/mumuainovel:latest
    container_name: mumuainovel
    depends_on:
      postgres:
        condition: service_healthy
    ports:
      - "${APP_PORT:-8000}:8000"
    volumes:
      - ./logs:/app/logs
      - ./.env:/app/.env:ro
      - ./storage/generated_covers:/app/backend/storage/generated_covers
    environment:
      # Cấu hình ứng dụng
      - APP_NAME=${APP_NAME:-MuMuAINovel}
      - APP_VERSION=${APP_VERSION:-1.5.9}
      - APP_HOST=${APP_HOST:-0.0.0.0}
      - APP_PORT=8000
      - DEBUG=${DEBUG:-false}
      # Cấu hình cơ sở dữ liệu
      - DATABASE_URL=postgresql+asyncpg://${POSTGRES_USER:-mumuai}:${POSTGRES_PASSWORD:-123456}@postgres:5432/${POSTGRES_DB:-mumuai_novel}
      - DB_HOST=postgres
      - DB_PORT=5432
      - POSTGRES_PASSWORD=${POSTGRES_PASSWORD:-123456}
      # Cấu hình nhóm kết nối PostgreSQL
      - DATABASE_POOL_SIZE=${DATABASE_POOL_SIZE:-30}
      - DATABASE_MAX_OVERFLOW=${DATABASE_MAX_OVERFLOW:-20}
      - DATABASE_POOL_TIMEOUT=${DATABASE_POOL_TIMEOUT:-60}
      - DATABASE_POOL_RECYCLE=${DATABASE_POOL_RECYCLE:-1800}
      - DATABASE_POOL_PRE_PING=${DATABASE_POOL_PRE_PING:-True}
      - DATABASE_POOL_USE_LIFO=${DATABASE_POOL_USE_LIFO:-True}
      # Proxy toàn cục (tùy chọn)
      - HTTP_PROXY=${HTTP_PROXY:-}
      - HTTPS_PROXY=${HTTPS_PROXY:-}
      - NO_PROXY=${NO_PROXY:-localhost,127.0.0.1}
      # Cấu hình dịch vụ AI
      - OPENAI_API_KEY=${OPENAI_API_KEY:-}
      - OPENAI_BASE_URL=${OPENAI_BASE_URL:-https://api.openai.com/v1}
      - GEMINI_API_KEY=${GEMINI_API_KEY:-}
      - GEMINI_BASE_URL=${GEMINI_BASE_URL:-}
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}
      - ANTHROPIC_BASE_URL=${ANTHROPIC_BASE_URL:-}
      - DEFAULT_AI_PROVIDER=${DEFAULT_AI_PROVIDER:-openai}
      - DEFAULT_MODEL=${DEFAULT_MODEL:-gpt-4o-mini}
      - DEFAULT_TEMPERATURE=${DEFAULT_TEMPERATURE:-0.7}
      - DEFAULT_MAX_TOKENS=${DEFAULT_MAX_TOKENS:-32000}
      - ALLOW_PRIVATE_AI_ENDPOINTS=${ALLOW_PRIVATE_AI_ENDPOINTS:-false}
      - ALLOWED_AI_HOSTS=${ALLOWED_AI_HOSTS:-}
      # Cấu hình LinuxDO OAuth
      - LINUXDO_CLIENT_ID=${LINUXDO_CLIENT_ID:-11111}
      - LINUXDO_CLIENT_SECRET=${LINUXDO_CLIENT_SECRET:-11111}
      - LINUXDO_REDIRECT_URI=${LINUXDO_REDIRECT_URI:-http://localhost:8000/api/auth/linuxdo/callback}
      - LINUXDO_PROXY_URL=${LINUXDO_PROXY_URL:-}
      - FRONTEND_URL=${FRONTEND_URL:-http://localhost:8000}
      # Đăng nhập bằng tài khoản cục bộ
      - LOCAL_AUTH_ENABLED=${LOCAL_AUTH_ENABLED:-true}
      - LOCAL_AUTH_USERNAME=${LOCAL_AUTH_USERNAME:-admin}
      - LOCAL_AUTH_PASSWORD=${LOCAL_AUTH_PASSWORD:-admin123}
      - LOCAL_AUTH_DISPLAY_NAME=${LOCAL_AUTH_DISPLAY_NAME:-本地管理员}
      # Cấu hình phiên
      - SESSION_EXPIRE_MINUTES=${SESSION_EXPIRE_MINUTES:-120}
      - SESSION_REFRESH_THRESHOLD_MINUTES=${SESSION_REFRESH_THRESHOLD_MINUTES:-30}
      - SESSION_COOKIE_SECURE=${SESSION_COOKIE_SECURE:-true}
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 30s
    networks:
      - ai-story-network

volumes:
  postgres_data:
    driver: local

networks:
  ai-story-network:
    driver: bridge
```

</details>

```bash
# 3. Khởi động dịch vụ
docker-compose up -d

# 4. Xem nhật ký
docker-compose logs -f

# 5. Cập nhật lên phiên bản mới nhất
docker-compose pull
docker-compose up -d
```

> **💡 Mẹo** – Ảnh Docker trên Docker Hub đã chứa mọi thư viện phụ thuộc và tệp mô hình nên bạn không cần tải riêng.

### Phát triển cục bộ hoặc dựng từ mã nguồn

#### Chuẩn bị

```bash
# ⚠️ Khi dựng từ mã nguồn, bạn cần tải mô hình embedding trước
# Đặt các tệp mô hình (khoảng 400 MB) vào thư mục sau
# backend/embedding/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/
#
# 📥 Cách tải
# - Tham gia nhóm QQ của dự án hoặc diễn đàn Linux DO để lấy liên kết tải
# - Xem mã nhóm trên trang chủ dự án
# - Linux DO https://linux.do/t/topic/1100112
```

#### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Cấu hình tệp .env
cp .env.example .env
# Điền các thông tin cần thiết vào .env

# Khởi động PostgreSQL (có thể dùng Docker)
docker run -d --name postgres \
  -e POSTGRES_PASSWORD=your_password \
  -e POSTGRES_DB=mumuai_novel \
  -p 5432:5432 \
  postgres:18-alpine

# Khởi động backend
python -m uvicorn app.main:app --host localhost --port 8000 --reload
```

#### Frontend

```bash
cd frontend
npm install
npm run dev  # Chế độ phát triển
npm run build  # Dựng bản dùng trong môi trường sản xuất
```

<a id="cau-hinh"></a>

## ⚙️ Hướng dẫn cấu hình

### Cấu hình bắt buộc

Tạo tệp `.env` với nội dung sau.

```bash
# Cơ sở dữ liệu PostgreSQL (bắt buộc)
DATABASE_URL=postgresql+asyncpg://mumuai:your_password@postgres:5432/mumuai_novel
POSTGRES_PASSWORD=your_secure_password

# Dịch vụ AI
OPENAI_API_KEY=your_openai_key
OPENAI_BASE_URL=https://api.openai.com/v1
DEFAULT_AI_PROVIDER=openai
DEFAULT_MODEL=gpt-4o-mini

# Đăng nhập bằng tài khoản cục bộ
LOCAL_AUTH_ENABLED=true
LOCAL_AUTH_USERNAME=admin
LOCAL_AUTH_PASSWORD=your_password
```

### Cấu hình tùy chọn

```bash
# LinuxDO OAuth
LINUXDO_CLIENT_ID=your_client_id
LINUXDO_CLIENT_SECRET=your_client_secret
LINUXDO_REDIRECT_URI=http://localhost:8000/api/auth/callback
# Proxy riêng cho đăng nhập LinuxDO (chỉ áp dụng khi trao đổi token OAuth và lấy thông tin người dùng)
LINUXDO_PROXY_URL=http://127.0.0.1:7890

# Nhóm kết nối PostgreSQL (tối ưu cho nhiều kết nối đồng thời)
DATABASE_POOL_SIZE=30
DATABASE_MAX_OVERFLOW=20

# Thuộc tính Secure của cookie phiên
# Mặc định là true cho HTTPS. Nếu dùng HTTP và trình duyệt không lưu cookie đăng nhập, có thể đặt thành false
SESSION_COOKIE_SECURE=true

# LLM cục bộ hoặc trong mạng nội bộ Docker (mặc định tắt để phòng chống SSRF)
# ALLOW_PRIVATE_AI_ENDPOINTS=true
# ALLOWED_AI_HOSTS=host.docker.internal,127.0.0.1
```

> **🔐 Thuộc tính Secure của cookie**
>
> - Khi dùng HTTPS, nên giữ `SESSION_COOKIE_SECURE=true` để trình duyệt chỉ gửi cookie đăng nhập qua HTTPS.
> - Khi dùng HTTP, nếu trình duyệt không lưu cookie sau khi đăng nhập, hãy đặt `SESSION_COOKIE_SECURE=false` trong `.env` rồi khởi động lại backend hoặc container Docker.
> - Ví dụ Docker Compose mặc định dùng `SESSION_COOKIE_SECURE=${SESSION_COOKIE_SECURE:-true}`. Muốn tắt, bạn phải đặt giá trị trong `.env`.
>
> **🌐 Proxy riêng cho LinuxDO**
>
> - Nếu mạng hiện tại chỉ gặp lỗi khi xác thực qua LinuxDO, hãy ưu tiên cấu hình `LINUXDO_PROXY_URL` và tránh đặt proxy toàn cục qua `HTTP_PROXY` hoặc `HTTPS_PROXY`.
> - `LINUXDO_PROXY_URL` chỉ dùng khi trao đổi token và lấy thông tin người dùng qua LinuxDO OAuth. Các kết nối đến dịch vụ AI, SMTP, cơ sở dữ liệu và những dịch vụ khác vẫn giữ nguyên.
> - Một cấu hình thường dùng là `LINUXDO_PROXY_URL=http://127.0.0.1:7890`. Để truy cập proxy của máy chủ từ container, thường cần dùng địa chỉ máy chủ trên mạng Docker vì `127.0.0.1` trong container trỏ về chính container đó.
> - Ví dụ trên dùng proxy HTTP. Nếu cần proxy SOCKS, hãy cài các thư viện hỗ trợ SOCKS cho httpx trong môi trường chạy trước.
>
> **🖥️ LLM cục bộ hoặc trong mạng nội bộ Docker**
>
> - Để giảm rủi ro SSRF, ứng dụng mặc định chặn `localhost`, `127.0.0.1`, địa chỉ IP riêng và tên máy phân giải thành địa chỉ nội bộ (chẳng hạn `host.docker.internal`).
> - Nếu chạy Ollama hoặc llama.cpp trên máy cục bộ hay cần kết nối từ container Docker đến mô hình trên máy chủ, hãy đặt `ALLOW_PRIVATE_AI_ENDPOINTS=true` trong `.env` hoặc thêm tên máy được phép vào `ALLOWED_AI_HOSTS`.
> - Ngay cả khi cho phép truy cập cục bộ, ứng dụng vẫn chặn địa chỉ link-local, chẳng hạn địa chỉ dịch vụ siêu dữ liệu đám mây `169.254.169.254`.
> - Tùy chọn này không ảnh hưởng đến URL của plugin MCP. Ứng dụng vẫn kiểm tra nghiêm ngặt để bảo đảm các URL đó trỏ đến mạng công cộng.

### Cấu hình API trung chuyển

Ứng dụng hỗ trợ mọi dịch vụ trung chuyển tương thích với định dạng API của OpenAI.

```bash
# Ví dụ với New API
OPENAI_API_KEY=sk-xxxxxxxx
OPENAI_BASE_URL=https://api.new-api.com/v1

# Các dịch vụ trung chuyển khác
OPENAI_BASE_URL=https://your-proxy-service.com/v1
```

## 🐳 Hướng dẫn triển khai Docker

### Kiến trúc dịch vụ

- **postgres** – Cơ sở dữ liệu PostgreSQL 18
  - Cổng 5432
  - Lưu dữ liệu lâu dài trên volume `postgres_data`
  - Tự động gắn script khởi tạo `backend/scripts/init_postgres.sql`
  - Cấu hình tối ưu cho 80–150 người dùng đồng thời

- **mumuainovel** – Dịch vụ ứng dụng chính
  - Cổng 8000
  - Thư mục nhật ký `./logs`
  - Gắn tệp cấu hình `.env`
  - Tự động chờ cơ sở dữ liệu sẵn sàng
  - Kiểm tra tình trạng dịch vụ mỗi 30 giây

### Các tệp quan trọng

| Tệp | Mô tả | Yêu cầu |
|------|------|---------|
| `.env` | Cấu hình môi trường, gồm khóa API, mật khẩu cơ sở dữ liệu và các thông tin khác | ✅ Bắt buộc |
| `docker-compose.yml` | Cấu hình điều phối dịch vụ | ✅ Bắt buộc |
| `backend/scripts/init_postgres.sql` | Script cài phần mở rộng cho PostgreSQL | ✅ Tự động gắn |
| `backend/embedding/models--*/` | Các tệp mô hình embedding | ⚠️ Cần khi tự dựng |

> **Lưu ý** – Ảnh Docker trên Docker Hub đã có sẵn các tệp mô hình nên bạn không cần tải riêng.

### Các lệnh thường dùng

```bash
# Khởi động dịch vụ
docker-compose up -d

# Xem trạng thái
docker-compose ps

# Xem nhật ký
docker-compose logs -f

# Dừng dịch vụ
docker-compose down

# Khởi động lại dịch vụ
docker-compose restart

# Xem mức sử dụng tài nguyên
docker stats
```

### Lưu trữ dữ liệu lâu dài

- `./postgres_data` – Các tệp cơ sở dữ liệu PostgreSQL
- `./logs` – Nhật ký ứng dụng

### Cấu hình cổng

Chỉnh lại ánh xạ cổng trong `docker-compose.yml` như sau.

```yaml
ports:
  - "8800:8000"  # máy chủ:container
```

<a id="cau-truc"></a>

## 📁 Cấu trúc dự án

```
MuMuAINovel/
├── backend/                 # Dịch vụ backend
│   ├── app/
│   │   ├── api/            # Định tuyến API
│   │   ├── models/         # Mô hình dữ liệu
│   │   ├── services/       # Logic nghiệp vụ
│   │   ├── middleware/     # Middleware
│   │   ├── database.py     # Kết nối cơ sở dữ liệu
│   │   └── main.py         # Điểm khởi chạy ứng dụng
│   ├── scripts/            # Script tiện ích
│   └── requirements.txt    # Thư viện Python phụ thuộc
├── frontend/               # Ứng dụng frontend
│   ├── src/
│   │   ├── pages/         # Thành phần trang
│   │   ├── components/    # Thành phần dùng chung
│   │   ├── services/      # Dịch vụ API
│   │   └── store/         # Quản lý trạng thái
│   └── package.json
├── docker-compose.yml      # Cấu hình Docker Compose
├── Dockerfile             # Dựng ảnh Docker
└── README.md
```

## 🛠️ Công nghệ sử dụng

**Backend** – FastAPI • PostgreSQL • SQLAlchemy • SDK của OpenAI, Claude và Gemini

**Frontend** – React 18 • TypeScript • Ant Design • Zustand • Vite

## 📖 Hướng dẫn sử dụng

1. **Đăng nhập** bằng tài khoản cục bộ hoặc tài khoản LinuxDO.
2. **Tạo dự án** bằng cách chọn “Tạo bằng trình hướng dẫn”.
3. **Tạo nội dung bằng AI** bằng cách nhập thông tin cơ bản để AI tự tạo dàn ý và nhân vật.
4. **Biên tập và hoàn thiện** bằng cách quản lý quan hệ nhân vật, tạo và chỉnh sửa các chương.

### Tài liệu API

- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

## 🤝 Đóng góp

Mời bạn mở issue và gửi pull request!

1. Tạo bản fork của dự án.
2. Tạo nhánh tính năng (`git checkout -b feature/AmazingFeature`).
3. Ghi lại thay đổi (`git commit -m 'Add some AmazingFeature'`).
4. Đẩy nhánh lên kho từ xa (`git push origin feature/AmazingFeature`).
5. Gửi pull request.

### Người đóng góp

Cảm ơn tất cả các nhà phát triển đã đóng góp cho dự án!

<a href="https://github.com/xiamuceer-j/MuMuAINovel/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=xiamuceer-j/MuMuAINovel" />
</a>

## 📝 Giấy phép

Dự án sử dụng [Giấy phép Công cộng GNU phiên bản 3.0](LICENSE).

**Theo GPL v3, bạn có các quyền và nghĩa vụ sau.**
- ✅ Tự do sử dụng, sửa đổi và phân phối.
- ✅ Được sử dụng cho mục đích thương mại.
- 📝 Phải cung cấp mã nguồn của phiên bản sửa đổi khi phân phối.
- 📝 Phải giữ lại thông báo bản quyền của tác giả gốc.
- 📝 Phải áp dụng GPL v3 cho các tác phẩm phái sinh khi phân phối.

## 🙏 Lời cảm ơn

- [FastAPI](https://fastapi.tiangolo.com/) – Framework web cho Python
- [React](https://react.dev/) – Framework frontend
- [Ant Design](https://ant.design/) – Thư viện thành phần giao diện
- [PostgreSQL](https://www.postgresql.org/) – Cơ sở dữ liệu

## 📧 Liên hệ

- [Mở issue trên GitHub](https://github.com/xiamuceer-j/MuMuAINovel/issues)
- [Thảo luận trên Linux DO](https://linux.do/t/topic/1106333)
- [Tham gia nhóm QQ](frontend/public/qq.jpg)
- [Tham gia nhóm WeChat](frontend/public/WX.png)

---

<div align="center">

**Nếu dự án hữu ích với bạn, hãy tặng dự án một sao ⭐️ trên GitHub!**

Made with ❤️

</div>

## Lịch sử lượt gắn sao

<a href="https://star-history.dera.page/#xiamuceer-j/MuMuAINovel&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://star-history.dera.page/svg?repos=xiamuceer-j/MuMuAINovel&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://star-history.dera.page/svg?repos=xiamuceer-j/MuMuAINovel&type=date&legend=top-left" />
   <img alt="Biểu đồ lượt gắn sao" src="https://star-history.dera.page/svg?repos=xiamuceer-j/MuMuAINovel&type=date&legend=top-left" />
 </picture>
</a>

## Lịch sử hoạt động

![Thống kê hoạt động](https://repobeats.axiom.co/api/embed/ee7141a5f269c64759302e067abe23b46796bafe.svg "Thống kê từ Repobeats")
