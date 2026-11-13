# Paradox-HyperEngine ⚡

> **Industrial-Grade High-Concurrency Multi-Segmented Download Engine with Native Hardware Acceleration & Pure-Python Fallback.**

[![CI](https://github.com/i-am-paradox/Paradox-HyperEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/i-am-paradox/Paradox-HyperEngine/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Engine](https://img.shields.io/badge/engine-Multi--Segmented-orange.svg)]()
[![Quality](https://img.shields.io/badge/quality-production--grade-purple.svg)]()

---

## ⚡ Overview

**Paradox-HyperEngine** is a high-performance network transfer engine designed to bypass single-stream bandwidth throttling, CDN connection limits, and network latency bottlenecks. 

By splitting network payloads into **up to 16 concurrent HTTP Range chunks** and managing asynchronous byte-offset streaming, HyperEngine achieves near-wire-speed downloads.

```
                  ┌─────────────────────────────────────────┐
                  │       Target Remote Asset / CDN         │
                  └────────────────────┬────────────────────┘
                                       │
                      ┌────────────────┴────────────────┐
                      │    Paradox-HyperEngine Core     │
                      └────────────────┬────────────────┘
                                       │
             ┌─────────────────────────┴─────────────────────────┐
             ▼                                                   ▼
   [ Native Acceleration ]                             [ Resilient Fallback ]
   • aria2c Subprocess Controller                      • Pure-Python Multithread Engine
   • 16-Way Segmented Sockets                          • Dynamic HTTP Range Chunking
   • Zero-Copy mmap + 64MB Buffer                      • Sparse-File Offset Concurrency
             │                                                   │
             └─────────────────────────┬─────────────────────────┘
                                       │
                                       ▼
                       ┌───────────────────────────────┐
                       │   Local Storage / Vault FS    │
                       └───────────────────────────────┘
```

---

## 🚀 Key Features

- **Dual-Engine Hybrid Architecture**:
  - **Tier 1 (Native Engine)**: Auto-detects and unleashes system `aria2c` with optimized tuning (`-x 16`, `-s 16`, `-k 1M`, `--disk-cache=64M`, `--enable-mmap=true`).
  - **Tier 2 (Pure-Python Fallback)**: If `aria2c` is not present in the environment, seamlessly switches to an internal multi-threaded HTTP Range-request engine with pre-allocated sparse files.
- **Atomic Checksum Enforcement**: Pass expected `sha256` to ensure 100% cryptographic data integrity.
- **Smart Connection Pooling**: Exponential backoff, socket reuse, and automatic 429 rate-limit avoidance.
- **Batch Processing Queue**: Concurrency-bounded queue manager for mass asset harvesting.
- **Rich CLI & Modern Python SDK**: Full-featured command-line utility with real-time speedometers and progress bars, alongside an idiomatic Python API.

---

## 📦 Installation

```bash
# Clone the repository
git clone https://github.com/i-am-paradox/Paradox-HyperEngine.git
cd Paradox-HyperEngine

# Install locally
pip install -e .
```

---

## 🛠️ CLI Usage

### 1. Download a Single File
```bash
hyperengine download "https://example.com/huge-archive.tar.gz" -o archive.tar.gz -c 16
```

### 2. Verify SHA-256 Checksum on the Fly
```bash
hyperengine download "https://example.com/asset.iso" --sha256 "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
```

### 3. Run Mass Batch Downloads
```bash
hyperengine batch urls.txt -d ./downloads -j 4
```

### 4. System Diagnostics
```bash
hyperengine doctor
```

---

## 💻 Python SDK Usage

### Simple Functional Download
```python
from hyper_engine import download

saved_path = download(
    url="https://speed.cloudflare.com/__down?bytes=104857600",
    dest="./cloudflare_100mb.bin",
    connections=16,
)
print(f"Downloaded to: {saved_path}")
```

### Advanced Engine Instance with Progress Callback
```python
from hyper_engine import HyperEngine, format_bytes, format_speed

engine = HyperEngine(prefer_native=True, max_connections=16)


def on_progress(downloaded, total, speed):
    pct = (downloaded / total * 100) if total > 0 else 0
    print(
        f"\rProgress: {pct:.1f}% ({format_bytes(downloaded)}/{format_bytes(total)}) @ {format_speed(speed)}",
        end="",
    )


saved = engine.download(
    url="https://example.com/video.mp4", dest="./video.mp4", on_progress=on_progress
)
```

### Batch Downloads
```python
from hyper_engine import HyperEngine

engine = HyperEngine()

urls = [
    "https://example.com/part1.mp4",
    "https://example.com/part2.mp4",
    "https://example.com/part3.mp4",
]

results = engine.download_batch(urls, dest_dir="./media_vault", max_concurrency=4)
for url, path in results.items():
    print(f"{url} -> {path}")
```

---

## 🧪 Running Tests

```bash
python3 -m unittest discover -s tests
```

---

## 🛡️ License

MIT License. Crafted with precision by **i-am-paradox**.
