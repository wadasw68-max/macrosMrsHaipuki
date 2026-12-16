# This is a Windows/Tkinter Roblox gameplay macro. Keep existing UI, configuration,
# template matching, placement/upgrading, mode selection, and logging behavior intact
# when reviewing/refactoring. CAPTCHA is detected only; user must solve it manually.

# === ЧАСТЬ 1 ===
import os
import sys
import json
import time
import math
import random
import threading
import ctypes
import warnings
import tkinter as tk

warnings.filterwarnings("ignore")

import cv2
import numpy as np
import mss
from PIL import Image, ImageTk
import customtkinter as ctk
import win32gui
import win32con
import win32api
import win32clipboard
import keyboard
import mouse

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

IMG_DIR = os.path.join(BASE_DIR, "Images")
MAP_PATH = os.path.join(IMG_DIR, "map_tower.png")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# === Фиксированные размеры (одинаковы на всех мониторах / DPI / разрешениях) ===
APP_W, APP_H = 1360, 890          # размер окна программы
VIEW_W, VIEW_H = 828, 675         # размер игрового viewport ("дырки" под Roblox)
HOLE_X, HOLE_Y = 74, 39           # смещение viewport внутри окна приложения
GAME_W, GAME_H = 828, 675         # эталонное разрешение: в нём заданы все координаты кликов/ROI

os.makedirs(IMG_DIR, exist_ok=True)


class WinController:
    @staticmethod
    def get_roblox_hwnd():
        target = 0

        def enum_cb(hwnd, _):
            nonlocal target
            if target != 0 or not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            cls = win32gui.GetClassName(hwnd)
            if title == "Roblox" or cls == "WINDOWSCLIENT":
                l, t, r, b = win32gui.GetClientRect(hwnd)
                if (r - l) > 200 and (b - t) > 200:
                    target = hwnd

        win32gui.EnumWindows(enum_cb, None)
        return target

    @staticmethod
    def get_client_rect(hwnd):
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        sx, sy = win32gui.ClientToScreen(hwnd, (0, 0))
        l, t, r, b = win32gui.GetClientRect(hwnd)
        w = r - l
        h = b - t
        if w <= 0 or h <= 0:
            return None
        return (sx, sy, w, h)

    @staticmethod
    def _get_hole_box(app_root):
        app_root.update_idletasks()
        top_hwnd = ctypes.windll.user32.GetParent(app_root.winfo_id()) or app_root.winfo_id()
        rl, rt, rr, rb = win32gui.GetWindowRect(top_hwnd)
        rw = rr - rl
        rh = rb - rt
        if hasattr(app_root, "viewport_hole"):
            vh = app_root.viewport_hole
            vh_hwnd = vh.winfo_id()
            vl, vt, vr, vb = win32gui.GetWindowRect(vh_hwnd)
            hx = (vl - rl) + 2
            hy = (vt - rt) + 2
            hw = (vr - vl) - 4
            hh = (vb - vt) - 4
            # Hole должен быть фиксированного размера и целиком помещаться в окне:
            # иначе на других мониторах/DPI Tk возвращает урезанные размеры.
            if hw > 100 and hh > 100 and hx >= 0 and hy >= 0 and hx + hw <= rw and hy + hh <= rh:
                return (rl, rt, rw, rh, hx, hy, hw, hh)
        return (rl, rt, rw, rh, HOLE_X, HOLE_Y, VIEW_W, VIEW_H)
# === ЧАСТЬ 2 ===
    @staticmethod
    def align_windows(app_root, strip_border=True, topmost=True):
        if getattr(app_root, "current_tab", "main") == "actions":
            WinController.set_map_mode(app_root, True)
            return

        hwnd = WinController.get_roblox_hwnd()
        rl, rt, rw, rh, hx, hy, hw, hh = WinController._get_hole_box(app_root)
        top_hwnd = ctypes.windll.user32.GetParent(app_root.winfo_id()) or app_root.winfo_id()

        rgn_outer = ctypes.windll.gdi32.CreateRectRgn(0, 0, rw, rh)
        rgn_inner = ctypes.windll.gdi32.CreateRectRgn(hx, hy, hx + hw, hy + hh)
        ctypes.windll.gdi32.CombineRgn(rgn_outer, rgn_outer, rgn_inner, win32con.RGN_DIFF)
        ctypes.windll.gdi32.DeleteObject(rgn_inner)
        ctypes.windll.user32.SetWindowRgn(top_hwnd, rgn_outer, True)

        if not hwnd:
            return
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            if strip_border:
                style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
                style &= ~(win32con.WS_CAPTION | win32con.WS_THICKFRAME | win32con.WS_MINIMIZEBOX | win32con.WS_MAXIMIZEBOX | win32con.WS_SYSMENU)
                win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style)
            # Фиксируем КЛИЕНТСКУЮ область окна Roblox строго в GAME_W x GAME_H,
            # независимо от монитора/DPI/рамки — все координаты кликов эталонные.
            cx, cy = rl + hx, rt + hy
            cl, ct, cr, cb = win32gui.GetClientRect(hwnd)
            cw, ch = max(1, cr - cl), max(1, cb - ct)
            wr_l, wr_t, wr_r, wr_b = win32gui.GetWindowRect(hwnd)
            off_x = (wr_r - wr_l - cw) // 2
            off_y = wr_t - ct
            target_w = GAME_W + 2 * off_x
            target_h = GAME_H + abs(off_y) + off_x
            z_order = win32con.HWND_TOPMOST if topmost else win32con.HWND_NOTOPMOST
            win32gui.SetWindowPos(
                hwnd,
                z_order,
                cx - off_x,
                cy - off_y,
                target_w,
                target_h,
                win32con.SWP_FRAMECHANGED | win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
            )
            if topmost:
                win32gui.SetWindowPos(
                    top_hwnd,
                    win32con.HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
                )
        except Exception:
            pass

    @staticmethod
    def set_map_mode(app_root, is_map):
        hwnd = WinController.get_roblox_hwnd()
        top_hwnd = ctypes.windll.user32.GetParent(app_root.winfo_id()) or app_root.winfo_id()
        if is_map:
            ctypes.windll.user32.SetWindowRgn(top_hwnd, 0, True)
            if hwnd:
                try:
                    win32gui.SetWindowPos(
                        hwnd,
                        win32con.HWND_NOTOPMOST,
                        0,
                        0,
                        0,
                        0,
                        win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
                    )
                except Exception:
                    pass
            try:
                app_root.attributes("-topmost", True)
                app_root.lift()
                win32gui.SetForegroundWindow(top_hwnd)
            except Exception:
                pass
        else:
            WinController.align_windows(app_root, strip_border=True, topmost=True)

    @staticmethod
    def restore_roblox():
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
            style |= win32con.WS_OVERLAPPEDWINDOW
            win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style)
            ctypes.windll.user32.SetWindowRgn(hwnd, 0, True)
            win32gui.SetWindowPos(
                hwnd,
                win32con.HWND_NOTOPMOST,
                100,
                60,
                1150,
                740,
                win32con.SWP_FRAMECHANGED | win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
            )
        except Exception:
            pass

    @staticmethod
    def focus_roblox(hwnd):
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            fg = win32gui.GetForegroundWindow()
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            fg_tid = ctypes.windll.user32.GetWindowThreadProcessId(fg, None) if fg else 0
            if fg_tid and fg_tid != cur_tid:
                ctypes.windll.user32.AttachThreadInput(cur_tid, fg_tid, True)
            win32gui.SetForegroundWindow(hwnd)
            if fg_tid and fg_tid != cur_tid:
                ctypes.windll.user32.AttachThreadInput(cur_tid, fg_tid, False)
        except Exception:
            pass

    @staticmethod
    def _send_mouse_abs(sx, sy, flags):
        sw = max(1, win32api.GetSystemMetrics(0) - 1)
        sh = max(1, win32api.GetSystemMetrics(1) - 1)
        ax = int(sx * 65535 / sw)
        ay = int(sy * 65535 / sh)
        win32api.mouse_event(win32con.MOUSEEVENTF_ABSOLUTE | flags, ax, ay, 0, 0)

    @staticmethod
    def _raw_click_rel(hwnd, rx, ry):
        rect = WinController.get_client_rect(hwnd)
        if not rect:
            return
        sx, sy, cw, ch = rect
        # Нормализация координат из эталонного разрешения GAME_W x GAME_H
        # в фактический размер клиентской области окна Roblox.
        # При корректном align_windows (cw==GAME_W) масштаб равен 1.0.
        fx = rx * cw / float(GAME_W)
        fy = ry * ch / float(GAME_H)
        tx, ty = sx + int(round(fx)), sy + int(round(fy))
        WinController.focus_roblox(hwnd)
        WinController._send_mouse_abs(tx, ty, win32con.MOUSEEVENTF_MOVE)
        time.sleep(0.05)
        win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 1, 0, 0, 0)
        time.sleep(0.03)
        WinController._send_mouse_abs(tx, ty, win32con.MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.08)
        WinController._send_mouse_abs(tx, ty, win32con.MOUSEEVENTF_LEFTUP)

    @staticmethod
    def is_player_profile_open(hwnd):
        rect = WinController.get_client_rect(hwnd)
        if not rect:
            return False
        wx, wy, ww, wh = rect
        if ww < 760 or wh < 200:
            return False
        # Точка проверяется в эталонных координатах, масштабируется под фактический размер окна
        px = int(723 * ww / float(GAME_W))
        py = int(117 * wh / float(GAME_H))
        with mss.mss() as sct:
            mon = {"left": wx + px, "top": wy + py, "width": 24, "height": 20}
            raw = np.array(sct.grab(mon))
        roi = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
        b, g, r = cv2.split(roi)
        red_px = int(np.count_nonzero((r > 180) & (g < 75) & (b < 75)))
        white_x = int(np.count_nonzero((r > 215) & (g > 215) & (b > 215)))
        return red_px >= 140 and white_x >= 18

    @staticmethod
    def click_rel(hwnd, rx, ry):
        WinController._raw_click_rel(hwnd, rx, ry)
        if (int(rx), int(ry)) != (733, 126):
            time.sleep(0.08)
            if WinController.is_player_profile_open(hwnd):
                WinController._raw_click_rel(hwnd, 733, 126)
                time.sleep(0.08)

    @staticmethod
    def key_down(vk):
        scan = win32api.MapVirtualKey(vk, 0)
        win32api.keybd_event(vk, scan, 0, 0)

    @staticmethod
    def key_up(vk):
        scan = win32api.MapVirtualKey(vk, 0)
        win32api.keybd_event(vk, scan, win32con.KEYEVENTF_KEYUP, 0)

    @staticmethod
    def key_press(vk, hold=0.05):
        WinController.key_down(vk)
        time.sleep(hold)
        WinController.key_up(vk)
# === ЧАСТЬ 3 ===
class VisionEngine:
    def __init__(self):
        self.sct = mss.MSS()

    @staticmethod
    def _load_bgr(path):
        try:
            pil_im = Image.open(path).convert("RGB")
            return cv2.cvtColor(np.array(pil_im), cv2.COLOR_RGB2BGR)
        except Exception:
            return None

    def grab_roblox(self, hwnd):
        rect = WinController.get_client_rect(hwnd)
        if not rect:
            return None
        wx, wy, ww, wh = rect
        # Кадр всегда приводится к эталонному размеру GAME_W x GAME_H,
        # поэтому шаблоны и ROI работают одинаково на любом мониторе.
        mon = {"left": wx, "top": wy, "width": ww, "height": wh}
        raw = np.array(self.sct.grab(mon))
        img = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
        if (ww, wh) != (GAME_W, GAME_H):
            img = cv2.resize(img, (GAME_W, GAME_H), interpolation=cv2.INTER_AREA)
        return img

    def find_template(self, hwnd, name, threshold=0.80):
        base, _ = os.path.splitext(name)

        if base == "yes":
            hit_yes = self.find_yes_button(hwnd)
            if hit_yes is not None:
                yx, yy = hit_yes
                return (yx, yy, 0.99)
        elif base == "play":
            hit_play = self.find_play_button(hwnd)
            if hit_play is not None:
                px, py = hit_play
                return (px, py, 0.99)

        path = ""
        for ext in (".png", ".jpg", ".jpeg", ".bmp"):
            cand = os.path.join(IMG_DIR, base + ext)
            if os.path.exists(cand):
                path = cand
                break
        if not path:
            return None

        haystack = self.grab_roblox(hwnd)
        needle = self._load_bgr(path)
        if haystack is None or needle is None:
            return None
        hh, hw = haystack.shape[:2]
        nh, nw = needle.shape[:2]
        if nh > hh or nw > hw:
            return None

        res = cv2.matchTemplate(haystack, needle, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val >= threshold:
            mx, my = max_loc
            return (mx + nw // 2, my + nh // 2, round(float(max_val), 3))
        return None

    def _match_tpl_in_roi(self, roi, tpl_names, thresh=0.72, grayscale=False):
        if roi is None or roi.size == 0:
            return None
        rh, rw = roi.shape[:2]
        roi_cmp = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if grayscale else roi
        for tpl in tpl_names:
            base, _ = os.path.splitext(tpl)
            for ext in (".png", ".jpg", ".jpeg", ".bmp"):
                cand = os.path.join(IMG_DIR, base + ext)
                if os.path.exists(cand):
                    needle = self._load_bgr(cand)
                    if needle is not None:
                        nh, nw = needle.shape[:2]
                        if nh <= rh and nw <= rw:
                            ndl_cmp = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY) if grayscale else needle
                            res = cv2.matchTemplate(roi_cmp, ndl_cmp, cv2.TM_CCOEFF_NORMED)
                            _, max_val, _, max_loc = cv2.minMaxLoc(res)
                            if max_val >= thresh:
                                mx, my = max_loc
                                return (mx + nw // 2, my + nh // 2)
                    break
        return None

    def find_yes_button(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 304), max(0, 40)
        x2, y2 = min(hw, 520), min(hh, 134)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, ("yes",), 0.72)
        if hit is not None:
            hx, hy = hit
            return (x1 + hx, y1 + hy)

        roi_top = img[max(0, 42):min(hh, 96), max(0, 315):min(hw, 510)]
        if roi_top.size == 0:
            return None
        bt, gt, rt = cv2.split(roi_top)
        dark_panel = int(np.count_nonzero((rt < 58) & (gt < 58) & (bt < 65)))
        if dark_panel < 1900:
            return None

        roi_yes = img[max(0, 93):min(hh, 126), max(0, 322):min(hw, 388)]
        roi_no = img[max(0, 93):min(hh, 126), max(0, 432):min(hw, 498)]
        if roi_yes.size == 0 or roi_no.size == 0:
            return None

        by, gy, ry = cv2.split(roi_yes)
        green_btn = int(np.count_nonzero((gy > 155) & (ry < 105) & (by < 80)))
        white_txt = int(np.count_nonzero((ry > 205) & (gy > 205) & (by > 205)))

        bn, gn, rn = cv2.split(roi_no)
        red_btn = int(np.count_nonzero((rn > 155) & (gn < 90) & (bn < 90)))

        if green_btn >= 280 and white_txt >= 30 and red_btn >= 280:
            return (354, 109)
        return None

    def find_play_button(self, hwnd):
        if self.find_yes_button(hwnd) is not None:
            return None

        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 35), max(0, 250)
        x2, y2 = min(hw, 160), min(hh, 370)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None
        hit = self._match_tpl_in_roi(roi, ("play",), 0.78)
        if hit is not None:
            hx, hy = hit
            return (x1 + hx, y1 + hy)
        b, g, r = cv2.split(roi)
        cyan_pad = (g > 185) & (b > 185) & (r < 95)
        white_txt = (r > 225) & (g > 225) & (b > 225)
        if int(np.count_nonzero(cyan_pad)) > 450 and int(np.count_nonzero(white_txt)) > 90:
            ys, xs = np.where(cyan_pad)
            return (x1 + int(np.mean(xs)), y1 + int(np.mean(ys)))
        return None

    def is_unit_panel_open(self, hwnd, ui_pts):
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]

        roi_upg_btn = img[max(0, 370):min(hh, 525), max(0, 145):min(hw, 275)]
        has_upg_btn = False
        if roi_upg_btn.size > 0:
            b, g, r = cv2.split(roi_upg_btn)
            green_btn = int(np.count_nonzero((g > 120) & (r < 95) & (b < 80)))
            if green_btn > 180:
                has_upg_btn = True

        ax1, ay1 = max(0, 145), max(0, 345)
        ax2, ay2 = min(hw, 285), min(hh, 505)
        has_auto_tpl = self._match_tpl_in_roi(img[ay1:ay2, ax1:ax2], ("auto_off", "auto_on"), 0.68, grayscale=True) is not None

        if not (has_upg_btn or has_auto_tpl):
            return False

        x1, y1 = max(0, 5), max(0, 192)
        x2, y2 = min(hw, 293), min(hh, 427)
        roi_upg = img[y1:y2, x1:x2]
        if roi_upg.size > 0:
            gold_mask = self._gold_text_mask(roi_upg)
            if int(np.count_nonzero(gold_mask)) >= 45:
                return True
        return has_auto_tpl

    def grab_unit_portrait(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 48), max(0, 265)
        x2, y2 = min(hw, 135), min(hh, 385)
        if x2 <= x1 or y2 <= y1:
            return None
        return img[y1:y2, x1:x2].copy()
