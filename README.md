# virtual-ip

把**合规文稿**变成一集**虚拟人朗读音频**，并生成网易云播客上传清单。

> **3 分钟上手（业务向）** → [docs/guides/GETTING_STARTED.md](docs/guides/GETTING_STARTED.md)

---

## 现在功能入口是什么

| 入口 | 怎么开 | 干什么 |
|------|--------|--------|
| **双击一键启动** | Mac：`一键启动.command` · Win：`start.bat` | **不会 Docker 也行**；只需装过 Python；见 [docs/guides/SIMPLE_START.md](docs/guides/SIMPLE_START.md) |
| **Docker 一键跑** | `make docker-up` → [http://127.0.0.1:8091/](http://127.0.0.1:8091/) | 环境隔离、可复制；见 [docs/guides/DOCKER.md](docs/guides/DOCKER.md) |
| **工厂页** | `make dev` / `./start.sh` → [http://127.0.0.1:8091/](http://127.0.0.1:8091/) | 上传文稿、任务、试听/下载（按文件名） |
| **命令行** | `make first` / `make guide` | 最快产出；不带参数打印指南 |
| **接口文档** | [http://127.0.0.1:8091/docs](http://127.0.0.1:8091/docs) | API 调试 |
| **KB 试听台** | enterprise-kb `VIP_ENABLED=true` → `/vip-studio.html` | 选集试听、勾清单、受控产出 |
| **导出目录** | `data/exports/<IP>/<集号>/` | 音频文件 + `netease-upload.md` |

没有复杂后台菜单；主路径就是：**产出 → 试听 → 按清单手工上传网易云**。

---

## 如何产出第一条音频

```bash
cd /Users/renwentao/Downloads/code/virtual-ip
make install    # 仅第一次
make first      # 样例：砚书「雨停之后」
```

成功后：

1. **听**：打开 `data/exports/demo-reader/ep01/episode.mp3`  
   或再执行 `make dev`，浏览器打开首页点「试听」  
2. **传**：打开同目录 `netease-upload.md`，按清单在网易云上传  

等价命令：`make produce`，或网页上的「一键产出样例音频」。

无网络时只验证流程：

```bash
.venv/bin/python -m app.cli first --tts mock
```

---

## 自己写一集（仍用演示 IP）

1. 复制 `sample-content/ep01-gongban-duanwen.md`  
2. 改标题与正文；`rights.kind` 只能是 `original` / `public_domain` / `licensed`  
3. 产出：

```bash
.venv/bin/python -m app.cli produce \
  --ip demo-reader \
  --manuscript sample-content/你的文稿.md
```

可选停顿：`{{pause:600}}`（需本机 `ffmpeg` 才有精确静音）。

---

## 还会 / 不会做什么

**会**：权利校验、AI 口播标识、TTS、停顿切段、状态追踪、MCP 只读、导出上传清单。  

**不会**：自动登录网易云；克隆明星声线；未授权网文朗读。

技术文档入口：[docs/README.md](docs/README.md)
