# 蒜 · 桌面宠物 🐱

蒜是一只真实存在的长毛白猫，这是它的电子分身——一个趴在你桌面上的小程序。

**领养入口：https://chenyuxinehab.github.io/suan-pet/**

## 它会做什么

- 眼睛跟着你的鼠标转
- 眨眼、呼吸起伏、随机伸懒腰
- 像真猫一样从尾根发力、波浪式地摇尾巴（±45° 钟摆）
- 鼠标静止 90 秒后睡着，动一下就醒
- 左键拖动、双击伸懒腰、右键菜单（大小／打盹／点击穿透／退出）

## 本地运行（开发）

```bash
python3 -m venv venv && venv/bin/pip install PyQt6
venv/bin/python suan_pet.py
```

素材重建：`tools/cutout.py`（抠图）和 `tools/prep_eyes.py`（眼睛/尾巴装配），
依赖 pillow、numpy、scipy、rembg。

## 打包

推一个 `v*` 标签，GitHub Actions 会自动打包 Mac（.app）和 Windows（.exe）版本并发布到 Releases。