# === ЧАСТЬ 4A ===
    @staticmethod
    def _gold_text_mask(bgr_img):
        b, g, r = cv2.split(bgr_img)
        r_i = r.astype(np.int16)
        g_i = g.astype(np.int16)
        b_i = b.astype(np.int16)
        mask = (r_i > 145) & (g_i > 105) & ((r_i - b_i) > 45) & ((g_i - b_i) > 25)
        return (mask.astype(np.uint8)) * 255

    def grab_upg_badge(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 138), max(0, 225)
        x2, y2 = min(hw, 208), min(hh, 385)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None
        mask = self._gold_text_mask(roi)
        mh, mw = mask.shape[:2]
        row_sums = np.sum(mask > 0, axis=1)
        if len(row_sums) < 14:
            return None
        win_sums = np.convolve(row_sums, np.ones(14, dtype=int), mode="valid")
        best_y = int(np.argmax(win_sums))
        if int(win_sums[best_y]) < 20:
            return None
        by1 = max(0, best_y - 2)
        by2 = min(mh, best_y + 16)
        bx1 = max(0, 172 - x1)
        bx2 = min(mw, 206 - x1)
        return mask[by1:by2, bx1:bx2].copy()

    def is_upgrade_button_maxed(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]
        roi_btn = img[max(0, 370):min(hh, 418), max(0, 145):min(hw, 275)]
        if roi_btn.size == 0:
            return False
        b, g, r = cv2.split(roi_btn)
        green_px = int(np.count_nonzero((g > 130) & (r < 95)))
        red_max_px = int(np.count_nonzero((r > 165) & (g < 75) & (b < 75)))
        return green_px < 120 and red_max_px > 90

    def find_upg_level(self, hwnd, target_lvl):
        badge = self.grab_upg_badge(hwnd)
        if badge is None:
            return False
        tpl_path = os.path.join(IMG_DIR, f"upg_{int(target_lvl)}.png")
        if not os.path.exists(tpl_path):
            return False
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]
        roi = img[max(0, 220):min(hh, 390), max(0, 135):min(hw, 215)]
        if roi.size == 0:
            return False
        return self._match_tpl_in_roi(roi, (f"upg_{int(target_lvl)}",), 0.78) is not None

    def find_ability_off_in_box(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 285), max(0, 250)
        x2, y2 = min(hw, 395), min(hh, 395)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, ("ability_off",), 0.58, grayscale=True)
        if hit is not None:
            hx, hy = hit
            return (x1 + hx, y1 + hy)
        return (333, 333)

    def _find_in_rect(self, hwnd, tpl_name, x1, y1, x2, y2, color_mode="none", thresh=0.76):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        rx1, ry1 = max(0, x1 - 8), max(0, y1 - 8)
        rx2, ry2 = min(hw, x2 + 8), min(hh, y2 + 8)
        roi = img[ry1:ry2, rx1:rx2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, (tpl_name,), thresh)
        if hit is not None:
            hx, hy = hit
            return (rx1 + hx, ry1 + hy)

        b, g, r = cv2.split(roi)
        if color_mode == "green_next":
            mask = (g > 175) & (r < 95) & (b < 60)
            white_txt = (r > 220) & (g > 220) & (b > 220)
            if int(np.count_nonzero(mask)) >= 900 and int(np.count_nonzero(white_txt)) >= 55:
                ys, xs = np.where(mask)
                return (rx1 + int(np.mean(xs)), ry1 + int(np.mean(ys)))
        elif color_mode == "yellow_floor":
            mask = (r > 210) & (g > 165) & (b < 50)
            if int(np.count_nonzero(mask)) > 1500:
                ys, xs = np.where(mask)
                return (rx1 + int(np.mean(xs)), ry1 + int(np.mean(ys)))
        return None

    def find_daily_claim_in_box(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        # Область кнопки Claim в окне ежедневных наград: (373, 416) - (453, 439)
        x1, y1 = max(0, 373), max(0, 416)
        x2, y2 = min(hw, 453), min(hh, 439)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, ("claim",), 0.72, grayscale=True)
        if hit is not None:
            return (413, 427)

        b, g, r = cv2.split(roi)
        g_i = g.astype(np.int16)
        r_i = r.astype(np.int16)
        b_i = b.astype(np.int16)
        green_btn = int(np.count_nonzero((g_i > 160) & ((g_i - r_i) > 55) & ((g_i - b_i) > 65)))
        white_txt = int(np.count_nonzero((r > 210) & (g > 210) & (b > 210)))
        if green_btn >= 450 and white_txt >= 55:
            return (413, 427)
        return None

    def find_next_in_box(self, hwnd):
        return self._find_in_rect(hwnd, "next", 275, 385, 388, 452, "green_next", 0.72)

    def find_next_floor_in_box(self, hwnd):
        return self._find_in_rect(hwnd, "next_floor", 417, 103, 603, 152, "yellow_floor", 0.75)

    def find_return_to_lobby_in_box(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 224), max(0, 115)
        x2, y2 = min(hw, 402), min(hh, 149)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, ("return_to_lobby", "return_lobby"), 0.70)
        if hit is not None:
            return (315, 126)

        b, g, r = cv2.split(roi)
        g_i = g.astype(np.int16)
        r_i = r.astype(np.int16)
        b_i = b.astype(np.int16)
        green_btn = int(np.count_nonzero((g_i > 160) & ((g_i - r_i) > 55) & ((g_i - b_i) > 65)))
        white_txt = int(np.count_nonzero((r > 205) & (g > 205) & (b > 205)))
        if green_btn >= 850 and white_txt >= 90:
            return (315, 126)
        return None

    def is_defeat_visible(self, hwnd):
        if self.find_next_in_box(hwnd) is None:
            return False

        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]
        roi = img[max(0, 235):min(hh, 315), max(0, 220):min(hw, 440)]
        if roi.size == 0:
            return False

        if self._match_tpl_in_roi(roi, ("defeat",), 0.72) is not None:
            return True

        b, g, r = cv2.split(roi)
        red_text = (r > 205) & (g < 45) & (b < 45)
        return int(np.count_nonzero(red_text)) > 450
# === ЧАСТЬ 4B ===
    def is_misty_stages_open(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]

        # 1) Поиск по шаблону Images\misty_stages.png с авто-обрезкой лишних чёрных полей вокруг букв
        tpl_path = ""
        for ext in (".png", ".jpg", ".jpeg", ".bmp"):
            cand = os.path.join(IMG_DIR, "misty_stages" + ext)
            if os.path.exists(cand):
                tpl_path = cand
                break

        if tpl_path:
            needle = self._load_bgr(tpl_path)
            if needle is not None:
                nh_raw, nw_raw = needle.shape[:2]
                # Отрезаем правые 6% шаблона (уголок крестика)
                crop_w = max(20, int(nw_raw * 0.94))
                needle_clean = needle[:, :crop_w]
                ndl_gray = cv2.cvtColor(needle_clean, cv2.COLOR_BGR2GRAY)

                # Авто-обрезка чёрного фона вокруг самих букв 'Misty Village Stages'
                ys, xs = np.where(ndl_gray > 75)
                if len(xs) > 30 and len(ys) > 8:
                    x_min, x_max = max(0, int(xs.min()) - 2), min(ndl_gray.shape[1], int(xs.max()) + 3)
                    y_min, y_max = max(0, int(ys.min()) - 2), min(ndl_gray.shape[0], int(ys.max()) + 3)
                    ndl_gray = ndl_gray[y_min:y_max, x_min:x_max]

                img_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                nh, nw = ndl_gray.shape[:2]
                for scale in (1.0, 0.92, 0.85, 0.78, 0.72, 1.08, 1.15):
                    sw, sh = int(nw * scale), int(nh * scale)
                    if sw < 40 or sh < 10 or sw > hw or sh > hh:
                        continue
                    resized = cv2.resize(ndl_gray, (sw, sh), interpolation=cv2.INTER_AREA)
                    res = cv2.matchTemplate(img_gray, resized, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, _ = cv2.minMaxLoc(res)
                    if float(max_val) >= 0.78:
                        return True
                return False

        # 2) Резервный поиск (только если файла misty_stages.png нет): белое 'Misty Village' + оранжевое 'Stages' на тёмном фоне
        b, g, r = cv2.split(img)
        white_mask = ((r > 225) & (g > 225) & (b > 225)).astype(np.uint8)
        orange_mask = ((r > 220) & (g > 120) & (g < 190) & (b < 60)).astype(np.uint8)
        dark_mask = ((r < 35) & (g < 35) & (b < 45)).astype(np.uint8)

        win_h = 30
        if hh > win_h:
            w_rows = np.convolve(np.sum(white_mask, axis=1), np.ones(win_h, dtype=int), mode="valid")
            o_rows = np.convolve(np.sum(orange_mask, axis=1), np.ones(win_h, dtype=int), mode="valid")
            d_rows = np.convolve(np.sum(dark_mask, axis=1), np.ones(win_h, dtype=int), mode="valid")
            both = (w_rows >= 450) & (o_rows >= 180) & (o_rows <= 850) & (d_rows >= 6500)
            if np.any(both):
                return True

        return False

    def is_night_locked_warning_visible(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]
        roi = img[max(0, 408):min(hh, 438), max(0, 250):min(hw, 575)]
        if roi.size == 0:
            return False
        b, g, r = cv2.split(roi)
        red_warn = int(np.count_nonzero((r > 185) & (g < 65) & (b < 65)))
        return red_warn >= 90

    def detect_misty_stage_target(self, hwnd):
        if self.is_night_locked_warning_visible(hwnd):
            return ("day", (334, 359))

        img = self.grab_roblox(hwnd)
        if img is None:
            return ("day", (334, 359))
        hh, hw = img.shape[:2]

        roi_night_btn = img[max(0, 344):min(hh, 376), max(0, 445):min(hw, 535)]
        if roi_night_btn.size == 0:
            return ("day", (334, 359))

        b, g, r = cv2.split(roi_night_btn)
        b_i = b.astype(np.int16)
        r_i = r.astype(np.int16)

        vivid_blue = int(np.count_nonzero((b_i > 125) & ((b_i - r_i) > 40)))
        white_txt = int(np.count_nonzero((r > 195) & (g > 195) & (b > 195)))

        if vivid_blue >= 220 and white_txt >= 35:
            return ("night", (485, 359))
        return ("day", (334, 359))

    def find_select_in_box(self, hwnd):
        if self.is_misty_stages_open(hwnd):
            return None

        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 340), max(0, 440)
        x2, y2 = min(hw, 455), min(hh, 500)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        hit = self._match_tpl_in_roi(roi, ("select",), 0.68, grayscale=True)
        if hit is not None:
            hx, hy = hit
            return (x1 + hx, y1 + hy)

        b, g, r = cv2.split(roi)
        green_btn = int(np.count_nonzero((g > 155) & (r < 125) & (b < 95)))
        white_txt = int(np.count_nonzero((r > 205) & (g > 205) & (b > 205)))
        if green_btn >= 420 and white_txt >= 55:
            return (393, 470)
        return None

    def find_find_match_button(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return None
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 390), max(0, 300)
        x2, y2 = min(hw, 560), min(hh, 510)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return None

        tpl_path = ""
        for ext in (".png", ".jpg", ".jpeg", ".bmp"):
            cand = os.path.join(IMG_DIR, "find_match" + ext)
            if os.path.exists(cand):
                tpl_path = cand
                break

        if tpl_path:
            needle = self._load_bgr(tpl_path)
            if needle is not None:
                roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                ndl_gray = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY)
                rh, rw = roi_gray.shape[:2]
                nh, nw = ndl_gray.shape[:2]
                best_val = 0.0
                best_pt = None
                for scale in (1.0, 0.9, 0.8, 0.72, 0.65, 1.1):
                    sw, sh = int(nw * scale), int(nh * scale)
                    if sw < 20 or sh < 20 or sw > rw or sh > rh:
                        continue
                    resized = cv2.resize(ndl_gray, (sw, sh), interpolation=cv2.INTER_AREA)
                    res = cv2.matchTemplate(roi_gray, resized, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, max_loc = cv2.minMaxLoc(res)
                    if max_val > best_val:
                        best_val = float(max_val)
                        best_pt = (x1 + max_loc[0] + sw // 2, y1 + max_loc[1] + sh // 2)
                if best_val >= 0.66 and best_pt is not None:
                    return best_pt

        b, g, r = cv2.split(roi)
        cyan_magnifier = (g > 190) & (b > 190) & (r < 90)
        white_text = (r > 215) & (g > 215) & (b > 215)
        dark_navy = (r < 25) & (g < 45) & (b > 20) & (b < 95)

        if (
            int(np.count_nonzero(cyan_magnifier)) >= 200
            and int(np.count_nonzero(white_text)) >= 80
            and int(np.count_nonzero(dark_navy)) >= 700
        ):
            ys, xs = np.where(cyan_magnifier | white_text)
            return (x1 + int(np.mean(xs)), y1 + int(np.mean(ys)))
        return None

    def is_join_matchmaking_visible(self, hwnd):
        return self.find_find_match_button(hwnd) is not None

    def is_captcha_visible(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return False
        hh, hw = img.shape[:2]
        roi_btns = img[max(0, 395):min(hh, 465), max(0, 225):min(hw, 580)]
        if roi_btns.size == 0:
            return False
        b, g, r = cv2.split(roi_btns)
        green_sub = int(np.count_nonzero((g > 165) & (r < 120) & (b < 85)))
        red_can = int(np.count_nonzero((r > 170) & (g < 85) & (b < 85)))
        if green_sub < 400 or red_can < 400:
            return False
        roi_dig = img[max(0, 300):min(hh, 368), max(0, 237):min(hw, 594)]
        if roi_dig.size == 0:
            return False
        bd, gd, rd = cv2.split(roi_dig)
        green_digits = int(np.count_nonzero((gd > 150) & (rd < 135) & (bd < 135)))
        return green_digits > 55
# === ЧАСТЬ 4C ===
    @staticmethod
    def _build_digit_templates():
        glyphs = {
            "0": [
                "00111100",
                "01100110",
                "11000011",
                "11000111",
                "11001111",
                "11011011",
                "11110011",
                "11100011",
                "11000011",
                "11000011",
                "01100110",
                "00111100",
            ],
            "1": [
                "00001110",
                "01111110",
                "11101110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
                "00001110",
            ],
            "2": [
                "01111100",
                "11000110",
                "11000011",
                "00000011",
                "00000110",
                "00001100",
                "00011000",
                "00110000",
                "01100000",
                "11000000",
                "11111111",
                "11111111",
            ],
            "3": [
                "01111100",
                "11000110",
                "00000011",
                "00000011",
                "00011110",
                "00011110",
                "00000011",
                "00000011",
                "00000011",
                "11000011",
                "11000110",
                "01111100",
            ],
            "4": [
                "00001110",
                "00011110",
                "00110110",
                "01100110",
                "11000110",
                "11000110",
                "11111111",
                "11111111",
                "00000110",
                "00000110",
                "00000110",
                "00000110",
            ],
            "5": [
                "11111110",
                "11111110",
                "11000000",
                "11000000",
                "11111100",
                "11111110",
                "00000011",
                "00000011",
                "00000011",
                "11000011",
                "11000110",
                "01111100",
            ],
            "6": [
                "00011110",
                "00110000",
                "01100000",
                "11000000",
                "11011100",
                "11100110",
                "11000011",
                "11000011",
                "11000011",
                "11000011",
                "01100110",
                "00111100",
            ],
            "7": [
                "11111111",
                "11111111",
                "00000011",
                "00000110",
                "00000110",
                "00001100",
                "00001100",
                "00011000",
                "00011000",
                "00110000",
                "00110000",
                "00110000",
            ],
            "8": [
                "01111100",
                "11000110",
                "11000110",
                "11000110",
                "01111100",
                "01111100",
                "11000110",
                "11000110",
                "11000110",
                "11000110",
                "11000110",
                "01111100",
            ],
            "9": [
                "00111100",
                "01100110",
                "11000011",
                "11000011",
                "11000011",
                "01100111",
                "00111011",
                "00000011",
                "00000110",
                "00001100",
                "00011000",
                "01110000",
            ],
        }
        templates = {}
        for d, rows in glyphs.items():
            arr = np.array([[255 if ch == "1" else 0 for ch in r] for r in rows], dtype=np.uint8)
            templates[d] = cv2.resize(arr, (32, 48), interpolation=cv2.INTER_NEAREST)
        return templates

    @staticmethod
    def _analyze_holes(char_bin):
        padded = cv2.copyMakeBorder(char_bin, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=0)
        inv = cv2.bitwise_not(padded)
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(inv, connectivity=4)
        bg_label = int(labels.item(0, 0))
        holes_info = []
        for lbl in range(1, num_labels):
            if lbl == bg_label:
                continue
            area = int(stats.item(lbl, cv2.CC_STAT_AREA))
            if area >= 15:
                cx = float(centroids.item(lbl, 0))
                cy = float(centroids.item(lbl, 1))
                holes_info.append((cy, cx, area))
        holes_info.sort(key=lambda item: item)
        return holes_info

    @staticmethod
    def _distinguish_zero_and_eight(norm_bin, holes_info):
        if len(holes_info) >= 2:
            first_h, *_, last_h = holes_info
            top_cy, top_cx, _ = first_h
            bot_cy, bot_cx, _ = last_h
            dx = bot_cx - top_cx
            if dx >= 2.2:
                return "0"

        def row_span(y1, y2):
            band = norm_bin[y1:y2, :]
            _, xs = np.where(band > 0)
            return float(xs.max() - xs.min()) if len(xs) > 0 else 32.0

        top_w = row_span(8, 16)
        mid_w = row_span(21, 27)
        bot_w = row_span(32, 40)
        waist_indent = ((top_w + bot_w) * 0.5) - mid_w

        upper_right = int(np.count_nonzero(norm_bin[16:22, 18:25] > 0))
        lower_left = int(np.count_nonzero(norm_bin[26:32, 7:14] > 0))
        upper_left = int(np.count_nonzero(norm_bin[16:22, 7:14] > 0))
        lower_right = int(np.count_nonzero(norm_bin[26:32, 18:25] > 0))
        diag_bias = (upper_right + lower_left) - (upper_left + lower_right)

        if waist_indent >= 2.2 and diag_bias <= 4:
            return "8"
        if diag_bias >= 5 or waist_indent < 1.5:
            return "0"
        return "8"

    def read_captcha_code(self, hwnd):
        img = self.grab_roblox(hwnd)
        if img is None:
            return ""
        hh, hw = img.shape[:2]
        x1, y1 = max(0, 237), max(0, 300)
        x2, y2 = min(hw, 594), min(hh, 368)
        roi = img[y1:y2, x1:x2]
        if roi.size == 0:
            return ""

        up = cv2.resize(roi, (0, 0), fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        b, g, r = cv2.split(up)
        g_i = g.astype(np.int16)
        r_i = r.astype(np.int16)
        b_i = b.astype(np.int16)

        mask = ((g_i > 165) & ((g_i - r_i) > 55) & ((g_i - b_i) > 55)).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))

        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        boxes = []
        for i in range(1, num_labels):
            bx = int(stats.item(i, cv2.CC_STAT_LEFT))
            by = int(stats.item(i, cv2.CC_STAT_TOP))
            bw = int(stats.item(i, cv2.CC_STAT_WIDTH))
            bh = int(stats.item(i, cv2.CC_STAT_HEIGHT))
            area = int(stats.item(i, cv2.CC_STAT_AREA))
            if bh >= 36 and bw >= 12 and area >= 320:
                boxes.append((bx, by, bw, bh))

        if not boxes:
            return ""

        boxes.sort(key=lambda item: item)
        if not hasattr(self, "_digit_tpls"):
            self._digit_tpls = self._build_digit_templates()

        digits = []
        for bx, by, bw, bh in boxes:
            char_bin = mask[by:by + bh, bx:bx + bw]
            holes_info = self._analyze_holes(char_bin)
            holes = len(holes_info)

            norm = cv2.resize(char_bin, (32, 48), interpolation=cv2.INTER_AREA)
            _, norm_bin = cv2.threshold(norm, 127, 255, cv2.THRESH_BINARY)

            if holes >= 2:
                digits.append(self._distinguish_zero_and_eight(norm_bin, holes_info))
                continue

            if holes == 1:
                candidates = ("4", "6", "9", "0")
                best_digit = "6"
                best_score = -999.0
                first_h, *_ = holes_info
                hole_y, _, _ = first_h
                for d_str in candidates:
                    tpl = self._digit_tpls[d_str]
                    res = cv2.matchTemplate(norm_bin, tpl, cv2.TM_CCOEFF_NORMED)
                    score = float(res.item(0, 0))
                    if d_str == "6" and hole_y > 33.0:
                        score += 0.25
                    elif d_str == "9" and hole_y < 31.0:
                        score += 0.25
                    if score > best_score:
                        best_score = score
                        best_digit = d_str
                digits.append(best_digit)
                continue

            bot_left_empty = int(np.count_nonzero(norm_bin[18:48, 0:13] > 0))
            right_stem = int(np.count_nonzero(norm_bin[12:48, 15:30] > 0))
            if bot_left_empty <= 12 and right_stem >= 260:
                digits.append("1")
                continue

            candidates = ("1", "2", "3", "4", "5", "7")
            best_digit = "2"
            best_score = -999.0
            for d_str in candidates:
                tpl = self._digit_tpls[d_str]
                res = cv2.matchTemplate(norm_bin, tpl, cv2.TM_CCOEFF_NORMED)
                score = float(res.item(0, 0))
                if score > best_score:
                    best_score = score
                    best_digit = d_str

            digits.append(best_digit)

        return "".join(digits)
# === ЧАСТЬ 5 ===
class MacroRunner:
    def __init__(self, app):
        self.app = app
        self.vision = VisionEngine()
        self.running = False
        self.paused = False
        self.thread = None
        self.wins = 0
        self.losses = 0
        self.start_time = 0.0
        self.current_mode_index = 0
        self.mode_runs_done = 0
        self.in_lobby_phase = False
        self._last_claim_scan = 0.0
        self._claiming_now = False

    def _f3_watchdog(self):
        while self.running:
            if win32api.GetAsyncKeyState(0x72) & 0x8000:
                self.stop()
                return
            time.sleep(0.025)

    def start(self):
        try:
            if self.running:
                return
            hwnd = WinController.get_roblox_hwnd()
            if not hwnd:
                self.app.log("Ошибка: Окно Roblox не найдено! Открой Roblox.")
                return
            if getattr(self.app, "current_tab", "main") == "actions":
                self.app.switch_tab("main")
            WinController.align_windows(self.app, strip_border=True, topmost=True)
            self.running = True
            self.paused = False
            self.start_time = time.time()
            self.current_mode_index = int(self.app.active_mode_idx)
            self.mode_runs_done = 0
            self.in_lobby_phase = False
            self._last_claim_scan = 0.0
            self._claiming_now = False
            self.app.set_status("RUNNING")
            gm = self._get_current_gamemode()
            self.app.log(f"Макрос запущен! Старт с режима #{self.current_mode_index + 1}: {gm}")
            threading.Thread(target=self._f3_watchdog, daemon=True).start()
            self.thread = threading.Thread(target=self._safe_loop, daemon=True)
            self.thread.start()
        except Exception as exc:
            self.running = False
            self.app.log(f"Ошибка запуска: {exc}")

    def _safe_loop(self):
        try:
            self._loop()
        except Exception as exc:
            self.app.log(f"Ошибка в цикле макроса: {exc}")
        finally:
            if self.running:
                self.stop()

    def _get_current_mode_obj(self):
        if not self.app.modes:
            return None
        if self.current_mode_index >= len(self.app.modes):
            self.current_mode_index = 0
        return self.app.modes[self.current_mode_index]

    def _get_current_gamemode(self):
        m = self._get_current_mode_obj()
        return m.get("gamemode", "Misty Village Stage") if m else "Misty Village Stage"

    def _get_current_units(self):
        if self.app.modes and 0 <= self.current_mode_index < len(self.app.modes):
            if self.current_mode_index == self.app.active_mode_idx:
                return list(self.app.units)
            return list(self.app.modes[self.current_mode_index].get("units", []))
        return list(self.app.units)

    def toggle_pause(self):
        if not self.running:
            return
        self.paused = not self.paused
        self.app.set_status("PAUSED" if self.paused else "RUNNING")
        self.app.log("Макрос на паузе." if self.paused else "Макрос возобновлён.")

    def stop(self):
        was_running = self.running
        self.running = False
        self.paused = False
        self.in_lobby_phase = False
        for vk in (0x57, 0x41, 0x53, 0x44, 0x11):
            try:
                WinController.key_up(vk)
            except Exception:
                pass
        self.app.set_status("STOPPED")
        if was_running:
            self.app.log("Макрос остановлен.")

    def check_and_claim_daily(self, hwnd=None):
        """
        Безопасно проверяет кнопку Claim в (373, 416) - (453, 439) во время нахождения в лобби
        (до нажатия Submit или входа в катку), делает паузу с двойной перепроверкой и жмёт (413, 427).
        """
        if not self.in_lobby_phase or self._claiming_now or not self.running:
            return
        if hwnd is None:
            hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return
        if self.vision.find_daily_claim_in_box(hwnd) is None:
            return

        self._claiming_now = True
        try:
            time.sleep(0.35)
            if not self.running or not self.in_lobby_phase:
                return
            if self.vision.find_daily_claim_in_box(hwnd) is None:
                return
            time.sleep(0.35)
            if not self.running or not self.in_lobby_phase:
                return
            if self.vision.find_daily_claim_in_box(hwnd) is not None:
                self.app.log("Ежедневная награда подтверждена -> жму Claim (413, 427)...")
                WinController.click_rel(hwnd, 413, 427)
                time.sleep(0.75)
                WinController.click_rel(hwnd, 6, 6)
                time.sleep(0.35)
        finally:
            self._claiming_now = False

    def smart_sleep(self, sec):
        end = time.time() + sec
        while time.time() < end:
            if win32api.GetAsyncKeyState(0x72) & 0x8000:
                self.stop()
                return False
            if not self.running:
                return False
            if self.paused:
                time.sleep(0.05)
                end += 0.05
                continue
            if self.in_lobby_phase and not self._claiming_now:
                now = time.time()
                if now - self._last_claim_scan >= 1.2:
                    self._last_claim_scan = now
                    self.check_and_claim_daily()
            time.sleep(0.015)
        return self.running

    def _confirm_action(self, check_fn, pause_total=0.8):
        half = max(0.15, pause_total * 0.5)
        if not self.smart_sleep(half):
            return None
        res1 = check_fn()
        if not res1:
            return None
        if not self.smart_sleep(half):
            return None
        res2 = check_fn()
        return res2 if res2 else None
# === ЧАСТЬ 6A_1 ===
    def _reset_camera(self, hwnd):
        if not WinController.get_client_rect(hwnd):
            return
        self.app.log("Настраиваю камеру (вид сверху через первое лицо)...")
        WinController.focus_roblox(hwnd)
        WinController.click_rel(hwnd, 6, 6)
        if not self.smart_sleep(0.15):
            return
        for _ in range(18):
            if not self.running:
                return
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, 120, 0)
            time.sleep(0.025)
        if not self.smart_sleep(0.2):
            return
        for _ in range(28):
            if not self.running:
                return
            win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, 30, 0, 0)
            time.sleep(0.02)
        if not self.smart_sleep(0.2):
            return
        for _ in range(24):
            if not self.running:
                return
            win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, -120, 0)
            time.sleep(0.025)
        self.smart_sleep(0.75)

    def _walk_precise_wait(self, sec):
        if sec <= 0:
            return self.running
        target_end = time.perf_counter() + sec
        while True:
            if win32api.GetAsyncKeyState(0x72) & 0x8000:
                self.stop()
                return False
            if not self.running:
                return False
            if self.paused:
                p_start = time.perf_counter()
                while self.paused and self.running:
                    if win32api.GetAsyncKeyState(0x72) & 0x8000:
                        self.stop()
                        return False
                    time.sleep(0.02)
                target_end += (time.perf_counter() - p_start)
                continue
            rem = target_end - time.perf_counter()
            if rem <= 0:
                break
            time.sleep(min(0.005, rem))
        return self.running

    def _play_mode_walkthrough(self):
        cur_mode = self._get_current_mode_obj()
        walk_events = cur_mode.get("walkthrough", []) if cur_mode else []
        if not walk_events:
            return True

        self.app.log(f"Режим #{self.current_mode_index + 1}: воспроизвожу записанную проходку ({len(walk_events)} событий)...")
        prev_rec = getattr(self, "_rec_handling", False)
        prev_lobby = getattr(self, "in_lobby_phase", False)
        self._rec_handling = True
        self.in_lobby_phase = False
        pressed_vks = set()
        try:
            for ev in walk_events:
                if not self.running:
                    break
                dt = float(ev.get("dt", 0.0))
                if dt > 0:
                    if not self._walk_precise_wait(dt):
                        break
                vk = int(ev.get("vk", 0))
                act = ev.get("act", "down")
                if act == "down":
                    WinController.key_down(vk)
                    pressed_vks.add(vk)
                elif act == "up":
                    WinController.key_up(vk)
                    pressed_vks.discard(vk)
        finally:
            self._rec_handling = prev_rec
            self.in_lobby_phase = prev_lobby
            for vk in list(pressed_vks):
                try:
                    WinController.key_up(vk)
                except Exception:
                    pass
        return self.running

    def _prepare_floor_view(self, hwnd):
        WinController.focus_roblox(hwnd)
        if not self.smart_sleep(0.5):
            return False
        WinController.click_rel(hwnd, 24, 650)
        if not self.smart_sleep(1.0):
            return False
        tpx, tpy = self.app.ui_pts.get("Teleport", (548, 470))
        WinController.click_rel(hwnd, tpx, tpy)
        if not self.smart_sleep(1.0):
            return False
        clx, cly = self.app.ui_pts.get("CloseSet", (613, 147))
        WinController.click_rel(hwnd, clx, cly)
        if not self.smart_sleep(0.9):
            return False

        if WinController.is_player_profile_open(hwnd):
            self.app.log("Окно игрока открыто — закрываю крестиком (733, 126)...")
            WinController._raw_click_rel(hwnd, 733, 126)
            if not self.smart_sleep(0.4):
                return False

        self._reset_camera(hwnd)
        if not self.running:
            return False

        if not self._play_mode_walkthrough():
            return False

        clicked_yes = False
        self.app.log("Vote Start: жму Yes и жду полного исчезновения окна (до 60 сек)...")
        yes_deadline = time.time() + 60.0
        while self.running and time.time() < yes_deadline:
            yes = self.vision.find_template(hwnd, "yes", 0.72)
            if yes is not None:
                if not clicked_yes:
                    confirmed_yes = self._confirm_action(lambda: self.vision.find_template(hwnd, "yes", 0.72), 0.7)
                    if confirmed_yes is not None:
                        yx, yy, _ = confirmed_yes
                        self.app.log(f"Vote Start: подтверждено -> жму Yes ({yx}, {yy})...")
                        WinController.click_rel(hwnd, yx, yy)
                        clicked_yes = True
                if not self.smart_sleep(1.0):
                    return False
            else:
                if not self.smart_sleep(1.0):
                    return False
                if self.vision.find_template(hwnd, "yes", 0.72) is None:
                    self.app.log("Окно Vote start (Yes) закрылось! Начинаю расстановку.")
                    break

        return self.running
