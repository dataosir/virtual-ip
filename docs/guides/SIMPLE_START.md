# 不会 Docker？用更简单的一键启动

三种用法从易到难：

| 方式 | 你要会什么 | 适合谁 |
|------|------------|--------|
| **双击启动** | 会装一次 Python（可选 ffmpeg） | 多数同事 |
| **Docker** | 会开 Docker Desktop | 已有 Docker 的人 |
| **make dev** | 会终端 | 开发者 |

---

## Mac：双击「一键启动.command」

1. 第一次请先安装 **Python 3.10+**  
   - 官网：https://www.python.org/downloads/  
   - 或终端：`brew install python`  
2. （推荐）安装 ffmpeg，朗读停顿更自然：`brew install ffmpeg`  
3. 把整个 `virtual-ip` 文件夹拷到本机  
4. **双击** 文件夹里的 `一键启动.command`  
5. 若提示「无法打开 / 来自未识别开发者」：  
   - 右键 → 打开 → 仍要打开  
   - 或：系统设置 → 隐私与安全性 → 仍要打开  
6. 等终端出现「启动后浏览器会自动打开」，浏览器会进工厂页  

停止：在弹出的终端窗口按 `Ctrl+C`，再回车关掉窗口。

等价命令（不双击）：

```bash
cd /path/to/virtual-ip
./start.sh
```

---

## Windows：双击 `start.bat`

1. 安装 [Python 3.10+](https://www.python.org/downloads/)，勾选 **Add python.exe to PATH**  
2. （推荐）另装 [ffmpeg](https://ffmpeg.org/download.html) 并加入 PATH  
3. 双击 `start.bat`  
4. 浏览器打开 http://127.0.0.1:8091/  

---

## 第一次会慢一点

脚本会自动：

- 创建 `.venv`
- 安装 `requirements.txt`
- 没有 `.env` 时从示例复制一份  
- 启动服务并尝试打开浏览器  

之后再双击会快很多。

---

## 和 Docker 怎么选

- **不想装 Docker** → 用本页双击启动  
- **已经会 Docker、想环境干净可复制** → [DOCKER.md](DOCKER.md)  
- **自己改代码** → `make install` + `make dev`

---

## 常见问题

| 现象 | 处理 |
|------|------|
| 提示没有 Python | 按上文安装 3.10+，关掉终端重开再双击 |
| Mac 双击闪退 | 用「右键 → 打开」；或终端里跑 `./start.sh` 看报错 |
| 端口被占用 | 可能上次没关干净；关掉旧终端，或结束占用 8091 的进程 |
| 能打开页面但没声音/很机械 | 正常可用；装 ffmpeg 后重启可改善停顿与气口 |
| 合成失败（网络） | 需能访问微软语音；或以后在 `.env` 改用其它 TTS |
