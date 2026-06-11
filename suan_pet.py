"""桌面宠物「蒜」— 一只趴在屏幕边上的长毛白猫。

功能：眼睛跟随鼠标、眨眼、呼吸起伏、随机伸懒腰、久不动鼠标会犯困打盹、
左键拖动、右键菜单（伸懒腰/打盹/大小/点击穿透/退出）、系统托盘常驻。
"""
import json
import math
import random
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF, QSettings
from PyQt6.QtGui import (
    QAction, QColor, QGuiApplication, QIcon, QImage, QLinearGradient,
    QPainter, QPainterPath, QPen, QPixmap, QCursor, QRadialGradient,
)
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

if getattr(sys, "frozen", False):
    ROOT = Path(sys._MEIPASS)          # PyInstaller 打包后的资源目录
else:
    ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"

SIZES = {"小": 100, "中": 130, "大": 175}
HEADROOM = 1.10          # 窗口高出素材的比例，给伸懒腰留空间
SLEEP_AFTER = 90.0       # 鼠标静止多少秒后犯困
FPS = 30


def ease(t: float) -> float:
    return t * t * (3 - 2 * t)


class SuanPet(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("SuanPet", "SuanPet")
        self.rig = json.loads((ASSETS / "rig.json").read_text())
        self.src_w, self.src_h = self.rig["size"]

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("蒜")

        # 动画状态
        self.eye_dx = self.eye_dy = 0.0          # 当前眼珠偏移（显示坐标）
        self.blink = 0.0                          # 0 睁眼 1 闭眼
        self._blink_t0 = -1.0
        self._next_blink = time.time() + random.uniform(2, 5)
        self.breath_phase = 0.0
        self.tail_phase = random.uniform(0, 6.28)
        self._tail_buf = None
        self._stretch_t0 = -1.0
        self._next_stretch = time.time() + random.uniform(20, 45)
        self.sleeping = False
        self._manual_sleep = False
        self._last_mouse = QCursor.pos()
        self._last_mouse_t = time.time()
        self._glance = None                       # 发呆时随机瞟一眼
        self._next_glance = 0.0
        self._drag_off = None

        size_name = self.settings.value("size", "中")
        self.load_assets(SIZES.get(size_name, 320))
        self.restore_position()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000 // FPS)

        self.make_tray()

    # ---------- 素材与布局 ----------

    def load_assets(self, disp_w: int) -> None:
        self.scale = disp_w / self.src_w
        s = self.scale
        base = QPixmap(str(ASSETS / self.rig.get("body", self.rig["image"])))
        self.sprite_w = disp_w
        self.sprite_h = round(self.src_h * s)
        self.base = base.scaled(
            self.sprite_w, self.sprite_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.tail_pm = None
        self.x_off = 0
        self.right_off = 0
        self.top_extra = 0
        if "tail" in self.rig:
            t = self.rig["tail"]
            self.tail_pivot = (t["pivot"][0] * s, t["pivot"][1] * s)
            tail_len = t["len"] * s                # 显示坐标的尾长
            f = tail_len / t["asset_h"]            # 素材像素 → 显示像素
            pm = QPixmap(str(ASSETS / t["vert"]))
            # 2 倍超采样渲染尾巴，缩回后切片接缝低于一个像素
            self.tail_pm = pm.scaled(
                round(pm.width() * f * 2), round(pm.height() * f * 2),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            self.tail_ax = t["axis_x"] * f * 2
            # 钟摆 ±45°：左右各需 len*sin45 + 半个尾宽 的空间
            reach = tail_len * 0.74 + self.tail_pm.width() * 0.5
            self.x_off = max(0, round(reach - self.tail_pivot[0]))
            self.right_off = max(0, round(
                self.tail_pivot[0] + reach - self.src_w * s))
            # 竖直时尾尖高出锚点 len，再留弯曲余量
            self.top_extra = round(tail_len - self.tail_pivot[1] + 30 * s)
        self.eyes = {}
        for name, e in self.rig["eyes"].items():
            ball = QPixmap(str(ASSETS / e["ball"]))
            br = round(e["ball_r"] * s)
            lid = QPixmap(str(ASSETS / e["lid"]))
            lw = round(lid.width() * s)
            lh = round(lid.height() * s)
            self.eyes[name] = {
                "cx": e["cx"] * s, "cy": e["cy"] * s,
                "rx": e["rx"] * s * 0.92, "ry": e["ry"] * s * 0.92,
                "ball": ball.scaled(br * 2, br * 2,
                                    Qt.AspectRatioMode.IgnoreAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation),
                "br": br,
                "lid": lid.scaled(lw, lh,
                                  Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation),
            }
        # 眼珠最大偏移与眼睛大小成比例（克制一点，大角度容易露馅）
        avg_rx = sum(e["rx"] for e in self.rig["eyes"].values()) / 2
        avg_ry = sum(e["ry"] for e in self.rig["eyes"].values()) / 2
        self.max_ex = avg_rx * 0.20 * s
        self.max_ey = avg_ry * 0.15 * s
        self.setFixedSize(
            self.sprite_w + self.x_off + self.right_off,
            round(self.sprite_h * HEADROOM) + self.top_extra)

    def restore_position(self) -> None:
        pos = self.settings.value("pos")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if pos is not None:
            self.move(pos)
        else:
            self.move(screen.right() - self.width() - 60,
                      screen.bottom() - self.height() + 1)

    # ---------- 托盘与菜单 ----------

    def make_tray(self) -> None:
        icon = QIcon(self.base.scaled(
            64, 64, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip("蒜")
        self.tray.setContextMenu(self.build_menu(tray=True))
        self.tray.show()

    def build_menu(self, tray: bool = False) -> QMenu:
        m = QMenu(self)
        a = QAction("伸个懒腰", m)
        a.triggered.connect(self.start_stretch)
        m.addAction(a)

        sleep_label = "叫醒蒜" if self.sleeping else "让蒜打个盹"
        a = QAction(sleep_label, m)
        a.triggered.connect(self.toggle_sleep)
        m.addAction(a)
        m.addSeparator()

        size_menu = m.addMenu("大小")
        for label in SIZES:
            act = QAction(label, size_menu)
            act.triggered.connect(lambda _, l=label: self.set_size(l))
            size_menu.addAction(act)

        a = QAction("点击穿透（托盘菜单可恢复）", m)
        a.triggered.connect(self.enable_click_through)
        m.addAction(a)
        if tray:
            a = QAction("取消点击穿透", m)
            a.triggered.connect(self.disable_click_through)
            m.addAction(a)
        m.addSeparator()
        a = QAction("退出", m)
        a.triggered.connect(QApplication.quit)
        m.addAction(a)
        return m

    def set_size(self, label: str) -> None:
        self.settings.setValue("size", label)
        bottom = self.y() + self.height()
        self.load_assets(SIZES[label])
        self.move(self.x(), bottom - self.height())

    def enable_click_through(self) -> None:
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, True)
        self.show()

    def disable_click_through(self) -> None:
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, False)
        self.show()

    def toggle_sleep(self) -> None:
        self._manual_sleep = not self.sleeping
        self.sleeping = not self.sleeping
        if not self.sleeping:
            self._last_mouse_t = time.time()
        self.tray.setContextMenu(self.build_menu(tray=True))

    def start_stretch(self) -> None:
        if self._stretch_t0 < 0:
            self._stretch_t0 = time.time()

    # ---------- 交互 ----------

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag_off = ev.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, ev):
        if self._drag_off is not None:
            self.move(ev.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, ev):
        if self._drag_off is not None:
            self._drag_off = None
            self.settings.setValue("pos", self.pos())

    def mouseDoubleClickEvent(self, ev):
        self.start_stretch()

    def contextMenuEvent(self, ev):
        self.build_menu().exec(ev.globalPos())

    # ---------- 动画主循环 ----------

    def tick(self):
        now = time.time()
        cursor = QCursor.pos()

        # 困意判定
        if cursor != self._last_mouse:
            self._last_mouse = cursor
            self._last_mouse_t = now
            if self.sleeping and not self._manual_sleep:
                self.sleeping = False
                self.tray.setContextMenu(self.build_menu(tray=True))
        elif not self.sleeping and now - self._last_mouse_t > SLEEP_AFTER:
            self.sleeping = True
            self.tray.setContextMenu(self.build_menu(tray=True))

        # 眼珠目标
        if self.sleeping:
            tx, ty = 0.0, self.max_ey * 0.6
        elif self._glance is not None:
            tx, ty = self._glance[:2]
            if now > self._glance[2]:
                self._glance = None
        else:
            eye = self.eyes["left"]
            origin = self.mapToGlobal(QPoint(
                round((self.eyes["left"]["cx"] + self.eyes["right"]["cx"]) / 2),
                round(eye["cy"] + self.height() - self.sprite_h)))
            dx = cursor.x() - origin.x()
            dy = cursor.y() - origin.y()
            tx = self.max_ex * math.tanh(dx / 500)
            ty = self.max_ey * math.tanh(dy / 400)
            # 鼠标发呆时偶尔随机瞟一眼
            if now - self._last_mouse_t > 8 and now > self._next_glance:
                self._glance = (random.uniform(-1, 1) * self.max_ex,
                                random.uniform(-0.6, 0.8) * self.max_ey,
                                now + random.uniform(1.2, 2.5))
                self._next_glance = now + random.uniform(5, 12)

        k = 0.22
        self.eye_dx += (tx - self.eye_dx) * k
        self.eye_dy += (ty - self.eye_dy) * k

        # 眨眼
        if self._blink_t0 < 0 and now >= self._next_blink and not self.sleeping:
            self._blink_t0 = now
            self._next_blink = now + random.uniform(2.5, 7.0)
        blink_anim = 0.0
        if self._blink_t0 >= 0:
            t = now - self._blink_t0
            if t < 0.10:
                blink_anim = ease(t / 0.10)
            elif t < 0.25:
                blink_anim = 1 - ease((t - 0.10) / 0.15)
            else:
                self._blink_t0 = -1.0
        base_lid = 0.78 if self.sleeping else 0.0
        target = max(base_lid, blink_anim)
        self.blink += (target - self.blink) * (0.5 if self.sleeping else 0.9)

        # 呼吸（睡着时更慢更深）
        self.breath_phase += (2 * math.pi / (5.2 if self.sleeping else 3.4)) / FPS
        # 尾巴慢摆（睡着时更慢）
        self.tail_phase += (2 * math.pi / (10.0 if self.sleeping else 7.0)) / FPS

        # 伸懒腰
        if (self._stretch_t0 < 0 and now >= self._next_stretch
                and not self.sleeping):
            self._stretch_t0 = now
        if self._stretch_t0 >= 0 and now - self._stretch_t0 > 2.4:
            self._stretch_t0 = -1.0
            self._next_stretch = now + random.uniform(25, 70)

        self.update()

    # ---------- 绘制 ----------

    def stretch_amount(self) -> float:
        if self._stretch_t0 < 0:
            return 0.0
        t = time.time() - self._stretch_t0
        if t < 0.9:
            return ease(t / 0.9)
        if t < 1.5:
            return 1.0
        return max(0.0, 1 - ease((t - 1.5) / 0.9))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)

        breath = 0.012 * math.sin(self.breath_phase)
        st = self.stretch_amount()
        sy = 1 + breath + 0.07 * st
        sx = 1 + breath * 0.4 - 0.02 * st

        w, h = self.width(), self.height()
        # 以底边中点为锚缩放，伸懒腰时向上长
        p.translate(w / 2, h)
        p.scale(sx, sy)
        p.translate(-w / 2, -h)
        top = h - self.sprite_h
        # 尾巴连续曲线切片：曲率 κ(u)=K·sin(φ-Λu) 沿尾长积分成平滑 S 形，
        # 尾根先发力、波浪传到尾尖；60 片薄切片相邻角差<1°，无可见接缝。
        # K 取值使尾尖扫幅约 ±45°。
        if self.tail_pm is not None:
            amp = 0.5 if self.sleeping else 1.0
            M = 140
            K = 128 * amp   # 曲率总幅度：尾尖相对身体中线扫约 ±45°
            LAM = 2.52
            pm = self.tail_pm
            ph = pm.height()
            step = ph / M
            # 2 倍超采样缓冲，覆盖尾巴活动区
            buf_w = self.width() * 2
            buf_h = round((top + self.tail_pivot[1]) * 2 + 40)
            if (self._tail_buf is None
                    or self._tail_buf.width() != buf_w
                    or self._tail_buf.height() != buf_h):
                self._tail_buf = QImage(
                    buf_w, buf_h, QImage.Format.Format_ARGB32_Premultiplied)
            self._tail_buf.fill(Qt.GlobalColor.transparent)
            tp = QPainter(self._tail_buf)
            tp.setRenderHints(QPainter.RenderHint.Antialiasing
                              | QPainter.RenderHint.SmoothPixmapTransform)
            tp.translate((self.x_off + self.tail_pivot[0]) * 2,
                         (top + self.tail_pivot[1]) * 2)
            for i in range(M):
                u = (i + 0.5) / M
                # 根部 24% 几乎不弯（茎部藏在身体后），鞭甩从中段开始
                env = min(1.0, (u / 0.24) ** 2)
                tp.rotate(K / M * env
                          * math.sin(self.tail_phase - LAM * u))
                # 重叠量要盖住凸侧扇形张开的缝（∝ 离转轴最远距离×单片转角）
                src_y = ph - (i + 1) * step
                tp.drawPixmap(
                    QRectF(-self.tail_ax, -step - 3.0,
                           pm.width(), step + 6.0),
                    pm,
                    QRectF(0, src_y - 3.0, pm.width(), step + 6.0))
                tp.translate(0, -step)
            tp.end()
            p.drawImage(
                QRectF(0, 0, buf_w / 2, buf_h / 2),
                self._tail_buf,
                QRectF(0, 0, buf_w, buf_h))
        p.drawPixmap(self.x_off, round(top), self.base)

        for e in self.eyes.values():
            cx, cy = e["cx"] + self.x_off, e["cy"] + top
            path = QPainterPath()
            path.addEllipse(QPointF(cx, cy), e["rx"], e["ry"])
            p.save()
            p.setClipPath(path)
            # 眼球
            p.drawPixmap(
                round(cx - e["br"] + self.eye_dx),
                round(cy - e["br"] + self.eye_dy),
                e["ball"])
            p.restore()
            # 眼皮：真实毛发纹理贴图从上方滑下来
            if self.blink > 0.02:
                lid = e["lid"]
                lid_bottom = cy - e["ry"] + self.blink * 2.3 * e["ry"]
                p.drawPixmap(round(cx - lid.width() / 2),
                             round(lid_bottom - lid.height()), lid)
                # 闭眼线：眼皮快闭合时浮现一道柔和的暗弧
                if self.blink > 0.55:
                    a = int(170 * (self.blink - 0.55) / 0.45)
                    pen = QPen(QColor(118, 86, 62, a))
                    pen.setWidthF(max(1.6, e["ry"] * 0.10))
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    arc_ry = e["ry"] * 0.9
                    arc = QRectF(cx - e["rx"] * 0.9,
                                 lid_bottom - 2 * arc_ry,
                                 e["rx"] * 1.8, 2 * arc_ry)
                    p.drawArc(arc, 225 * 16, 90 * 16)
        p.end()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pet = SuanPet()
    pet.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