# === ЧАСТЬ 6A_2 ===
    def _respawn_in_lobby(self, hwnd):
        self.app.log("Перезапускаю телепорт в лобби: Play -> Misty Village...")
        WinController.focus_roblox(hwnd)
        WinController.click_rel(hwnd, 6, 6)
        if not self.smart_sleep(0.35):
            return False
        play = self._confirm_action(lambda: self.vision.find_template(hwnd, "play", 0.78), 0.7)
        if play is not None:
            px, py, _ = play
            WinController.click_rel(hwnd, px, py)
        else:
            px, py = self.app.ui_pts.get("Play", (93, 325))
            WinController.click_rel(hwnd, px, py)
        if not self.smart_sleep(0.85):
            return False
        WinController.click_rel(hwnd, 408, 358)
        if not self.smart_sleep(2.8):
            return False
        WinController.focus_roblox(hwnd)
        WinController.click_rel(hwnd, 6, 6)
        return self.smart_sleep(0.35)

    def _walk_to_misty_portal(self, hwnd):
        for walk_try in range(1, 4):
            if not self.running:
                return False
            if self.vision.is_misty_stages_open(hwnd):
                break

            self.app.log(f"Misty Village Stage [подход {walk_try}]: иду вправо (D) к порталу...")
            WinController.key_down(0x44)
            if not self.smart_sleep(1.45):
                WinController.key_up(0x44)
                return False
            WinController.key_up(0x44)

            if not self.smart_sleep(0.15):
                return False

            self.app.log("Иду назад (S) до появления надписи Misty Village Stages...")
            WinController.key_down(0x53)
            walk_deadline = time.time() + 2.5
            while time.time() < walk_deadline and self.running:
                if win32api.GetAsyncKeyState(0x72) & 0x8000:
                    WinController.key_up(0x53)
                    self.stop()
                    return False
                if self.vision.is_misty_stages_open(hwnd):
                    break
                time.sleep(0.06)
            WinController.key_up(0x53)

            if self.vision.is_misty_stages_open(hwnd):
                break

            WinController.key_press(0x45)
            if not self.smart_sleep(0.35):
                return False
            if self.vision.is_misty_stages_open(hwnd):
                break

            WinController.key_down(0x44)
            step_deadline = time.time() + 0.55
            while time.time() < step_deadline and self.running:
                if win32api.GetAsyncKeyState(0x72) & 0x8000:
                    WinController.key_up(0x44)
                    self.stop()
                    return False
                if self.vision.is_misty_stages_open(hwnd):
                    break
                time.sleep(0.06)
            WinController.key_up(0x44)

            if not self.vision.is_misty_stages_open(hwnd) and self.running:
                WinController.key_press(0x45)
                if not self.smart_sleep(0.35):
                    return False

        self.app.log("Проверяю появление надписи Misty Village Stages...")
        wait_title_end = time.time() + 3.0
        while self.running and time.time() < wait_title_end:
            if self._confirm_action(lambda: self.vision.is_misty_stages_open(hwnd), 0.7):
                return True
            if not self.smart_sleep(0.25):
                return False
        return False
# === ЧАСТЬ 6A_3 ===
    def _enter_misty_stage_from_lobby(self, hwnd):
        self.in_lobby_phase = True
        for full_attempt in range(1, 7):
            if not self.running:
                return False

            self.in_lobby_phase = True
            self.check_and_claim_daily(hwnd)

            if full_attempt > 1:
                self.app.log(f"Повторная попытка входа в Misty Village Stage (#{full_attempt})...")
                if not self._respawn_in_lobby(hwnd):
                    return False

            if not self._walk_to_misty_portal(hwnd):
                self.app.log("Надпись Misty Village Stages не появилась — перезапускаю Play -> Misty Village.")
                continue

            self.app.log("Надпись Misty Village Stages подтверждена! Проверяю Day / Night...")
            stage_kind, (tx, ty) = self.vision.detect_misty_stage_target(hwnd)
            if not self.smart_sleep(0.45):
                return False
            stage_kind_2, (tx2, ty2) = self.vision.detect_misty_stage_target(hwnd)
            if stage_kind_2 == "night":
                stage_kind, tx, ty = "night", tx2, ty2
            else:
                stage_kind, tx, ty = "day", 334, 359

            if stage_kind == "night":
                self.app.log(f"Night Stages ОТКРЫТ -> жму ({tx}, {ty})...")
                WinController.click_rel(hwnd, tx, ty)
                if not self.smart_sleep(0.95):
                    return False
                if self.vision.is_misty_stages_open(hwnd) or self.vision.is_night_locked_warning_visible(hwnd):
                    self.app.log("Night Stages закрыт -> жму Day Stages (334, 359)...")
                    WinController.click_rel(hwnd, 334, 359)
                    if not self.smart_sleep(0.95):
                        return False
                else:
                    self.app.log("Night Stages открыт! Жму (712, 313) и жду 1 сек перед Select...")
                    WinController.click_rel(hwnd, 712, 313)
                    if not self.smart_sleep(1.0):
                        return False
            else:
                self.app.log(f"Night Stages ЗАКРЫТ -> сразу жму Day Stages ({tx}, {ty})...")
                WinController.click_rel(hwnd, tx, ty)
                if not self.smart_sleep(0.95):
                    return False

            self.app.log("Ищу кнопку Select...")
            stage_pick_time = time.time()
            select_clicked = False

            while self.running and (time.time() - stage_pick_time) < 10.0:
                if self.vision.is_misty_stages_open(hwnd):
                    WinController.click_rel(hwnd, 334, 359)
                    if not self.smart_sleep(0.95):
                        return False
                    continue

                sel_confirmed = self._confirm_action(lambda: self.vision.find_select_in_box(hwnd), 0.75)
                if sel_confirmed is not None:
                    sx, sy = sel_confirmed
                    self.app.log(f"Кнопка Select подтверждена -> жму ({sx}, {sy})...")
                    WinController.click_rel(hwnd, sx, sy)
                    select_clicked = True
                    break

                if not self.smart_sleep(0.35):
                    return False

            if not self.running:
                return False

            if not select_clicked:
                self.app.log("Кнопка Select не появилась — перезапускаю Play -> Misty Village!")
                continue

            self.app.log("Select нажат. Жду 1 сек и ищу Find Match...")
            if not self.smart_sleep(1.0):
                return False

            fm_deadline = time.time() + 6.0
            while self.running and time.time() < fm_deadline:
                if self.vision.is_captcha_visible(hwnd):
                    break
                fm_confirmed = self._confirm_action(lambda: self.vision.find_find_match_button(hwnd), 0.7)
                if fm_confirmed is not None:
                    fx, fy = fm_confirmed
                    self.app.log(f"Кнопка Find Match подтверждена -> жму ({fx}, {fy})...")
                    WinController.click_rel(hwnd, fx, fy)
                    if not self.smart_sleep(1.0):
                        return False
                    break
                if not self.smart_sleep(0.35):
                    return False

            self.app.log("Обрабатываю Captcha (если есть) и жду загрузку карты...")
            captcha_submitted_at = time.time()
            captcha_retry_count = 0

            while self.running:
                if self.vision.find_template(hwnd, "yes", 0.78):
                    self.in_lobby_phase = False
                    self.app.log("Карта загружена! Окно Vote start (Yes) обнаружено.")
                    return True

                if self.vision.is_captcha_visible(hwnd):
                    if not self.smart_sleep(0.85):
                        return False
                    code_1 = self.vision.read_captcha_code(hwnd)
                    if not self.smart_sleep(0.25):
                        return False
                    code_2 = self.vision.read_captcha_code(hwnd)
                    if len(code_1) >= 4 and code_1 == code_2:
                        self.app.log(f"CAPTCHA подтверждена: код [{code_1}]. Жму (413, 390) и ввожу...")
                        WinController.focus_roblox(hwnd)
                        WinController.click_rel(hwnd, 413, 390)
                        if not self.smart_sleep(0.45):
                            return False

                        WinController.key_down(0x11)
                        WinController.key_press(0x41, hold=0.04)
                        WinController.key_up(0x11)
                        time.sleep(0.08)
                        WinController.key_press(0x08, hold=0.04)
                        if not self.smart_sleep(0.25):
                            return False

                        for ch in code_1:
                            if not self.running:
                                return False
                            vk_digit = 0x30 + int(ch)
                            WinController.key_press(vk_digit, hold=0.05)
                            time.sleep(0.09)

                        if not self.smart_sleep(0.45):
                            return False

                        WinController.click_rel(hwnd, 298, 435)
                        self.in_lobby_phase = False
                        captcha_submitted_at = time.time()
                        self.app.log(f"Код [{code_1}] отправлен (Submit). Жду вход на карту...")
                        if not self.smart_sleep(1.4):
                            return False
                    else:
                        self.app.log("CAPTCHA: перепроверяю цифры...")
                        if not self.smart_sleep(0.45):
                            return False
                    continue

                # Если после Submit или Find Match прошло >= 5 сек, а кнопка Select снизу всё ещё видна — повторяем Select -> Find Match
                if captcha_submitted_at > 0.0 and (time.time() - captcha_submitted_at) >= 5.0:
                    sel_again = self._confirm_action(lambda: self.vision.find_select_in_box(hwnd), 0.7)
                    if sel_again is not None:
                        captcha_retry_count += 1
                        if captcha_retry_count > 5:
                            self.app.log("Превышен лимит повторов Select после капчи — перезапускаю Play -> Misty Village.")
                            break
                        sx, sy = sel_again
                        self.app.log(f"Кнопка Select ещё на экране (попытка #{captcha_retry_count}) — жду 2.2 сек от анти-спама и жму ({sx}, {sy})...")
                        if not self.smart_sleep(2.2):
                            return False
                        WinController.click_rel(hwnd, sx, sy)
                        captcha_submitted_at = time.time()
                        if not self.smart_sleep(1.5):
                            return False

                        fm_retry_end = time.time() + 6.0
                        while self.running and time.time() < fm_retry_end:
                            if self.vision.is_captcha_visible(hwnd):
                                break
                            fm_confirmed = self._confirm_action(lambda: self.vision.find_find_match_button(hwnd), 0.7)
                            if fm_confirmed is not None:
                                fx, fy = fm_confirmed
                                self.app.log(f"Кнопка Find Match подтверждена -> жму ({fx}, {fy})...")
                                WinController.click_rel(hwnd, fx, fy)
                                captcha_submitted_at = time.time()
                                if not self.smart_sleep(1.2):
                                    return False
                                break
                            if not self.smart_sleep(0.35):
                                return False
                        continue

                if not self.smart_sleep(0.5):
                    return False

        self.in_lobby_phase = False
        return False
# === ЧАСТЬ 6B ===
    def _enter_lobby_mode(self, hwnd, gm):
        self.in_lobby_phase = True
        self.check_and_claim_daily(hwnd)

        play = self._confirm_action(lambda: self.vision.find_template(hwnd, "play", 0.78), 0.75)
        if not play:
            self.in_lobby_phase = False
            return False
        px, py, _ = play
        self.app.log(f"Лобби: Play подтверждён -> жму ({px}, {py})...")
        WinController.click_rel(hwnd, px, py)
        if not self.smart_sleep(0.85):
            self.in_lobby_phase = False
            return False
        self.app.log("Выбираю Misty Village (408, 358)...")
        WinController.click_rel(hwnd, 408, 358)
        if not self.smart_sleep(2.8):
            self.in_lobby_phase = False
            return False

        WinController.focus_roblox(hwnd)
        WinController.click_rel(hwnd, 6, 6)
        if not self.smart_sleep(0.35):
            self.in_lobby_phase = False
            return False

        if gm == "Misty Village Stage":
            if not self._enter_misty_stage_from_lobby(hwnd):
                self.in_lobby_phase = False
                return False
        else:
            self.app.log("Бегу вперёд до появления View Stages...")
            WinController.key_down(0x57)
            walk_deadline = time.time() + 2.6
            saw_view_stages = False
            while time.time() < walk_deadline and self.running:
                if self.vision.find_template(hwnd, "view_stages", 0.74):
                    saw_view_stages = True
                    break
                time.sleep(0.12)
            WinController.key_up(0x57)

            self.app.log("View Stages обнаружен! Останавливаюсь." if saw_view_stages else "Дошёл до портала (по таймеру).")

            if not self.smart_sleep(0.3):
                self.in_lobby_phase = False
                return False
            WinController.key_press(0x45)
            if not self.smart_sleep(0.4):
                self.in_lobby_phase = False
                return False
            for cx, cy, wait_s in (
                (400, 420, 0.6),
                (283, 529, 1.5),
                (410, 469, 1.5),
                (332, 363, 1.5),
                (242, 391, 1.5),
                (399, 509, 1.25),
            ):
                WinController.click_rel(hwnd, cx, cy)
                if not self.smart_sleep(wait_s):
                    self.in_lobby_phase = False
                    return False
            self.in_lobby_phase = False

        self.app.log("Ожидаю загрузку карты (жду Yes / Vote Start, без авто-остановки)...")
        while self.running:
            if self.vision.find_template(hwnd, "yes", 0.78):
                self.in_lobby_phase = False
                self.app.log("Карта загружена! Кнопка Yes найдена.")
                return True
            if not self.smart_sleep(0.5):
                return False
        self.in_lobby_phase = False
        return False

    def _finish_match_and_return_lobby(self, hwnd, nx, ny):
        self.in_lobby_phase = False
        WinController.click_rel(hwnd, nx, ny)
        if not self.smart_sleep(1.6):
            return

        self.app.log("Забираю награды после матча...")
        for _ in range(3):
            if not self.running:
                return
            WinController.click_rel(hwnd, 6, 6)
            if not self.smart_sleep(0.75):
                return

        self.app.log("Ищу кнопку Return to lobby в (224,115)-(402,149)...")
        clicked_rtl = False
        deadline = time.time() + 25.0
        while self.running and time.time() < deadline:
            rtl = self._confirm_action(lambda: self.vision.find_return_to_lobby_in_box(hwnd), 0.65)
            if rtl is not None:
                self.app.log("Кнопка Return to lobby подтверждена -> жму (315, 126)...")
                WinController.click_rel(hwnd, 315, 126)
                clicked_rtl = True
                if not self.smart_sleep(1.5):
                    return
                if self.vision.find_return_to_lobby_in_box(hwnd) is None:
                    break
            else:
                WinController.click_rel(hwnd, 6, 6)
                if not self.smart_sleep(0.55):
                    return

        if not clicked_rtl:
            WinController.click_rel(hwnd, 315, 126)

        if not self.smart_sleep(4.0):
            return

        self.in_lobby_phase = True
        self.app.log("Ожидаю загрузку лобби и появление кнопки Play...")
        while self.running:
            self.check_and_claim_daily(hwnd)
            play_confirmed = self._confirm_action(lambda: self.vision.find_template(hwnd, "play", 0.78), 0.75)
            if play_confirmed is not None:
                self.app.log("Лобби загружено! Кнопка Play подтверждена.")
                return
            if not self.smart_sleep(0.6):
                return

    def _check_end_stage(self, hwnd, floor_num):
        if self.vision.is_defeat_visible(hwnd):
            self.losses += 1
            self.mode_runs_done += 1
            self.app.log(f"Поражение обнаружено (Всего поражений: {self.losses}). Ищу Next...")
            nx, ny = 331, 425
            for _ in range(15):
                if not self.running:
                    return floor_num, True
                nxt = self._confirm_action(lambda: self.vision.find_next_in_box(hwnd), 0.6)
                if nxt:
                    nx, ny = nxt
                    break
                if not self.smart_sleep(0.35):
                    return 1, True
            self._finish_match_and_return_lobby(hwnd, nx, ny)
            return 1, True

        nf = self._confirm_action(lambda: self.vision.find_next_floor_in_box(hwnd), 0.6)
        if nf:
            fx, fy = nf
            self.wins += 1
            self.app.update_floors(self.wins)
            self.app.log(f"Этаж #{floor_num} пройден! Жму Next Floor ({fx}, {fy})...")
            WinController.click_rel(hwnd, fx, fy)
            self.smart_sleep(1.8)
            return floor_num + 1, True

        nxt = self._confirm_action(lambda: self.vision.find_next_in_box(hwnd), 0.6)
        if nxt:
            nx, ny = nxt
            self.wins += 1
            self.mode_runs_done += 1
            self.app.update_floors(self.wins)
            self.app.log(f"Этап завершён (Побед: {self.wins})! Жму Next ({nx}, {ny})...")
            self._finish_match_and_return_lobby(hwnd, nx, ny)
            return 1, True

        return floor_num, False

    def _loop(self):
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return self.stop()

        WinController.focus_roblox(hwnd)
        WinController.click_rel(hwnd, 6, 6)
        self.smart_sleep(0.25)
        last_afk = time.time()
        gm = self._get_current_gamemode()

        if self.app.use_lobby.get():
            self.in_lobby_phase = True
            self.check_and_claim_daily(hwnd)
            if self.vision.find_template(hwnd, "play", 0.78):
                if not self._enter_lobby_mode(hwnd, gm):
                    self.in_lobby_phase = False
                    return
            self.in_lobby_phase = False
# === ЧАСТЬ 7A_1 ===
        floor_num = 1
        while self.running:
            try:
                self.in_lobby_phase = False
                if self.app.use_afk.get() and time.time() - last_afk > 300:
                    WinController.click_rel(hwnd, 12, 12)
                    last_afk = time.time()

                cur_mode_obj = self._get_current_mode_obj()
                target_runs = int(cur_mode_obj.get("runs", 9999)) if cur_mode_obj else 9999
                if self.mode_runs_done >= target_runs and self.app.modes:
                    self.current_mode_index = (self.current_mode_index + 1) % len(self.app.modes)
                    self.mode_runs_done = 0
                    cur_mode_obj = self._get_current_mode_obj()
                    gm = self._get_current_gamemode()
                    self.app.log(f"Лимит проходов ({target_runs}) выполнен! Переключаюсь на режим #{self.current_mode_index + 1}: {gm}")
                    if self.vision.find_template(hwnd, "play", 0.78):
                        if not self._enter_lobby_mode(hwnd, gm):
                            break

                if self.app.use_lobby.get():
                    self.in_lobby_phase = True
                    self.check_and_claim_daily(hwnd)
                    if self.vision.find_template(hwnd, "play", 0.78):
                        gm = self._get_current_gamemode()
                        if not self._enter_lobby_mode(hwnd, gm):
                            break
                    self.in_lobby_phase = False

                mode_units = self._get_current_units()
                self.app.log(f"=== Режим #{self.current_mode_index + 1} | Этаж #{floor_num}: Подготовка и очередь ({len(mode_units)} действий) ===")
                if not self._prepare_floor_view(hwnd):
                    break

                stage_done = False
                placed_coords = {}
                placed_radius = {}
                placed_portraits = {}
                placed_levels = {}

                def _is_far_from_all_placed(px, py, min_dist=30.0):
                    for ox, oy in placed_coords.values():
                        if math.hypot(px - ox, py - oy) < min_dist:
                            return False
                    return True

                def _grab_money_roi():
                    frame = self.vision.grab_roblox(hwnd)
                    if frame is None:
                        return None
                    fh, fw = frame.shape[:2]
                    roi_m = frame[max(0, 560):min(fh, 592), max(0, 340):min(fw, 485)]
                    if roi_m.size == 0:
                        return None
                    b_m, g_m, r_m = cv2.split(roi_m)
                    money_mask = ((g_m > 165) & (r_m > 120)) | ((r_m > 215) & (g_m > 215) & (b_m > 215))
                    return (money_mask.astype(np.uint8)) * 255

                def _did_money_change(before_m):
                    if before_m is None:
                        return True
                    after_m = _grab_money_roi()
                    if after_m is None or before_m.shape != after_m.shape:
                        return True
                    diff_px = int(np.count_nonzero(cv2.absdiff(before_m, after_m)))
                    return diff_px >= 14
# === ЧАСТЬ 7A_2 ===
                for idx, act in enumerate(mode_units, start=1):
                    if not self.running:
                        break
                    floor_num, stage_done = self._check_end_stage(hwnd, floor_num)
                    if stage_done:
                        break

                    act_id = str(act.get("id", idx))
                    act_name = act.get("name", f"Action {idx}")
                    act_type = act.get("type", "Place Unit")
                    u_upg = int(act.get("upg", 0))
                    u_ab = int(act.get("ability", 0))
                    u_use_skill = int(act.get("use_skill", 0))
                    u_auto = int(act.get("auto_upg", 0))
                    timeout_s = float(act.get("timeout", 25))

                    actual_x, actual_y = None, None

                    if act_type == "Place Unit":
                        vk_slot = 0x30 + int(act.get("slot", 1))
                        ux = int(act.get("x", 400))
                        uy = int(act.get("y", 330))
                        u_rad = int(act.get("radius", self.app.area_radius))

                        placed = False
                        attempt = 0
                        deadline = time.time() + max(3.0, timeout_s)
                        self.app.log(f"[{act_name}] ставлю юнита (слот {act.get('slot', 1)}, лимит {int(timeout_s)}с)...")

                        while self.running and time.time() < deadline:
                            attempt += 1
                            floor_num, stage_done = self._check_end_stage(hwnd, floor_num)
                            if stage_done:
                                break

                            if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                WinController.click_rel(hwnd, 284, 252)
                                if not self.smart_sleep(0.4):
                                    break

                            if attempt > 1 and attempt % 4 == 0:
                                self.app.log(f"[{act_name}] попытка #{attempt} (жду деньги/место)...")

                            if attempt == 1 or u_rad <= 0:
                                try_x, try_y = ux, uy
                            else:
                                ang = random.uniform(0, 2 * math.pi)
                                dist = u_rad * math.sqrt(random.random())
                                try_x = max(25, min(805, int(round(ux + dist * math.cos(ang)))))
                                try_y = max(25, min(650, int(round(uy + dist * math.sin(ang)))))

                            if placed_coords and not _is_far_from_all_placed(try_x, try_y, 30.0):
                                found_free = False
                                max_search_r = max(56, u_rad)
                                for ring_r in range(31, max_search_r + 18, 8):
                                    for deg in range(0, 360, 24):
                                        rad_a = math.radians(deg)
                                        cand_x = max(25, min(805, int(round(ux + ring_r * math.cos(rad_a)))))
                                        cand_y = max(25, min(650, int(round(uy + ring_r * math.sin(rad_a)))))
                                        if _is_far_from_all_placed(cand_x, cand_y, 30.0):
                                            try_x, try_y = cand_x, cand_y
                                            found_free = True
                                            break
                                    if found_free:
                                        break
                                if not found_free:
                                    try_x = max(25, min(805, try_x + random.choice((-32, 32))))
                                    try_y = max(25, min(650, try_y + random.choice((-32, 32))))

                            before_money = _grab_money_roi()
                            WinController.key_press(vk_slot)
                            if not self.smart_sleep(0.85):
                                break

                            WinController.click_rel(hwnd, try_x, try_y)

                            wait_auto_end = time.time() + 1.15
                            while time.time() < wait_auto_end and self.running:
                                if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                    if _did_money_change(before_money):
                                        placed = True
                                    break
                                time.sleep(0.1)

                            if not placed and self.running:
                                if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                    WinController.click_rel(hwnd, 284, 252)
                                    if not self.smart_sleep(0.25):
                                        break
                                WinController.key_press(0x51)
                                if not self.smart_sleep(0.25):
                                    break
                                before_money_2 = _grab_money_roi()
                                WinController.key_press(vk_slot)
                                if not self.smart_sleep(0.45):
                                    break
                                WinController.click_rel(hwnd, try_x, try_y)
                                wait_manual_end = time.time() + 1.15
                                while time.time() < wait_manual_end and self.running:
                                    if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                        if _did_money_change(before_money_2):
                                            placed = True
                                        break
                                    time.sleep(0.1)

                            if placed:
                                actual_x, actual_y = try_x, try_y
                                placed_coords[act_id] = (actual_x, actual_y)
                                placed_radius[act_id] = u_rad
                                placed_levels[act_id] = 0
                                self.app.log(f"[{act_name}] установлен и запомнен на ({actual_x},{actual_y}) [попытка {attempt}]!")
                                if not self.smart_sleep(0.65):
                                    break
                                placed_portraits[act_id] = self.vision.grab_unit_portrait(hwnd)
                                if not self.smart_sleep(0.65):
                                    break
                                break
                            else:
                                if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                    WinController.click_rel(hwnd, 284, 252)
                                WinController.key_press(0x51)
                                if not self.smart_sleep(0.2):
                                    break

                        if stage_done or not self.running:
                            break
                        if not placed:
                            self.app.log(f"[{act_name}] не поставился за {int(timeout_s)}с — следующий шаг.")
                            WinController.key_press(0x51)
                            continue
# === ЧАСТЬ 7B ===
                    else:
                        target_id = str(act.get("target_id", ""))
                        if target_id not in placed_coords:
                            self.app.log(f"[{act_name}] пропущен: целевой юнит ещё не установлен на карте.")
                            continue
                        actual_x, actual_y = placed_coords[target_id]
                        search_rad = max(35, int(placed_radius.get(target_id, self.app.area_radius)))
                        self.app.log(f"[{act_name}] открываю юнита на ({actual_x},{actual_y})...")

                        opened = False
                        probe_offsets = [(0, 0), (0, 0)]
                        for r_step in (10, 20, 30, 42):
                            if r_step > search_rad + 10:
                                break
                            for deg in range(0, 360, 45):
                                rad_a = math.radians(deg)
                                probe_offsets.append((int(round(r_step * math.cos(rad_a))), int(round(r_step * math.sin(rad_a)))))

                        for dx, dy in probe_offsets:
                            if not self.running:
                                break
                            floor_num, stage_done = self._check_end_stage(hwnd, floor_num)
                            if stage_done:
                                break

                            probe_x = max(25, min(805, actual_x + dx))
                            probe_y = max(25, min(650, actual_y + dy))
                            WinController.click_rel(hwnd, probe_x, probe_y)

                            check_end = time.time() + 0.9
                            while time.time() < check_end and self.running:
                                if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                    if self._confirm_action(lambda: self.vision.is_unit_panel_open(hwnd, self.app.ui_pts), 0.35):
                                        opened = True
                                        actual_x, actual_y = probe_x, probe_y
                                        placed_coords[target_id] = (actual_x, actual_y)
                                        break
                                time.sleep(0.1)

                            if opened:
                                break

                        if stage_done or not self.running:
                            break
                        if not opened:
                            self.app.log(f"[{act_name}] не удалось открыть целевого юнита вокруг ({actual_x},{actual_y}) — дальше.")
                            continue
                        if not self.smart_sleep(0.85):
                            break

                    if u_ab and self.running:
                        ab = self._confirm_action(lambda: self.vision.find_ability_off_in_box(hwnd), 0.5)
                        if ab:
                            ax, ay = ab
                            WinController.click_rel(hwnd, ax, ay)
                            self.app.log(f"[{act_name}] Auto Ability -> On ({ax}, {ay})")
                            if not self.smart_sleep(0.55):
                                break

                    if u_use_skill and self.running:
                        if not self.smart_sleep(0.65):
                            break
                        if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                            WinController.click_rel(hwnd, 328, 330)
                            self.app.log(f"[{act_name}] Активирован скилл (328, 330)!")
                            if not self.smart_sleep(0.55):
                                break

                    if u_auto and self.running:
                        if self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                            WinController.key_press(0x54)
                            self.app.log(f"[{act_name}] Auto Upgrade включён (клавиша T)!")
                            if not self.smart_sleep(0.55):
                                break
                    elif u_upg > 0 and self.running:
                        cur_lvl = placed_levels.get(target_id if act_type != "Place Unit" else act_id, 0)
                        if cur_lvl >= u_upg:
                            self.app.log(f"[{act_name}] уже имеет уровень {cur_lvl} (цель {u_upg}) — дальше.")
                        else:
                            upg_deadline = time.time() + max(5.0, timeout_s)
                            while self.running and cur_lvl < u_upg and time.time() < upg_deadline:
                                floor_num, stage_done = self._check_end_stage(hwnd, floor_num)
                                if stage_done:
                                    break

                                if not self.vision.is_unit_panel_open(hwnd, self.app.ui_pts):
                                    WinController.click_rel(hwnd, actual_x, actual_y)
                                    if not self.smart_sleep(0.5):
                                        break

                                if self.vision.is_upgrade_button_maxed(hwnd):
                                    cur_lvl = u_upg
                                    self.app.log(f"[{act_name}] достиг MAX уровня!")
                                    break

                                before_badge = self.vision.grab_upg_badge(hwnd)
                                WinController.key_press(0x52)
                                if not self.smart_sleep(0.6):
                                    break

                                after_badge = self.vision.grab_upg_badge(hwnd)
                                if before_badge is not None and after_badge is not None and before_badge.shape == after_badge.shape:
                                    changed_px = int(np.count_nonzero(cv2.absdiff(before_badge, after_badge)))
                                    if changed_px >= 6:
                                        cur_lvl += 1
                                        self.app.log(f"[{act_name}] прокачан -> UPG [{cur_lvl}/{u_upg}]!")

                            key_save = target_id if act_type != "Place Unit" else act_id
                            placed_levels[key_save] = cur_lvl
                            if cur_lvl < u_upg and self.running and not stage_done:
                                self.app.log(f"[{act_name}] достиг {cur_lvl}/{u_upg} за {int(timeout_s)}с — дальше.")

                    if self.running and not stage_done:
                        WinController.key_press(0x51)
                        self.smart_sleep(0.25)
                        WinController.click_rel(hwnd, 284, 252)
                        self.smart_sleep(0.3)

                if not stage_done and self.running:
                    self.app.log(f"Этаж #{floor_num}: Очередь выполнена. Жду Next в (275,385)-(388,452)...")
                    while self.running:
                        floor_num, done = self._check_end_stage(hwnd, floor_num)
                        if done or not self.smart_sleep(0.55):
                            break
            except Exception as exc:
                self.app.log(f"Ошибка цикла: {exc}")
                if not self.smart_sleep(1.0):
                    break

        self.in_lobby_phase = False
        self.app.set_status("Idle")
# === ЧАСТЬ 7B_1 ===
AA_PLACE_ID = "8304191830"
AA_JOIN_URI = f"roblox://experiences/start?placeId={AA_PLACE_ID}"


class _ReconnectInterrupt(Exception):
    pass


def _vision_is_disconnected_visible(self, hwnd):
    # Исключаем ложное срабатывание на белое поле ввода Captcha и игровые окна
    if hasattr(self, "is_captcha_visible") and self.is_captcha_visible(hwnd):
        return False
    if hasattr(self, "is_join_matchmaking_visible") and self.is_join_matchmaking_visible(hwnd):
        return False
    if hasattr(self, "is_misty_stages_open") and self.is_misty_stages_open(hwnd):
        return False

    img = self.grab_roblox(hwnd)
    if img is None:
        return False
    hh, hw = img.shape[:2]

    # 1) Строгий поиск по шаблону Images\reconnect.png с сохранением серого фона
    tpl_path = ""
    for ext in (".png", ".jpg", ".jpeg", ".bmp"):
        cand = os.path.join(IMG_DIR, "reconnect" + ext)
        if os.path.exists(cand):
            tpl_path = cand
            break

    if tpl_path:
        needle = self._load_bgr(tpl_path)
        if needle is not None:
            img_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            ndl_gray = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY)
            nh, nw = ndl_gray.shape[:2]
            for scale in (0.65, 0.72, 0.8, 0.88, 0.95, 1.0, 1.06, 1.15):
                sw, sh = int(nw * scale), int(nh * scale)
                if sw < 50 or sh < 18 or sw > hw or sh > hh:
                    continue
                resized = cv2.resize(ndl_gray, (sw, sh), interpolation=cv2.INTER_AREA)
                res = cv2.matchTemplate(img_gray, resized, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(res)
                if float(max_val) >= 0.85:
                    return True

    # 2) Резервный поиск окна Disconnected: серая плашка Roblox (RGB ~ 57,59,61)
    # + наличие одновременно тёмной кнопки Leave слева и белой кнопки Reconnect справа
    x1, y1 = max(0, 210), max(0, 210)
    x2, y2 = min(hw, 620), min(hh, 500)
    roi = img[y1:y2, x1:x2]
    if roi.size == 0:
        return False
    b, g, r = cv2.split(roi)
    r_i, g_i, b_i = r.astype(np.int16), g.astype(np.int16), b.astype(np.int16)

    roblox_modal_gray = (
        (r_i >= 48) & (r_i <= 68)
        & (g_i >= 50) & (g_i <= 70)
        & (b_i >= 52) & (b_i <= 72)
        & (np.abs(r_i - g_i) <= 6)
        & (np.abs(g_i - b_i) <= 6)
    )
    if int(np.count_nonzero(roblox_modal_gray)) < 18000:
        return False

    white_btn = ((r > 235) & (g > 235) & (b > 235)).astype(np.uint8)
    num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(white_btn)
    for i in range(1, num_labels):
        bw = int(stats.item(i, cv2.CC_STAT_WIDTH))
        bh = int(stats.item(i, cv2.CC_STAT_HEIGHT))
        area = int(stats.item(i, cv2.CC_STAT_AREA))
        cx = int(round(float(centroids.item(i, 0))))
        cy = int(round(float(centroids.item(i, 1))))
        if 110 <= bw <= 250 and 24 <= bh <= 52 and area >= 2500 and (x1 + cx) >= 400:
            # Проверяем, что слева от белой кнопки Reconnect находится тёмная кнопка Leave
            lx1 = max(0, cx - bw - 35)
            lx2 = max(lx1 + 10, cx - bw // 2 - 10)
            ly1 = max(0, cy - bh // 2)
            ly2 = min(roi.shape[0], cy + bh // 2)
            left_btn = roi[ly1:ly2, lx1:lx2]
            if left_btn.size > 0:
                lb_gray = cv2.cvtColor(left_btn, cv2.COLOR_BGR2GRAY)
                if 35.0 <= float(np.mean(lb_gray)) <= 75.0:
                    return True
    return False


VisionEngine.find_reconnect_button = _vision_is_disconnected_visible

_orig_smart_sleep_7b1 = MacroRunner.smart_sleep
_orig_macro_loop_7b1 = MacroRunner._loop


def _rejoin_anime_adventures_via_uri(self, reason_text="Перезахожу в режим Anime Adventures..."):
    for vk in (0x57, 0x41, 0x53, 0x44, 0x11):
        try:
            WinController.key_up(vk)
        except Exception:
            pass

    self.in_lobby_phase = True
    self.app.log(f"Entering Public Lobby -> Joining server ({reason_text})")
    try:
        os.startfile(AA_JOIN_URI)
    except Exception as exc:
        self.app.log(f"Ошибка запуска ссылки Roblox ({exc}), пробую через webbrowser...")
        try:
            import webbrowser
            webbrowser.open(AA_JOIN_URI)
        except Exception as exc2:
            self.app.log(f"Не удалось открыть ссылку Roblox: {exc2}")
            return False

    wait_start = time.time() + 6.0
    while self.running and time.time() < wait_start:
        if win32api.GetAsyncKeyState(0x72) & 0x8000:
            self.stop()
            return False
        time.sleep(0.25)

    self.app.log("Ожидаю загрузку лобби и появление кнопки Play...")
    last_uri_retry = time.time()
    while self.running:
        if win32api.GetAsyncKeyState(0x72) & 0x8000:
            self.stop()
            return False
        if self.paused:
            time.sleep(0.1)
            continue

        hwnd = WinController.get_roblox_hwnd()
        if hwnd:
            if self.vision.find_reconnect_button(hwnd):
                if time.time() - last_uri_retry >= 15.0:
                    last_uri_retry = time.time()
                    self.app.log("Disconnected ещё на экране — повторно отправляю запрос входа...")
                    try:
                        os.startfile(AA_JOIN_URI)
                    except Exception:
                        pass
                time.sleep(0.5)
                continue

            if hasattr(self, "check_and_claim_daily"):
                self.check_and_claim_daily(hwnd)

            if self.vision.find_template(hwnd, "play", 0.78) is not None:
                time.sleep(0.45)
                if not self.running:
                    return False
                if self.vision.find_template(hwnd, "play", 0.78) is not None:
                    WinController.align_windows(self.app, strip_border=True, topmost=True)
                    time.sleep(0.35)
                    self.app.log("Лобби загружено! Запускаю основной цикл макроса.")
                    return True

        time.sleep(0.45)

    return False


def _patched_smart_sleep_7b1(self, sec):
    if not hasattr(self, "_last_rec_scan"):
        self._last_rec_scan = 0.0
    if not hasattr(self, "_rec_handling"):
        self._rec_handling = False

    now = time.time()
    if self.running and not self.paused and not self._rec_handling and (now - self._last_rec_scan >= 1.2):
        self._last_rec_scan = now
        hwnd = WinController.get_roblox_hwnd()
        if hwnd and self.vision.find_reconnect_button(hwnd):
            self._rec_handling = True
            try:
                time.sleep(0.35)
                if self.running and self.vision.find_reconnect_button(hwnd):
                    self.app.log("Обнаружено окно Disconnected / Reconnect! Перезахожу в режим...")
                    raise _ReconnectInterrupt()
            finally:
                self._rec_handling = False

    return _orig_smart_sleep_7b1(self, sec)


def _patched_macro_loop_7b1(self):
    if not _rejoin_anime_adventures_via_uri(self, "Старт макроса"):
        return

    while self.running:
        try:
            _orig_macro_loop_7b1(self)
            break
        except _ReconnectInterrupt:
            if not _rejoin_anime_adventures_via_uri(self, "Разрыв соединения (Disconnected)"):
                return


MacroRunner.smart_sleep = _patched_smart_sleep_7b1
MacroRunner._loop = _patched_macro_loop_7b1
# === ЧАСТЬ 8 ===
ctk.set_appearance_mode("dark")

BG_MAIN = "#141417"
BG_SIDE = "#0E0E11"
BG_CARD = "#1C1C21"
BG_INP = "#111114"
ACCENT = "#E57A9B"
ACCENT_HOVER = "#D16687"
TEXT_MAIN = "#E4E4E7"
TEXT_MUTED = "#8E8E98"


class CapysApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Capys Misty AA")
        # Фиксированный размер окна: всегда APP_W x APP_H, независимо от монитора.
        self.geometry(f"{APP_W}x{APP_H}+20+10")
        self.minsize(APP_W, APP_H)
        self.maxsize(APP_W, APP_H)
        self.resizable(False, False)
        self.configure(fg_color=BG_MAIN)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        # Не выходить за пределы рабочего стола на маленьких/больших мониторах
        try:
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            nx = max(0, min(20, sw - APP_W))
            ny = max(0, min(10, sh - APP_H))
            self.geometry(f"{APP_W}x{APP_H}+{nx}+{ny}")
        except Exception:
            pass

        self._drag_x = 0
        self._drag_y = 0
        self.current_tab = "main"

        self.modes = []
        self.active_mode_idx = 0
        self.units = []
        self.selected_idx = -1
        self.area_radius = 45
        self.editing_circle = False
        self.active_calib_key = ""
        self.picker_armed = False
        self.ui_pts = {
            "Play": (90, 303),
            "Teleport": (548, 437),
            "CloseSet": (606, 143),
            "SellBtn": (111, 404),
            "UpgBtn": (212, 249),
        }
        self.load_config()

        self.use_lobby = ctk.BooleanVar(value=True)
        self.use_afk = ctk.BooleanVar(value=True)

        self.runner = MacroRunner(self)
        self.map_photo = None
        self.det_photo = None

        self._build_ui()
        self._bind_hotkeys()
        self.after(200, self._show_in_taskbar)
        self.after(350, self._on_startup)

    def _show_in_taskbar(self):
        try:
            top_hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            ex = win32gui.GetWindowLong(top_hwnd, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(top_hwnd, win32con.GWL_EXSTYLE, (ex & ~0x00000080) | 0x00040000)
            self.withdraw()
            self.after(10, self.deiconify)
            self.attributes("-topmost", True)
        except Exception:
            pass

    def _start_drag(self, event):
        self._drag_x = event.x_root - self.winfo_x()
        self._drag_y = event.y_root - self.winfo_y()

    def _on_drag(self, event):
        nx = event.x_root - self._drag_x
        ny = event.y_root - self._drag_y
        self.geometry(f"+{nx}+{ny}")
        WinController.align_windows(self, strip_border=False, topmost=True)

    def _minimize_win(self):
        WinController.align_windows(self, strip_border=False, topmost=False)
        top_hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
        win32gui.ShowWindow(top_hwnd, win32con.SW_MINIMIZE)

    def _on_close(self):
        self.runner.stop()
        WinController.restore_roblox()
        self.destroy()

    def _on_startup(self):
        self.attributes("-topmost", True)
        WinController.align_windows(self, strip_border=True, topmost=True)
        self.refresh_modes_ui()
        self.refresh_units_ui()
        self.refresh_calib_ui()
        self.update_det_preview()
        self.log("Capys Misty AA v19.0 [Multi-Mode & Aligned] готов.")

    def _bind_hotkeys(self):
        keyboard.add_hotkey("f1", lambda: self.after(0, self.runner.start))
        keyboard.add_hotkey("f2", lambda: self.after(0, self.runner.toggle_pause))
        keyboard.add_hotkey("f3", lambda: self.after(0, self.runner.stop))
        keyboard.add_hotkey("f4", lambda: self.after(0, self.test_all_images))
        keyboard.add_hotkey("f5", lambda: self.after(0, self.record_calib_point))
        keyboard.add_hotkey("f6", lambda: self.after(0, self.arm_one_click_picker))
        keyboard.add_hotkey("f7", lambda: self.after(0, self.test_captcha_ocr))
        keyboard.add_hotkey("f8", lambda: self.after(0, self.test_camera_down))
# === ЧАСТЬ 9 ===
    def _build_ui(self):
        titlebar = ctk.CTkFrame(self, height=34, fg_color=BG_SIDE, corner_radius=0)
        titlebar.pack(fill="x", side="top")
        titlebar.pack_propagate(False)
        titlebar.bind("<ButtonPress-1>", self._start_drag)
        titlebar.bind("<B1-Motion>", self._on_drag)

        lbl_t = ctk.CTkLabel(titlebar, text="  • Capys Misty AA   |   F1 Start  •  F2 Pause  •  F3 Stop  •  F4 Detect  •  F5 Calib", font=("Segoe UI", 12, "bold"), text_color=TEXT_MAIN)
        lbl_t.pack(side="left", padx=8)
        lbl_t.bind("<ButtonPress-1>", self._start_drag)
        lbl_t.bind("<B1-Motion>", self._on_drag)

        ctk.CTkButton(titlebar, text="✕", width=36, height=28, fg_color="transparent", hover_color="#C93B4B", text_color=TEXT_MAIN, command=self._on_close).pack(side="right", padx=4, pady=3)
        ctk.CTkButton(titlebar, text="—", width=36, height=28, fg_color="transparent", hover_color="#25252D", text_color=TEXT_MAIN, command=self._minimize_win).pack(side="right", padx=2, pady=3)
        self.lbl_top_status = ctk.CTkLabel(titlebar, text="STOPPED", font=("Segoe UI", 11, "bold"), text_color=ACCENT)
        self.lbl_top_status.pack(side="right", padx=12)

        body = ctk.CTkFrame(self, fg_color=BG_MAIN, corner_radius=0)
        body.pack(fill="both", expand=True)

        sidebar = ctk.CTkFrame(body, width=68, fg_color=BG_SIDE, corner_radius=0)
        sidebar.pack(fill="y", side="left")
        sidebar.pack_propagate(False)

        self.nav_btns = {}
        for key, label in (("main", "Main"), ("modes", "Modes"), ("actions", "Actions"), ("detection", "Detect"), ("settings", "Settings")):
            btn = ctk.CTkButton(
                sidebar,
                text=label,
                width=56,
                height=44,
                corner_radius=8,
                font=("Segoe UI", 11, "bold"),
                fg_color="#25252D" if key == "main" else "transparent",
                hover_color="#1F1F26",
                text_color=ACCENT if key == "main" else TEXT_MUTED,
                command=lambda k=key: self.switch_tab(k),
            )
            btn.pack(pady=4, padx=6)
            self.nav_btns.update({key: btn})

        center_col = ctk.CTkFrame(body, width=840, fg_color=BG_MAIN, corner_radius=0)
        center_col.pack(fill="y", side="left", padx=(4, 2))
        center_col.pack_propagate(False)

        self.view_stack = ctk.CTkFrame(center_col, width=VIEW_W + 4, height=VIEW_H + 5, fg_color="#050507", border_width=2, border_color="#282832", corner_radius=4)
        self.view_stack.pack(pady=(4, 4))
        self.view_stack.pack_propagate(False)

        self.viewport_hole = tk.Frame(self.view_stack, bg="#000001", width=VIEW_W, height=VIEW_H)
        self.viewport_hole.place(x=2, y=2, width=VIEW_W, height=VIEW_H)

        self.map_container = ctk.CTkFrame(self.view_stack, width=VIEW_W, height=VIEW_H, fg_color="#121216", corner_radius=0)
        self.big_map_canvas = tk.Canvas(self.map_container, width=VIEW_W, height=VIEW_H, bg="#141418", highlightthickness=0, cursor="crosshair")
        self.big_map_canvas.pack(fill="both", expand=True)
        self.big_map_canvas.bind("<ButtonPress-1>", self.on_map_click)

        map_bar = ctk.CTkFrame(self.map_container, fg_color="#1A1A20", height=32, corner_radius=6)
        map_bar.place(x=8, y=8)
        ctk.CTkLabel(map_bar, text="  ЛКМ по карте: Поставить точку юнита  |", font=("Segoe UI", 11), text_color=TEXT_MAIN).pack(side="left", padx=4)
        ctk.CTkButton(map_bar, text="Capture Map (Снять карту)", height=24, width=175, fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#141417", font=("Segoe UI", 11, "bold"), command=self.capture_map).pack(side="left", padx=(4, 6), pady=4)

        log_card = ctk.CTkFrame(center_col, fg_color=BG_CARD, border_width=1, border_color="#24242B", corner_radius=8)
        log_card.pack(fill="both", expand=True, pady=(0, 6))

        lh = ctk.CTkFrame(log_card, fg_color="transparent", height=24)
        lh.pack(fill="x", padx=10, pady=(4, 0))
        ctk.CTkLabel(lh, text="Process Log", font=("Segoe UI", 11, "bold"), text_color=TEXT_MUTED).pack(side="left")
        ctk.CTkButton(lh, text="Clear Log", width=65, height=20, font=("Segoe UI", 10), fg_color="#25252D", hover_color="#30303A", command=self.clear_log).pack(side="right")

        self.txt_log = ctk.CTkTextbox(log_card, fg_color=BG_INP, text_color="#D4D4DC", font=("Consolas", 11), corner_radius=6)
        self.txt_log.pack(fill="both", expand=True, padx=8, pady=(2, 8))

        self.pages_holder = ctk.CTkFrame(body, fg_color=BG_MAIN, corner_radius=0)
        self.pages_holder.pack(fill="both", expand=True, side="right", padx=(4, 8), pady=4)

        self.pages = {}
        self._build_page_main()
        self._build_page_modes()
        self._build_page_actions()
        self._build_page_detection()
        self._build_page_settings()
        self.switch_tab("main")

    def _card(self, parent, title):
        c = ctk.CTkFrame(parent, fg_color=BG_CARD, border_width=1, border_color="#24242B", corner_radius=8)
        c.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(c, text=title, font=("Segoe UI", 12, "bold"), text_color=TEXT_MAIN).pack(anchor="w", padx=10, pady=(8, 4))
        return c

    def _stat_row(self, parent, label, val_text, accent=False):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", padx=10, pady=2)
        ctk.CTkLabel(r, text=label, font=("Segoe UI", 11), text_color=TEXT_MUTED).pack(side="left")
        lbl = ctk.CTkLabel(r, text=val_text, font=("Segoe UI", 11, "bold"), text_color=ACCENT if accent else TEXT_MAIN)
        lbl.pack(side="right")
        return lbl

    def switch_tab(self, key):
        self.current_tab = key
        for k, btn in self.nav_btns.items():
            btn.configure(fg_color="#25252D" if k == key else "transparent", text_color=ACCENT if k == key else TEXT_MUTED)
        for k, page in self.pages.items():
            if k == key:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        if key == "actions":
            self.map_container.place(x=2, y=2)
            self.map_container.lift()
            WinController.set_map_mode(self, True)
            self.refresh_units_ui()
        else:
            self.map_container.place_forget()
            WinController.set_map_mode(self, False)
# === ЧАСТЬ 10A ===
    def _build_page_main(self):
        p = ctk.CTkFrame(self.pages_holder, fg_color="transparent")
        self.pages.update({"main": p})
        c1 = self._card(p, "Current Mode")
        cur_gm = self.modes[self.active_mode_idx].get("gamemode", "Misty Village Tower") if self.modes else "Misty Village Tower"
        self.lbl_main_gm = self._stat_row(c1, "Gamemode", cur_gm, True)
        self._stat_row(c1, "Vision Engine", "OpenCV (TM_CCOEFF_NORMED)")

        c2 = self._card(p, "Session Results")
        self.lbl_floors = self._stat_row(c2, "Floors / Stages Cleared", "0")
        self.lbl_units_cnt = self._stat_row(c2, "Actions Configured", "0")
        self.lbl_status = self._stat_row(c2, "Macro Status", "Idle", True)

        c3 = self._card(p, "Quick Controls")
        row1 = ctk.CTkFrame(c3, fg_color="transparent")
        row1.pack(fill="x", padx=10, pady=4)
        ctk.CTkButton(row1, text="Align Roblox", fg_color="#27272D", hover_color="#32323A", command=lambda: WinController.align_windows(self, True)).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(row1, text="Capture Map", fg_color="#27272D", hover_color="#32323A", command=self.capture_map).pack(side="right", expand=True, fill="x", padx=(4, 0))

        ctk.CTkButton(c3, text="Start Macro (F1)", fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#141417", font=("Segoe UI", 12, "bold"), command=self.runner.start).pack(fill="x", padx=10, pady=4)

        row2 = ctk.CTkFrame(c3, fg_color="transparent")
        row2.pack(fill="x", padx=10, pady=(4, 10))
        ctk.CTkButton(row2, text="Pause (F2)", fg_color="#27272D", hover_color="#32323A", command=self.runner.toggle_pause).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(row2, text="Stop (F3)", fg_color="#27272D", hover_color="#32323A", command=self.runner.stop).pack(side="right", expand=True, fill="x", padx=(4, 0))

    def _build_page_modes(self):
        p = ctk.CTkFrame(self.pages_holder, fg_color="transparent")
        self.pages.update({"modes": p})

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(hdr, text="Modes", font=("Segoe UI", 16, "bold"), text_color=TEXT_MAIN).pack(side="left")
        self.lbl_modes_queued = ctk.CTkLabel(hdr, text="1 queued", font=("Segoe UI", 11), text_color=TEXT_MUTED)
        self.lbl_modes_queued.pack(side="right")

        c_setup = self._card(p, "Setup")
        r_gm = ctk.CTkFrame(c_setup, fg_color="transparent")
        r_gm.pack(fill="x", padx=10, pady=2)
        r_gm.grid_columnconfigure(0, weight=2)
        r_gm.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(r_gm, text="Gamemode", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(r_gm, text="Runs", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=(6, 0))

        gm_values = ("Misty Village Tower", "Misty Village Stage")
        self.mode_gm_combo = ctk.CTkComboBox(r_gm, values=gm_values, height=30, fg_color=BG_INP, border_color="#2A2A32", command=lambda _: self.on_mode_setup_change())
        self.mode_gm_combo.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(2, 6))

        self.mode_runs_entry = ctk.CTkEntry(r_gm, height=30, fg_color=BG_INP, border_color="#2A2A32", text_color=TEXT_MAIN)
        self.mode_runs_entry.insert(0, "9999")
        self.mode_runs_entry.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 6))
        self.mode_runs_entry.bind("<KeyRelease>", lambda _: self.on_mode_setup_change())

        s1 = ctk.CTkFrame(c_setup, fg_color="transparent")
        s1.pack(fill="x", padx=10, pady=3)
        ctk.CTkLabel(s1, text="Авто-вход из лобби (Play -> Portal)").pack(side="left")
        ctk.CTkSwitch(s1, text="", variable=self.use_lobby, progress_color=ACCENT).pack(side="right")

        s2 = ctk.CTkFrame(c_setup, fg_color="transparent")
        s2.pack(fill="x", padx=10, pady=(2, 8))
        ctk.CTkLabel(s2, text="Анти-АФК (клик раз в 5 мин)").pack(side="left")
        ctk.CTkSwitch(s2, text="", variable=self.use_afk, progress_color=ACCENT).pack(side="right")

        c_list = self._card(p, "Mode List")
        self.modes_scroll = ctk.CTkScrollableFrame(c_list, height=230, fg_color="transparent")
        self.modes_scroll.pack(fill="x", padx=6, pady=(0, 8))

        c_tools = self._card(p, "Mode Tools")
        r_t1 = ctk.CTkFrame(c_tools, fg_color="transparent")
        r_t1.pack(fill="x", padx=10, pady=4)
        ctk.CTkButton(r_t1, text="Save Changes", fg_color="#27272D", hover_color="#32323A", command=self.save_config_manual).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(r_t1, text="+ New Mode", fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#141417", font=("Segoe UI", 12, "bold"), command=self.add_new_mode).pack(side="right", expand=True, fill="x", padx=(4, 0))

        r_t2 = ctk.CTkFrame(c_tools, fg_color="transparent")
        r_t2.pack(fill="x", padx=10, pady=(4, 10))
        ctk.CTkButton(r_t2, text="↑ Up", width=70, fg_color="#27272D", hover_color="#32323A", command=lambda: self.move_mode(-1)).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ctk.CTkButton(r_t2, text="↓ Down", width=70, fg_color="#27272D", hover_color="#32323A", command=lambda: self.move_mode(1)).pack(side="left", expand=True, fill="x", padx=3)
        ctk.CTkButton(r_t2, text="Delete Mode", width=95, fg_color="#27272D", hover_color="#B8324F", command=self.delete_active_mode).pack(side="right", expand=True, fill="x", padx=(3, 0))

    def _build_page_actions(self):
        p = ctk.CTkFrame(self.pages_holder, fg_color="transparent")
        self.pages.update({"actions": p})

        c_area = ctk.CTkFrame(p, fg_color=BG_CARD, border_width=1, border_color="#24242B", corner_radius=8)
        c_area.pack(fill="x", pady=(0, 6))

        top_a = ctk.CTkFrame(c_area, fg_color="transparent")
        top_a.pack(fill="x", padx=12, pady=(8, 4))
        left_a = ctk.CTkFrame(top_a, fg_color="transparent")
        left_a.pack(side="left")
        ctk.CTkLabel(left_a, text="Placement Area", font=("Segoe UI", 13, "bold"), text_color=TEXT_MAIN).pack(anchor="w")
        self.lbl_area_info = ctk.CTkLabel(left_a, text="This Category · Radius 45px", font=("Segoe UI", 11), text_color=TEXT_MUTED)
        self.lbl_area_info.pack(anchor="w")

        self.btn_edit_circle = ctk.CTkButton(top_a, text="◌  Edit Circle", width=115, height=30, fg_color="#27272E", hover_color="#34343E", text_color=TEXT_MAIN, font=("Segoe UI", 11, "bold"), command=self.toggle_edit_circle)
        self.btn_edit_circle.pack(side="right", pady=2)

        ctk.CTkButton(c_area, text="Capture Map (Снять карту)", height=26, fg_color="#16161A", hover_color="#25252D", text_color=TEXT_MUTED, font=("Segoe UI", 11), command=self.capture_map).pack(fill="x", padx=10, pady=(2, 8))

        c_list = ctk.CTkFrame(p, fg_color=BG_CARD, border_width=1, border_color="#24242B", corner_radius=8)
        c_list.pack(fill="x", pady=(0, 6))

        lh = ctk.CTkFrame(c_list, fg_color="transparent")
        lh.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkLabel(lh, text="Actions", font=("Segoe UI", 13, "bold"), text_color=TEXT_MAIN).pack(side="left")
        ctk.CTkButton(lh, text="+", width=32, height=26, fg_color="#282830", hover_color=ACCENT, text_color="#FFFFFF", font=("Segoe UI", 14, "bold"), command=self.add_action_manual).pack(side="right")

        self.actions_scroll = ctk.CTkScrollableFrame(c_list, height=195, fg_color="transparent")
        self.actions_scroll.pack(fill="x", padx=6, pady=(0, 8))
        self.actions_scroll.grid_columnconfigure(0, weight=1)
        self.actions_scroll.grid_columnconfigure(1, weight=1)
# === ЧАСТЬ 10B ===
        c_ed = ctk.CTkFrame(p, fg_color=BG_CARD, border_width=1, border_color="#24242B", corner_radius=8)
        c_ed.pack(fill="both", expand=True)

        eh = ctk.CTkFrame(c_ed, fg_color="transparent")
        eh.pack(fill="x", padx=12, pady=(8, 4))
        self.lbl_ed_title = ctk.CTkLabel(eh, text="Action 1", font=("Segoe UI", 13, "bold"), text_color=TEXT_MAIN)
        self.lbl_ed_title.pack(side="left")
        ctk.CTkButton(eh, text="🗑", width=30, height=26, fg_color="#282830", hover_color="#B8324F", command=self.delete_selected_unit).pack(side="right")

        ctk.CTkLabel(c_ed, text="Action Name", font=("Segoe UI", 11), text_color=TEXT_MUTED).pack(anchor="w", padx=12)
        self.ed_name = ctk.CTkEntry(c_ed, height=30, fg_color=BG_INP, border_color="#2A2A32", text_color=TEXT_MAIN)
        self.ed_name.pack(fill="x", padx=12, pady=(2, 6))
        self.ed_name.bind("<KeyRelease>", lambda _: self.on_name_typing())

        r_type = ctk.CTkFrame(c_ed, fg_color="transparent")
        r_type.pack(fill="x", padx=12, pady=2)
        r_type.grid_columnconfigure(0, weight=1)
        r_type.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(r_type, text="Action Type", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=0, sticky="w")
        self.lbl_second_col = ctk.CTkLabel(r_type, text="Radius (px)", font=("Segoe UI", 11), text_color=TEXT_MUTED)
        self.lbl_second_col.grid(row=0, column=1, sticky="w", padx=(6, 0))

        self.ed_type = ctk.CTkComboBox(r_type, values=("Place Unit", "Upgrade Placed Unit"), height=30, fg_color=BG_INP, border_color="#2A2A32", command=self.on_action_type_change)
        self.ed_type.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(2, 4))

        self.ed_target_or_rad = ctk.CTkComboBox(r_type, values=("0", "15", "25", "45", "65", "90", "120"), height=30, fg_color=BG_INP, border_color="#2A2A32", command=lambda _: self.save_unit_edit(refresh_cards=True))
        self.ed_target_or_rad.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 4))

        r_pars = ctk.CTkFrame(c_ed, fg_color="transparent")
        r_pars.pack(fill="x", padx=12, pady=2)
        r_pars.grid_columnconfigure(0, weight=1)
        r_pars.grid_columnconfigure(1, weight=1)
        r_pars.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(r_pars, text="Unit Slot", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(r_pars, text="Upgrade", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=1, sticky="w", padx=4)
        ctk.CTkLabel(r_pars, text="Timeout (s)", font=("Segoe UI", 11), text_color=TEXT_MUTED).grid(row=0, column=2, sticky="w", padx=(4, 0))

        self.ed_slot = ctk.CTkComboBox(r_pars, values=("1", "2", "3", "4", "5", "6"), height=30, fg_color=BG_INP, border_color="#2A2A32", command=lambda _: self.save_unit_edit(refresh_cards=True))
        self.ed_slot.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(2, 4))

        self.ed_upg = ctk.CTkComboBox(r_pars, values=tuple(str(i) for i in range(10)), height=30, fg_color=BG_INP, border_color="#2A2A32", command=lambda _: self.save_unit_edit(refresh_cards=True))
        self.ed_upg.grid(row=1, column=1, sticky="ew", padx=4, pady=(2, 4))

        self.ed_timeout = ctk.CTkEntry(r_pars, height=30, fg_color=BG_INP, border_color="#2A2A32", text_color=TEXT_MAIN)
        self.ed_timeout.insert(0, "25")
        self.ed_timeout.grid(row=1, column=2, sticky="ew", padx=(4, 0), pady=(2, 4))
        self.ed_timeout.bind("<KeyRelease>", lambda _: self.save_unit_edit(refresh_cards=False))

        r_chk1 = ctk.CTkFrame(c_ed, fg_color="transparent")
        r_chk1.pack(fill="x", padx=12, pady=(6, 2))
        self.ed_ability_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(r_chk1, text="Auto Ability", variable=self.ed_ability_var, fg_color=ACCENT, font=("Segoe UI", 11), command=lambda: self.save_unit_edit(refresh_cards=True)).pack(side="left", padx=(0, 14))

        self.ed_use_skill_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(r_chk1, text="Use Skill (328, 330)", variable=self.ed_use_skill_var, fg_color=ACCENT, font=("Segoe UI", 11), command=lambda: self.save_unit_edit(refresh_cards=True)).pack(side="left")

        r_chk2 = ctk.CTkFrame(c_ed, fg_color="transparent")
        r_chk2.pack(fill="x", padx=12, pady=(2, 8))
        self.ed_auto_upg_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(r_chk2, text="Auto UPG (T)", variable=self.ed_auto_upg_var, fg_color=ACCENT, font=("Segoe UI", 11), command=lambda: self.save_unit_edit(refresh_cards=True)).pack(side="left")

    def _build_page_detection(self):
        p = ctk.CTkFrame(self.pages_holder, fg_color="transparent")
        self.pages.update({"detection": p})

        c1 = self._card(p, "OpenCV Template Matching")
        tpl_list = ("play", "yes", "defeat", "upg_0", "upg_1", "upg_2", "upg_3", "upg_4", "upg_5", "upg_6", "upg_7", "upg_8", "upg_9", "ability_off", "auto_off", "next", "next_floor")
        self.det_combo = ctk.CTkComboBox(c1, values=tpl_list, command=lambda _: self.update_det_preview())
        self.det_combo.set("play")
        self.det_combo.pack(fill="x", padx=10, pady=4)

        self.lbl_det_img = ctk.CTkLabel(c1, text="Нет файла", height=65, fg_color="#121215", corner_radius=6)
        self.lbl_det_img.pack(fill="x", padx=10, pady=4)

        r = ctk.CTkFrame(c1, fg_color="transparent")
        r.pack(fill="x", padx=10, pady=(4, 4))
        ctk.CTkButton(r, text="Test Current", fg_color="#27272D", hover_color="#32323A", command=self.test_current_image).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(r, text="Test All (F4)", fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#141417", font=("Segoe UI", 12, "bold"), command=self.test_all_images).pack(side="right", expand=True, fill="x", padx=(4, 0))

        r_extra = ctk.CTkFrame(c1, fg_color="transparent")
        r_extra.pack(fill="x", padx=10, pady=(2, 8))
        ctk.CTkButton(
            r_extra,
            text="Test Captcha (F7)",
            fg_color="#27272D",
            hover_color="#32323A",
            command=self.test_captcha_ocr,
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(
            r_extra,
            text="Camera Down (F8)",
            fg_color="#27272D",
            hover_color="#32323A",
            command=self.test_camera_down,
        ).pack(side="right", expand=True, fill="x", padx=(4, 0))

        c2 = self._card(p, "One-Click Coordinate Picker (1 клик -> Буфер)")
        self.lbl_pick_xy = self._stat_row(c2, "Скопированные (X, Y)", "0, 0", True)
        self.lbl_pick_hex = self._stat_row(c2, "Цвет пикселя (HEX)", "#000000")
        self.btn_picker = ctk.CTkButton(c2, text="Выбрать точку кликом (F6)", fg_color="#27272D", hover_color="#32323A", command=self.arm_one_click_picker)
        self.btn_picker.pack(fill="x", padx=10, pady=(4, 8))

        c3 = self._card(p, "Walkthrough Recorder (Запись проходки для мода)")
        self.lbl_walk_mode = self._stat_row(c3, "Активный режим", "Режим #1", True)
        self.lbl_walk_steps = self._stat_row(c3, "Записано шагов", "0 шагов", True)
        r_walk = ctk.CTkFrame(c3, fg_color="transparent")
        r_walk.pack(fill="x", padx=10, pady=(4, 8))
        self.btn_rec_walk = ctk.CTkButton(
            r_walk,
            text="Записать проходку",
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color="#141417",
            font=("Segoe UI", 12, "bold"),
            command=self.toggle_walk_recorder,
        )
        self.btn_rec_walk.pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(
            r_walk,
            text="Очистить",
            width=80,
            fg_color="#27272D",
            hover_color="#B8324F",
            command=self.clear_mode_walkthrough,
        ).pack(side="right", padx=(4, 0))

    def _build_page_settings(self):
        p = ctk.CTkFrame(self.pages_holder, fg_color="transparent")
        self.pages.update({"settings": p})
        c = self._card(p, "UI Calibration (Нажми -> Наведи мышь -> F5)")
        self.calib_labels = {}
        items = (
            ("Play", "Play (Лобби)"),
            ("Teleport", "Teleport back to Spawn"),
            ("CloseSet", "Крестик Settings (X)"),
            ("SellBtn", "Кнопка Sell юнита"),
            ("UpgBtn", "Кнопка Upgrade юнита"),
        )
        for key, title in items:
            self.calib_labels.update({key: self._stat_row(c, title, "0, 0")})
            ctk.CTkButton(c, text=f"Калибровать {key} (F5)", height=28, fg_color="#27272D", hover_color="#32323A", command=lambda k=key, t=title: self.arm_calib(k, t)).pack(fill="x", padx=10, pady=(2, 6))
# === ЧАСТЬ 11 ===
    def _get_mode_map_path(self, mode_idx=None):
        idx = self.active_mode_idx if mode_idx is None else int(mode_idx)
        mode_path = os.path.join(IMG_DIR, f"map_mode_{idx}.png")
        if os.path.exists(mode_path):
            return mode_path
        if idx == 0 and os.path.exists(MAP_PATH):
            return MAP_PATH
        return mode_path

    def log(self, msg):
        ts = time.strftime("%H:%M:%S")
        self.after(0, lambda: self.txt_log.insert("1.0", f"{ts}  •  {msg}\n"))

    def clear_log(self):
        self.txt_log.delete("1.0", "end")

    def set_status(self, st):
        self.after(0, lambda: (self.lbl_status.configure(text=st), self.lbl_top_status.configure(text=st.upper())))

    def update_floors(self, val):
        self.after(0, lambda: self.lbl_floors.configure(text=str(val)))

    def arm_one_click_picker(self):
        if self.picker_armed:
            return
        self.picker_armed = True
        self.btn_picker.configure(text="Ожидание 1 клика в окно Roblox...", fg_color=ACCENT, text_color="#141417")
        self.log("Пипетка активна: сделай 1 клик левой кнопкой в окно Roblox слева...")
        hook_holder = {}

        def on_global_click():
            if not self.picker_armed:
                return
            hwnd = WinController.get_roblox_hwnd()
            rect = WinController.get_client_rect(hwnd)
            if not rect:
                return
            wx, wy, ww, wh = rect
            mx, my = win32api.GetCursorPos()
            rx = mx - wx
            ry = my - wy
            if 0 <= rx <= ww and 0 <= ry <= wh:
                self.picker_armed = False
                cb = hook_holder.get("cb")
                if cb is not None:
                    mouse.unhook(cb)
                img = self.runner.vision.grab_roblox(hwnd)
                hex_c = "#000000"
                if img is not None:
                    ih, iw = img.shape[:2]
                    if 0 <= ry < ih and 0 <= rx < iw:
                        b = int(img[ry, rx, 0])
                        g = int(img[ry, rx, 1])
                        r = int(img[ry, rx, 2])
                        hex_c = f"#{r:02X}{g:02X}{b:02X}"
                coord_str = f"{rx}, {ry}"
                win32clipboard.OpenClipboard()
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(coord_str)
                win32clipboard.CloseClipboard()
                self.after(0, lambda: self._finish_picker_ui(coord_str, hex_c))

        hook_holder.update({"cb": mouse.on_click(on_global_click)})

    def _finish_picker_ui(self, coord_str, hex_c):
        self.lbl_pick_xy.configure(text=coord_str)
        self.lbl_pick_hex.configure(text=hex_c)
        self.btn_picker.configure(text="Выбрать точку кликом (F6)", fg_color="#27272D", text_color=TEXT_MAIN)
        self.log(f"Скопировано в буфер: {coord_str} ({hex_c}) — пипетка сброшена.")

    def arm_calib(self, key, title):
        self.active_calib_key = key
        self.log(f"Калибровка: наведи мышь на '{title}' и нажми F5.")

    def record_calib_point(self):
        if not self.active_calib_key:
            return self.log("Сначала нажми кнопку калибровки во вкладке Settings!")
        hwnd = WinController.get_roblox_hwnd()
        rect = WinController.get_client_rect(hwnd)
        if not rect:
            return
        wx, wy, ww, wh = rect
        mx, my = win32api.GetCursorPos()
        rx = mx - wx
        ry = my - wy
        if not (0 <= rx <= ww and 0 <= ry <= wh):
            return self.log("Ошибка: курсор вне окна Roblox!")
        # Пересчёт в эталонные координаты GAME_W x GAME_H (клики идут через click_rel)
        rx = int(round(rx * GAME_W / float(ww)))
        ry = int(round(ry * GAME_H / float(wh)))
        self.ui_pts.update({self.active_calib_key: (rx, ry)})
        self.save_config()
        self.refresh_calib_ui()
        self.log(f"Точка {self.active_calib_key} сохранена: ({rx}, {ry}).")
        self.active_calib_key = ""

    def refresh_calib_ui(self):
        for k, lbl in self.calib_labels.items():
            x, y = self.ui_pts.get(k, (0, 0))
            lbl.configure(text=f"{x}, {y}")

    def capture_map(self):
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return self.log("Ошибка: Roblox не найден!")

        prev_tab = self.current_tab
        self.current_tab = "main"
        WinController.align_windows(self, strip_border=True, topmost=True)
        self.update_idletasks()
        time.sleep(0.25)

        img = self.runner.vision.grab_roblox(hwnd)

        if img is not None:
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            target_path = os.path.join(IMG_DIR, f"map_mode_{int(self.active_mode_idx)}.png")
            Image.fromarray(rgb).save(target_path)
            self.log(f"Снимок карты для режима #{self.active_mode_idx + 1} сохранён ({target_path})!")
        else:
            self.log("Ошибка: не удалось снять кадр с окна Roblox.")

        if prev_tab != "actions":
            self.switch_tab("actions")
        else:
            self.current_tab = "actions"
            self.map_container.place(x=2, y=2)
            self.map_container.lift()
            WinController.set_map_mode(self, True)
            self.refresh_units_ui()

    def toggle_edit_circle(self):
        self.editing_circle = not self.editing_circle
        if self.editing_circle:
            self.btn_edit_circle.configure(fg_color=ACCENT, text_color="#141417", text="✓  Done Circle")
            self.log("Режим круга: кликни на карте в край круга выбранного юнита, чтобы задать радиус.")
        else:
            self.btn_edit_circle.configure(fg_color="#27272E", text_color=TEXT_MAIN, text="◌  Edit Circle")

    def _new_uid(self):
        return f"u_{int(time.time() * 1000)}_{random.randint(100, 999)}"

    def _find_circle_at(self, rx, ry):
        best_idx = -1
        best_dist = 999.0
        for i, u in enumerate(self.units):
            if u.get("type", "Place Unit") != "Place Unit":
                continue
            ux = int(u.get("x", 0))
            uy = int(u.get("y", 0))
            d = math.hypot(rx - ux, ry - uy)
            if d <= 16.0 and d < best_dist:
                best_dist = d
                best_idx = i
        return best_idx

    def on_map_click(self, event):
        rx = max(10, min(VIEW_W - 10, int(event.x)))
        ry = max(10, min(VIEW_H - 10, int(event.y)))
        self._dragging_circle_idx = -1

        if self.editing_circle and 0 <= self.selected_idx < len(self.units):
            u = self.units[self.selected_idx]
            dist = int(round(math.hypot(rx - int(u.get("x", rx)), ry - int(u.get("y", ry)))))
            dist = max(0, min(350, dist))
            u["radius"] = dist
            self.area_radius = dist
            self.editing_circle = False
            self.btn_edit_circle.configure(fg_color="#27272E", text_color=TEXT_MAIN, text="◌  Edit Circle")
            self.save_config()
            self.refresh_units_ui()
            self.log(f"Радиус для [{u.get('name', 'Action')}] установлен: {dist}px.")
            return

        hit_idx = self._find_circle_at(rx, ry)
        if hit_idx >= 0:
            self.selected_idx = hit_idx
            self._dragging_circle_idx = hit_idx
            self.big_map_canvas.configure(cursor="fleur")
            self.refresh_units_ui()
            return

        num = len(self.units) + 1
        self.units.append({
            "id": self._new_uid(),
            "name": f"UNIT {num}",
            "type": "Place Unit",
            "target_id": "",
            "slot": "1",
            "upg": 0,
            "ability": 0,
            "auto_upg": 0,
            "radius": self.area_radius,
            "timeout": 25,
            "x": rx,
            "y": ry,
        })
        self.selected_idx = len(self.units) - 1
        self.save_config()
        self.refresh_units_ui()

    def on_map_drag(self, event):
        drag_idx = getattr(self, "_dragging_circle_idx", -1)
        if not (0 <= drag_idx < len(self.units)):
            return
        rx = max(10, min(VIEW_W - 10, int(event.x)))
        ry = max(10, min(VIEW_H - 10, int(event.y)))
        self.units[drag_idx]["x"] = rx
        self.units[drag_idx]["y"] = ry
        self.refresh_units_ui()

    def on_map_release(self, event):
        drag_idx = getattr(self, "_dragging_circle_idx", -1)
        self._dragging_circle_idx = -1
        self.big_map_canvas.configure(cursor="")
        if 0 <= drag_idx < len(self.units):
            rx = max(10, min(VIEW_W - 10, int(event.x)))
            ry = max(10, min(VIEW_H - 10, int(event.y)))
            self.units[drag_idx]["x"] = rx
            self.units[drag_idx]["y"] = ry
            self.save_config()
            self.refresh_units_ui()
            u_name = self.units[drag_idx].get("name", f"UNIT {drag_idx + 1}")
            self.log(f"Кружок [{u_name}] перемещён на ({rx}, {ry}).")
# === ЧАСТЬ 12A ===
    def add_action_manual(self):
        num = len(self.units) + 1
        first_place_id = ""
        for item in self.units:
            if item.get("type", "Place Unit") == "Place Unit":
                first_place_id = item.get("id", "")
                break

        act_type = "Upgrade Placed Unit" if first_place_id else "Place Unit"
        self.units.append({
            "id": self._new_uid(),
            "name": f"UPGRADE {num}" if first_place_id else f"UNIT {num}",
            "type": act_type,
            "target_id": first_place_id,
            "slot": "1",
            "upg": 1 if first_place_id else 0,
            "ability": 0,
            "use_skill": 0,
            "auto_upg": 0,
            "radius": self.area_radius,
            "timeout": 25,
            "x": 400,
            "y": 330,
        })
        self.selected_idx = len(self.units) - 1
        self.save_config()
        self.refresh_units_ui()

    def select_action_card(self, idx):
        self.selected_idx = idx
        self.refresh_units_ui()

    def _on_card_press(self, event, idx):
        self._drag_card_idx = idx
        self._drag_start_xy = (event.x_root, event.y_root)
        self._drag_moved = False

    def _on_card_motion(self, event):
        if getattr(self, "_drag_card_idx", None) is None:
            return
        sx, sy = getattr(self, "_drag_start_xy", (event.x_root, event.y_root))
        if math.hypot(event.x_root - sx, event.y_root - sy) > 8:
            self._drag_moved = True
            self.actions_scroll.configure(cursor="fleur")

    def _on_card_release(self, event):
        src_idx = getattr(self, "_drag_card_idx", None)
        moved = getattr(self, "_drag_moved", False)
        self._drag_card_idx = None
        self._drag_moved = False
        self.actions_scroll.configure(cursor="")

        if src_idx is None or not (0 <= src_idx < len(self.units)):
            return

        if not moved:
            self.select_action_card(src_idx)
            return

        dst_idx = None
        for idx_c, card_w in enumerate(getattr(self, "_action_card_widgets", [])):
            try:
                cx = card_w.winfo_rootx()
                cy = card_w.winfo_rooty()
                cw = card_w.winfo_width()
                ch = card_w.winfo_height()
                if cx <= event.x_root <= cx + cw and cy <= event.y_root <= cy + ch:
                    dst_idx = idx_c
                    break
            except Exception:
                pass

        if dst_idx is not None and dst_idx != src_idx and 0 <= dst_idx < len(self.units):
            item = self.units.pop(src_idx)
            self.units.insert(dst_idx, item)
            self.selected_idx = dst_idx
            self.save_config()
            self.refresh_units_ui()
            self.log(f"Действие [{item.get('name', 'Action')}] перемещено на позицию #{dst_idx + 1}.")
        else:
            self.select_action_card(src_idx)

    def _get_placed_choices(self):
        choices = []
        id_map = {}
        for i, u in enumerate(self.units, start=1):
            if u.get("type", "Place Unit") == "Place Unit":
                label = f"Action {i} [{u.get('name', f'UNIT {i}')}]"
                choices.append(label)
                id_map[label] = u.get("id", "")
        return choices, id_map

    def on_action_type_change(self, new_type):
        if 0 <= self.selected_idx < len(self.units):
            u = self.units[self.selected_idx]
            u["type"] = new_type
            if new_type == "Upgrade Placed Unit" and not u.get("target_id"):
                choices, id_map = self._get_placed_choices()
                if choices:
                    first_choice = next(iter(choices))
                    u["target_id"] = id_map[first_choice]
            self.save_config()
            self.refresh_units_ui()

    def refresh_units_ui(self):
        if not getattr(self, "_circle_drag_bound", False):
            self._circle_drag_bound = True
            self.big_map_canvas.bind("<ButtonPress-1>", self.on_map_click)
            self.big_map_canvas.bind("<B1-Motion>", self.on_map_drag)
            self.big_map_canvas.bind("<ButtonRelease-1>", self.on_map_release)

        self.lbl_units_cnt.configure(text=str(len(self.units)))

        if self.current_tab == "actions":
            self.map_container.lift()
            WinController.set_map_mode(self, True)

        self.big_map_canvas.delete("all")
        cur_map_path = self._get_mode_map_path(self.active_mode_idx)
        if os.path.exists(cur_map_path):
            pil_img = Image.open(cur_map_path).resize((VIEW_W, VIEW_H))
            self.map_photo = ImageTk.PhotoImage(pil_img)
            self.big_map_canvas.create_image(0, 0, anchor="nw", image=self.map_photo)
        else:
            self.big_map_canvas.create_text(
                414,
                337,
                text=f"Снимок карты для режима #{self.active_mode_idx + 1} ещё не сделан.\nНажми 'Capture Map (Снять карту)' сверху или справа.",
                fill=TEXT_MUTED,
                font=("Segoe UI", 14),
                justify="center",
            )

        place_idx_map = {}
        for i, u in enumerate(self.units):
            if u.get("type", "Place Unit") == "Place Unit":
                place_idx_map[u.get("id", "")] = i

        active_target_idx = -1
        if 0 <= self.selected_idx < len(self.units):
            sel_u = self.units[self.selected_idx]
            if sel_u.get("type") == "Upgrade Placed Unit":
                active_target_idx = place_idx_map.get(sel_u.get("target_id", ""), -1)

        for i, u in enumerate(self.units):
            if u.get("type", "Place Unit") != "Place Unit":
                continue
            ux = int(u.get("x", 0))
            uy = int(u.get("y", 0))
            rad = int(u.get("radius", self.area_radius))
            is_hi = (i == self.selected_idx) or (i == active_target_idx)

            if rad > 0:
                c_outline = ACCENT if is_hi else "#8E8E98"
                c_width = 2.2 if is_hi else 1.2
                self.big_map_canvas.create_oval(ux - rad, uy - rad, ux + rad, uy + rad, outline=c_outline, dash=(5, 3), width=c_width)

            fill_c = ACCENT if is_hi else "#27272D"
            txt_c = "#141417" if is_hi else "#FFFFFF"
            self.big_map_canvas.create_oval(ux - 13, uy - 13, ux + 13, uy + 13, fill=fill_c, outline="#FFFFFF", width=2.0)
            self.big_map_canvas.create_text(ux, uy, text=str(i + 1), fill=txt_c, font=("Segoe UI", 10, "bold"))

        for w in self.actions_scroll.winfo_children():
            w.destroy()

        self._active_card_lbl = None
        self._action_card_widgets = []
        for i, u in enumerate(self.units):
            is_sel = (i == self.selected_idx)
            card = ctk.CTkFrame(
                self.actions_scroll,
                fg_color="#231B20" if is_sel else "#18181D",
                border_width=1,
                border_color=ACCENT if is_sel else "#2A2A32",
                corner_radius=8,
                height=54,
            )
            card.grid(row=i // 2, column=i % 2, sticky="ew", padx=4, pady=4)
            card.grid_propagate(False)
            self._action_card_widgets.append(card)

            u_name = u.get("name", f"UNIT {i + 1}")
            u_type = u.get("type", "Place Unit")
            upg_txt = "Auto" if u.get("auto_upg", 0) else f"Upgrade {u.get('upg', 0)}"
            if u_type == "Place Unit":
                sub_txt = f"Unit {u.get('slot', 1)} · {upg_txt}"
            else:
                t_idx = place_idx_map.get(u.get("target_id", ""), -1)
                t_name = self.units[t_idx].get("name", "?") if t_idx >= 0 else "?"
                sub_txt = f"↳ {t_name} · {upg_txt}"

            lbl1 = ctk.CTkLabel(card, text=f"⋮⋮  {u_name}", font=("Segoe UI", 12, "bold"), text_color="#FFFFFF", anchor="w")
            lbl1.pack(fill="x", padx=10, pady=(6, 0))
            if is_sel:
                self._active_card_lbl = lbl1
            lbl2 = ctk.CTkLabel(card, text=f"     {sub_txt}", font=("Segoe UI", 10), text_color=TEXT_MUTED, anchor="w")
            lbl2.pack(fill="x", padx=10, pady=(0, 4))

            for widget in (card, lbl1, lbl2):
                widget.bind("<ButtonPress-1>", lambda e, idx=i: self._on_card_press(e, idx))
                widget.bind("<B1-Motion>", self._on_card_motion)
                widget.bind("<ButtonRelease-1>", self._on_card_release)
# === ЧАСТЬ 12B_1 ===
        if 0 <= self.selected_idx < len(self.units):
            u = self.units[self.selected_idx]
            u_type = u.get("type", "Place Unit")
            rad_cur = int(u.get("radius", self.area_radius))
            self.lbl_area_info.configure(text=f"This Category · Radius {rad_cur}px")
            self.lbl_ed_title.configure(text=f"Action {self.selected_idx + 1}")

            if self.ed_name.get() != u.get("name", ""):
                self.ed_name.delete(0, "end")
                self.ed_name.insert(0, u.get("name", f"UNIT {self.selected_idx + 1}"))

            self.ed_type.set(u_type)
            self.ed_slot.set(str(u.get("slot", "1")))
            self.ed_upg.set(str(u.get("upg", 0)))

            if self.ed_timeout.get() != str(u.get("timeout", 25)):
                self.ed_timeout.delete(0, "end")
                self.ed_timeout.insert(0, str(u.get("timeout", 25)))

            self.ed_ability_var.set(bool(u.get("ability", 0)))
            self.ed_use_skill_var.set(bool(u.get("use_skill", 0)))
            self.ed_auto_upg_var.set(bool(u.get("auto_upg", 0)))

            if u_type == "Place Unit":
                self.lbl_second_col.configure(text="Radius (px)")
                self.ed_target_or_rad.configure(values=("0", "15", "25", "45", "65", "90", "120"))
                self.ed_target_or_rad.set(str(rad_cur))
                self.ed_slot.configure(state="normal")
            else:
                self.lbl_second_col.configure(text="Placed Unit")
                choices, id_map = self._get_placed_choices()
                if not choices:
                    choices = ["Нет поставленных юнитов"]
                self.ed_target_or_rad.configure(values=choices)
                cur_tid = u.get("target_id", "")
                first_choice = next(iter(choices))
                matched = next((lbl for lbl, uid in id_map.items() if uid == cur_tid), first_choice)
                self.ed_target_or_rad.set(matched)
                self.ed_slot.configure(state="disabled")
        else:
            self.lbl_ed_title.configure(text="Нет выбранного действия")

    def on_name_typing(self):
        if not (0 <= self.selected_idx < len(self.units)):
            return
        raw_text = self.ed_name.get()
        self.units[self.selected_idx]["name"] = raw_text
        if getattr(self, "_active_card_lbl", None) is not None:
            try:
                self._active_card_lbl.configure(text=f"⋮⋮  {raw_text}")
            except Exception:
                pass
        self.save_config()

    def save_unit_edit(self, refresh_cards=True):
        if not (0 <= self.selected_idx < len(self.units)):
            return
        u = self.units[self.selected_idx]
        cur_text = self.ed_name.get()
        u["name"] = cur_text if cur_text != "" else u.get("name", f"UNIT {self.selected_idx + 1}")
        u_type = self.ed_type.get()
        u["type"] = u_type
        u["slot"] = self.ed_slot.get()
        u["upg"] = int(self.ed_upg.get())
        try:
            u["timeout"] = max(1, int(self.ed_timeout.get()))
        except ValueError:
            u["timeout"] = 25
        u["ability"] = 1 if self.ed_ability_var.get() else 0
        u["use_skill"] = 1 if self.ed_use_skill_var.get() else 0
        u["auto_upg"] = 1 if self.ed_auto_upg_var.get() else 0

        if u_type == "Place Unit":
            try:
                r_val = int(self.ed_target_or_rad.get())
                u["radius"] = r_val
                self.area_radius = r_val
            except ValueError:
                pass
        else:
            _, id_map = self._get_placed_choices()
            sel_lbl = self.ed_target_or_rad.get()
            if sel_lbl in id_map:
                u["target_id"] = id_map[sel_lbl]

        self.save_config()
        if refresh_cards:
            self.refresh_units_ui()

    def delete_selected_unit(self):
        if 0 <= self.selected_idx < len(self.units):
            self.units.pop(self.selected_idx)
            self.selected_idx = len(self.units) - 1
            self.save_config()
            self.refresh_units_ui()

    def refresh_modes_ui(self):
        if not self.modes:
            self.modes = [{"gamemode": "Misty Village Tower", "runs": 9999, "units": self.units}]
            self.active_mode_idx = 0

        self.lbl_modes_queued.configure(text=f"{len(self.modes)} queued")
        cur_m = self.modes[self.active_mode_idx]
        gm_name = cur_m.get("gamemode", "Misty Village Tower")
        if hasattr(self, "lbl_main_gm"):
            self.lbl_main_gm.configure(text=gm_name)
        self.mode_gm_combo.set(gm_name)
        if self.mode_runs_entry.get() != str(cur_m.get("runs", 9999)):
            self.mode_runs_entry.delete(0, "end")
            self.mode_runs_entry.insert(0, str(cur_m.get("runs", 9999)))

        for w in self.modes_scroll.winfo_children():
            w.destroy()

        for i, m in enumerate(self.modes):
            is_act = (i == self.active_mode_idx)
            row_f = ctk.CTkFrame(
                self.modes_scroll,
                fg_color="#231B20" if is_act else "#18181D",
                border_width=1,
                border_color=ACCENT if is_act else "#2A2A32",
                corner_radius=8,
                height=52,
            )
            row_f.pack(fill="x", padx=4, pady=4)
            row_f.pack_propagate(False)

            ctk.CTkLabel(row_f, text=f"{i + 1:02d}", font=("Segoe UI", 12, "bold"), text_color=ACCENT if is_act else TEXT_MUTED, width=28).pack(side="left", padx=(8, 4))

            info_col = ctk.CTkFrame(row_f, fg_color="transparent")
            info_col.pack(side="left", fill="both", expand=True, pady=5)
            ctk.CTkLabel(info_col, text=m.get("gamemode", "Mode"), font=("Segoe UI", 12, "bold"), text_color="#FFFFFF", anchor="w").pack(fill="x")
            ctk.CTkLabel(info_col, text=f"{len(m.get('units', []))} actions", font=("Segoe UI", 10), text_color=TEXT_MUTED, anchor="w").pack(fill="x")

            right_col = ctk.CTkFrame(row_f, fg_color="transparent")
            right_col.pack(side="right", padx=8, pady=4)
            ctk.CTkLabel(right_col, text=f"{m.get('runs', 9999)} runs", font=("Segoe UI", 10), text_color=TEXT_MUTED).pack(anchor="e")
            ctk.CTkButton(
                right_col,
                text="Active" if is_act else "Edit",
                width=58,
                height=20,
                font=("Segoe UI", 10, "bold"),
                fg_color=ACCENT if is_act else "#27272E",
                text_color="#141417" if is_act else TEXT_MAIN,
                hover_color=ACCENT_HOVER,
                command=lambda idx=i: self.select_mode(idx),
            ).pack(anchor="e", pady=(2, 0))
# === ЧАСТЬ 12B_2A ===
    def _refresh_walkthrough_ui(self):
        if not hasattr(self, "lbl_walk_steps"):
            return
        idx = self.active_mode_idx
        if 0 <= idx < len(self.modes):
            m = self.modes[idx]
            gm = m.get("gamemode", "Misty Village Stage")
            evs = m.get("walkthrough", [])
            self.lbl_walk_mode.configure(text=f"#{idx + 1} ({gm})")
            if getattr(self, "walk_recording", False):
                self.lbl_walk_steps.configure(text="Идёт запись (W/A/S/D)...")
            else:
                total_sec = sum(float(e.get("dt", 0.0)) for e in evs)
                self.lbl_walk_steps.configure(text=f"{len(evs)} событ. ({total_sec:.1f} с)")

    def select_mode(self, idx):
        if getattr(self, "walk_recording", False):
            self.toggle_walk_recorder()
        if 0 <= self.active_mode_idx < len(self.modes):
            self.modes[self.active_mode_idx]["units"] = list(self.units)
        self.active_mode_idx = idx
        self.units = list(self.modes[idx].get("units", []))
        self.selected_idx = 0 if self.units else -1
        self.save_config()
        self.refresh_modes_ui()
        self.refresh_units_ui()
        self._refresh_walkthrough_ui()
        self.log(f"Выбран режим #{idx + 1}: {self.modes[idx].get('gamemode')} ({len(self.units)} действий).")

    def on_mode_setup_change(self):
        if not (0 <= self.active_mode_idx < len(self.modes)):
            return
        m = self.modes[self.active_mode_idx]
        m["gamemode"] = self.mode_gm_combo.get()
        try:
            m["runs"] = max(1, int(self.mode_runs_entry.get()))
        except ValueError:
            m["runs"] = 9999
        self.save_config()
        self.refresh_modes_ui()
        self._refresh_walkthrough_ui()

    def add_new_mode(self):
        if 0 <= self.active_mode_idx < len(self.modes):
            self.modes[self.active_mode_idx]["units"] = list(self.units)
        new_idx = len(self.modes)
        new_map_file = os.path.join(IMG_DIR, f"map_mode_{new_idx}.png")
        if os.path.exists(new_map_file):
            try:
                os.remove(new_map_file)
            except Exception:
                pass
        self.modes.append({
            "gamemode": "Misty Village Stage",
            "runs": 9999,
            "units": [],
            "walkthrough": [],
        })
        self.select_mode(new_idx)

    def move_mode(self, delta):
        ni = self.active_mode_idx + delta
        if 0 <= self.active_mode_idx < len(self.modes) and 0 <= ni < len(self.modes):
            self.modes[self.active_mode_idx]["units"] = list(self.units)
            p1 = os.path.join(IMG_DIR, f"map_mode_{self.active_mode_idx}.png")
            p2 = os.path.join(IMG_DIR, f"map_mode_{ni}.png")
            tmp_p = os.path.join(IMG_DIR, "map_mode_swap.tmp.png")
            try:
                if os.path.exists(tmp_p):
                    os.remove(tmp_p)
                if os.path.exists(p1) and os.path.exists(p2):
                    os.rename(p1, tmp_p)
                    os.rename(p2, p1)
                    os.rename(tmp_p, p2)
                elif os.path.exists(p1):
                    os.rename(p1, p2)
                elif os.path.exists(p2):
                    os.rename(p2, p1)
            except Exception:
                pass
            self.modes[self.active_mode_idx], self.modes[ni] = self.modes[ni], self.modes[self.active_mode_idx]
            self.active_mode_idx = ni
            self.save_config()
            self.refresh_modes_ui()
            self.refresh_units_ui()
            self._refresh_walkthrough_ui()

    def delete_active_mode(self):
        if len(self.modes) <= 1:
            return self.log("Нельзя удалить единственный режим в списке.")
        del_idx = self.active_mode_idx
        old_total = len(self.modes)
        try:
            del_path = os.path.join(IMG_DIR, f"map_mode_{del_idx}.png")
            if os.path.exists(del_path):
                os.remove(del_path)
            for k in range(del_idx + 1, old_total):
                src_p = os.path.join(IMG_DIR, f"map_mode_{k}.png")
                dst_p = os.path.join(IMG_DIR, f"map_mode_{k - 1}.png")
                if os.path.exists(src_p):
                    if os.path.exists(dst_p):
                        os.remove(dst_p)
                    os.rename(src_p, dst_p)
        except Exception:
            pass
        self.modes.pop(del_idx)
        self.active_mode_idx = max(0, del_idx - 1)
        self.units = list(self.modes[self.active_mode_idx].get("units", []))
        self.selected_idx = 0 if self.units else -1
        self.save_config()
        self.refresh_modes_ui()
        self.refresh_units_ui()
        self._refresh_walkthrough_ui()

    def save_config_manual(self):
        self.save_config()
        self.log("Конфигурация режимов, проходок и действий сохранена!")

    def update_det_preview(self):
        name = self.det_combo.get()
        path = os.path.join(IMG_DIR, f"{name}.png")
        if os.path.exists(path):
            im = Image.open(path)
            im.thumbnail((140, 65))
            self.det_photo = ctk.CTkImage(light_image=im, dark_image=im, size=im.size)
            self.lbl_det_img.configure(image=self.det_photo, text="")
        else:
            self.lbl_det_img.configure(image="", text=f"Файл {name}.png не найден в Images\\")
# === ЧАСТЬ 12B_2B ===
    def toggle_walk_recorder(self):
        recording = getattr(self, "walk_recording", False)
        if not recording:
            self.walk_recording = True
            self._walk_events = []
            self._walk_held_vks = set()
            self._walk_last_ts = None
            self.btn_rec_walk.configure(text="Стоп и сохранить", fg_color="#D94A64", hover_color="#B8324F", text_color="#FFFFFF")
            self._refresh_walkthrough_ui()
            self.log(f"Запись проходки для режима #{self.active_mode_idx + 1} началась: идите по карте (W/A/S/D), затем нажмите 'Стоп и сохранить'.")
            self._walk_hook = keyboard.hook(self._on_walk_key_event)
        else:
            self.walk_recording = False
            hook = getattr(self, "_walk_hook", None)
            if hook is not None:
                try:
                    keyboard.unhook(hook)
                except Exception:
                    pass
                self._walk_hook = None
            now = time.time()
            for vk in list(getattr(self, "_walk_held_vks", set())):
                dt = round(now - self._walk_last_ts, 3) if self._walk_last_ts else 0.05
                self._walk_events.append({"act": "up", "vk": vk, "dt": dt})
                self._walk_last_ts = now
            self._walk_held_vks = set()

            if 0 <= self.active_mode_idx < len(self.modes):
                self.modes[self.active_mode_idx]["walkthrough"] = list(self._walk_events)
                self.save_config()

            self.btn_rec_walk.configure(text="Записать проходку", fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#141417")
            self._refresh_walkthrough_ui()
            self.log(f"Проходка для режима #{self.active_mode_idx + 1} сохранена ({len(self._walk_events)} событий)!")

    def _on_walk_key_event(self, event):
        if not getattr(self, "walk_recording", False):
            return
        scan_map = {
            17: (0x57, "W"),
            30: (0x41, "A"),
            31: (0x53, "S"),
            32: (0x44, "D"),
            57: (0x20, "SPACE"),
        }
        sc = int(getattr(event, "scan_code", 0) or 0)
        if sc not in scan_map:
            return
        vk, label = scan_map[sc]
        now = time.time()

        if event.event_type == "down":
            if vk in self._walk_held_vks:
                return
            self._walk_held_vks.add(vk)
            dt = 0.0 if self._walk_last_ts is None else round(now - self._walk_last_ts, 3)
            self._walk_last_ts = now
            self._walk_events.append({"act": "down", "vk": vk, "label": label, "dt": dt})
        elif event.event_type == "up":
            if vk not in self._walk_held_vks:
                return
            self._walk_held_vks.discard(vk)
            dt = 0.05 if self._walk_last_ts is None else round(now - self._walk_last_ts, 3)
            self._walk_last_ts = now
            self._walk_events.append({"act": "up", "vk": vk, "label": label, "dt": dt})
            self.after(0, self._refresh_walkthrough_ui)

    def clear_mode_walkthrough(self):
        if getattr(self, "walk_recording", False):
            self.toggle_walk_recorder()
        if 0 <= self.active_mode_idx < len(self.modes):
            self.modes[self.active_mode_idx]["walkthrough"] = []
            self.save_config()
            self._refresh_walkthrough_ui()
            self.log(f"Проходка для режима #{self.active_mode_idx + 1} очищена.")

    def test_current_image(self):
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return self.log("Ошибка: Roblox не найден!")
        name = self.det_combo.get()
        if name.startswith("upg_"):
            _, lvl_str = name.split("_", 1)
            if self.runner.vision.find_upg_level(hwnd, int(lvl_str)):
                self.log(f"OpenCV ОК: {name} найден в плашке UPG!")
                return
        hit = self.runner.vision.find_template(hwnd, name, 0.72)
        if hit:
            hx, hy, score = hit
            self.log(f"OpenCV ОК: {name} -> X={hx}, Y={hy} (точность {score * 100:.1f}%)")
        else:
            self.log(f"OpenCV: {name} не найден на экране.")

    def test_captcha_ocr(self):
        try:
            hwnd = WinController.get_roblox_hwnd()
            if not hwnd:
                return self.log("Ошибка: Roblox не найден!")
            is_vis = self.runner.vision.is_captcha_visible(hwnd)
            code = self.runner.vision.read_captcha_code(hwnd)
            if code:
                self.log(f"CAPTCHA ТЕСТ: окно={'ДА' if is_vis else 'НЕТ'} | распознан код -> [{code}]")
            else:
                self.log(f"CAPTCHA ТЕСТ: окно={'ДА' if is_vis else 'НЕТ'} | цифры в (237, 300)-(594, 368) не найдены.")
        except Exception as exc:
            self.log(f"CAPTCHA ТЕСТ ОШИБКА: {exc}")

    def test_camera_down(self):
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return self.log("Ошибка: Roblox не найден!")

        def _worker():
            try:
                self.log("Поворачиваю камеру вниз через первое лицо...")
                WinController.focus_roblox(hwnd)
                WinController.click_rel(hwnd, 400, 330)
                time.sleep(0.12)
                for _ in range(18):
                    win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, 120, 0)
                    time.sleep(0.025)
                time.sleep(0.15)
                for _ in range(28):
                    win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, 30, 0, 0)
                    time.sleep(0.02)
                time.sleep(0.15)
                for _ in range(24):
                    win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, -120, 0)
                    time.sleep(0.025)
                self.log("Камера повернута вниз через первое лицо.")
            except Exception as exc:
                self.log(f"Ошибка поворота камеры: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def test_all_images(self):
        hwnd = WinController.get_roblox_hwnd()
        if not hwnd:
            return self.log("Ошибка: Roblox не найден!")
        self.log("=== ТЕСТ OPENCV СКАНЕРА ===")
        found = False
        if self.runner.vision.is_captcha_visible(hwnd):
            code = self.runner.vision.read_captcha_code(hwnd)
            self.log(f"НАЙДЕНА CAPTCHA -> распознанный код: [{code}]")
            found = True
        for lvl in range(10):
            if self.runner.vision.find_upg_level(hwnd, lvl):
                self.log(f"НАЙДЕН: upg_{lvl} в плашке юнита!")
                found = True
        for name in ("play", "yes", "defeat", "ability_off", "auto_off", "next", "next_floor"):
            hit = self.runner.vision.find_template(hwnd, name, 0.75)
            if hit:
                hx, hy, score = hit
                self.log(f"НАЙДЕН: {name} -> X={hx}, Y={hy} ({score * 100:.1f}%)")
                found = True
        if not found:
            self.log("Шаблоны из Images\\ на экране не обнаружены.")

    def save_config(self):
        if 0 <= self.active_mode_idx < len(self.modes):
            self.modes[self.active_mode_idx]["units"] = list(self.units)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({
                "modes": self.modes,
                "active_mode_idx": self.active_mode_idx,
                "units": self.units,
                "ui_pts": self.ui_pts,
            }, f, indent=2)

    def load_config(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                legacy_units = data.get("units", [])
                self.modes = data.get("modes", [])
                if not self.modes:
                    self.modes = [{"gamemode": "Misty Village Tower", "runs": 9999, "units": legacy_units, "walkthrough": []}]
                for m in self.modes:
                    if m.get("gamemode") not in ("Misty Village Tower", "Misty Village Stage"):
                        m["gamemode"] = "Misty Village Stage"
                    if "walkthrough" not in m:
                        m["walkthrough"] = []
                self.active_mode_idx = min(len(self.modes) - 1, max(0, int(data.get("active_mode_idx", 0))))
                self.units = self.modes[self.active_mode_idx].get("units", legacy_units)
                for i, u in enumerate(self.units, start=1):
                    if "id" not in u:
                        u["id"] = f"legacy_{i}"
                    if "name" not in u:
                        u["name"] = f"UNIT {i}"
                    if "type" not in u:
                        u["type"] = "Place Unit"
                if self.units:
                    self.selected_idx = 0
                loaded_pts = data.get("ui_pts", {})
                for k, v in loaded_pts.items():
                    self.ui_pts.update({k: tuple(v)})
            except Exception:
                pass
        self.after(100, self._refresh_walkthrough_ui)


if __name__ == "__main__":
    app = CapysApp()
    app.mainloop()
