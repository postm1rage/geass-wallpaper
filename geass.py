"""Animated ASCII graphite sketch. F11 fullscreen, Space blink, G Geass activation, Q or Esc quit."""

import argparse
import ctypes
import math
import random
import struct
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImagePalette

FRAME_SIZE = (1920, 1080)
GLYPHS = ' .:;-`~+*xao#%&@'
DIRECTION_GLYPHS = '-\\|/'
COLOR_STEPS = 16
ART_SCALE = 1.09
EYE_SPACING = .469
EYE_SCALE = .92
EYE_RISE = .037
GEASS_STROKES = (
    ((0, .064), (.019, .022), (.076, -.010), (.113, -.039)),
    ((.025, .020), (.066, .022), (.094, .006)),
    ((.019, .032), (.052, .048), (.072, .038)),
    ((0, .064), (0, .092)),
)
FRAME_INTERVAL = 1 / 60
MIN_PUPIL = .085
MAX_PUPIL = .225
DEFAULT_PUPIL = .153
GLITCH_DURATION = .94
GLITCH_COOLDOWN = 1.15


def smoothstep(value):
    value = np.clip(value, 0, 1)
    return value * value * (3 - 2 * value)


def blink_opening(elapsed):
    if elapsed < .070:
        return 1 - smoothstep(elapsed / .070)
    if elapsed < .100:
        return 0.
    if elapsed >= .240:
        return 1.
    return float(smoothstep((elapsed - .100) / .140))


def follow_gaze(gaze, velocity, target, dt):
    """Make a fast saccade with a damped finish at the new fixation point."""
    distance = math.hypot(target[0] - gaze[0], target[1] - gaze[1])
    rate = 21 + 10 * min(distance, 1.)
    decay = math.exp(-rate * dt)
    positions, speeds = [], []
    for current, speed, aim in zip(gaze, velocity, target):
        offset = current - aim
        drift = (speed + rate * offset) * dt
        position = aim + (offset + drift) * decay
        bounded = max(-1., min(1., position))
        positions.append(bounded)
        speeds.append((speed - rate * drift) * decay if bounded == position else 0.)
    return tuple(positions), tuple(speeds)


def build_atlas(cell_width, cell_height):
    size = min(round(cell_width / .60), cell_height)
    for name in ('consola.ttf', 'DejaVuSansMono.ttf'):
        try:
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default()

    def draw_glyph(char):
        tile = Image.new('L', (cell_width, cell_height))
        ImageDraw.Draw(tile).text((cell_width / 2, cell_height / 2), char,
                                  font=font, fill=255, anchor='mm')
        return np.asarray(tile)

    coverage = sorted(map(draw_glyph, GLYPHS), key=lambda tile: tile.sum())
    directional = list(map(draw_glyph, DIRECTION_GLYPHS))
    mask = np.stack(coverage + directional * 2).astype(np.float32) / 255
    tone = np.concatenate((np.linspace(0, 1, len(GLYPHS), dtype=np.float32),
                           np.repeat(np.array([.50, .86], dtype=np.float32), len(directional))))
    base = .76 * smoothstep((tone - .30) / .70)
    ink = base[None, :, None, None] + (1 - base[None, :, None, None]) * mask[None]
    strength = np.linspace(.92, 1., COLOR_STEPS, dtype=np.float32)[:, None, None, None]
    luminance = np.rint(ink * strength * 15).astype(np.uint8)
    return (luminance << 4) | np.arange(COLOR_STEPS, dtype=np.uint8)[:, None, None, None]


def eye_palette():
    graphite, pigment = np.indices((16, 16), dtype=np.float32)
    white = np.array([249, 249, 249], dtype=np.float32)
    ruby = np.clip((pigment - 10) / 5, 0, 1)[..., None]
    ink = np.where(pigment[..., None] >= 11, white + ruby * [6, -206, -139], [94, 21, 43])
    ink[pigment == 10] = [255, 160, 190]
    return np.rint(ink * (graphite[..., None] / 15)).reshape((-1, 3)).astype(np.uint8)


class EyeRenderer:
    def __init__(self, width, height):
        fit = min(width / FRAME_SIZE[0], height / FRAME_SIZE[1])
        self.cell_width = max(4, round(9 * fit))
        self.cell_height = max(7, round(15 * fit))
        self.cols = max(2, math.ceil(width / self.cell_width))
        self.rows = max(2, math.ceil(height / self.cell_height))
        self.width = self.cols * self.cell_width
        self.height = self.rows * self.cell_height
        self.half_span = ART_SCALE * min(width, height * FRAME_SIZE[0] / FRAME_SIZE[1]) * .5
        self.atlas = build_atlas(self.cell_width, self.cell_height)
        self.palette = eye_palette()

        x = (((np.arange(self.cols, dtype=np.float32) + .5) * self.cell_width - .5 * self.width)
             / self.half_span)[None, :]
        y = (((np.arange(self.rows, dtype=np.float32) + .5) * self.cell_height - .5 * self.height)
             / self.half_span)[:, None]
        rng = np.random.default_rng(307)
        self.grain = rng.random((self.rows, self.cols), dtype=np.float32)
        self.pencil = .79 + .21 * self.grain
        self.light_axis = x + .39 * y
        self.light_height = y
        middle = self.cols // 2
        self.eyes = []
        for side, columns in ((-1, slice(0, middle)), (1, slice(middle, None))):
            local_x = (side * x[:, columns] - EYE_SPACING) / EYE_SCALE
            local_y = (y + EYE_RISE) / EYE_SCALE + side * .006
            brow = self.draw_brow(local_x, local_y)
            hatch = (.5 + .5 * np.sin(164 * (local_x + .60 * local_y) + .57 * np.sin(32 * local_y))) ** 3
            self.eyes.append((side, columns, local_x, local_y, brow, hatch))

    def stroke(self, distance, width):
        return 1 - smoothstep((np.abs(distance) - width * .51) / (width * .57 + .0025))

    def draw_brow(self, x, y):
        rise = smoothstep((x + .358) / .126)
        tail = smoothstep((x + .19) / .56)
        ridge = -.151 - .068 * rise + .066 * tail
        thickness = (.013 + .033 * rise) * (1 - .94 * tail)
        taper = smoothstep((x + .367) / .025) * (1 - smoothstep((x - .305) / .058))
        return self.stroke(y - ridge + .002 * np.sin(51 * x), thickness) * taper

    def pupil_center(self, gaze):
        return .019 + .087 * gaze[0], .071 + .047 * gaze[1]

    def pupil_target(self, pointer, gaze):
        px, py = (coordinate / self.half_span for coordinate in pointer)
        distance = math.inf
        for side in (-1, 1):
            x, y = self.pupil_center((side * gaze[0], gaze[1]))
            distance = min(distance, math.hypot(px - side * (EYE_SPACING + EYE_SCALE * x),
                                                py - EYE_SCALE * (y - side * .006) + EYE_RISE))
        response = float(smoothstep((distance - .033) / .59))
        return MIN_PUPIL * (1 - response) + MAX_PUPIL * response

    def lid_positions(self, x, gaze, opening):
        gx, gy = gaze
        lift = smoothstep((x + .34) / .15) * (1 - smoothstep((x - .30) / .115))
        upper = .043 - .049 * (x + .33) - .013 * smoothstep((x + .32) / .14) + .031 * gy * lift
        lower = .204 - .177 * smoothstep((x - .158) / .265)
        lower -= .129 * (1 - smoothstep((x + .336) / .142))
        lower += (.019 * gy - .011 * smoothstep((-gx * x - .02) / .34)) * lift
        seam = .72 * upper + .28 * lower
        return seam + (upper - seam) * opening, seam + (lower - seam) * opening

    def geass_symbol(self, u, v, t):
        distance = np.full(u.shape, np.inf, dtype=np.float32)
        x = np.abs(u)
        for index, stroke in enumerate(GEASS_STROKES):
            width = .009 if index == 0 else .0055
            for (ax, ay), (bx, by) in zip(stroke, stroke[1:]):
                dx, dy = bx - ax, by - ay
                path = np.clip(((x - ax) * dx + (v - ay) * dy) / (dx * dx + dy * dy), 0, 1)
                edge = np.hypot(x - ax - path * dx, v - ay - path * dy) - width * (1 - .30 * path)
                distance = np.minimum(distance, edge)
        core = 1 - smoothstep((distance + .002) / .010)
        halo = (1 - smoothstep(distance / .023)) * (.84 + .16 * math.sin(t * 3.))
        return core, halo

    def draw_eye(self, x, y, brow, hatch, grain, gaze, opening, t, pupil_radius):
        upper, lower = self.lid_positions(x, gaze, opening)
        left = smoothstep((x + .343) / .035)
        right = 1 - smoothstep((x - .403) / .083)
        exposure = smoothstep(np.minimum(y - upper, lower - y) / .012) * left * right
        px, py = self.pupil_center(gaze)
        u, v = x - px, y - py
        radius = np.hypot(u * (1 + .10 * abs(gaze[0])), v)
        iris_radius = .151
        iris = 1 - smoothstep((radius - iris_radius) / .009)
        pupil = 1 - smoothstep((radius - .55 * pupil_radius) / .009)
        ring = self.stroke(radius - iris_radius + .008, .014)
        angle = np.arctan2(v, u)
        fibres = (.5 + .5 * np.sin(29 * angle + 73 * radius + .65 * np.sin(7 * angle))) ** 2
        iris_shade = (.25 + .31 * hatch + .18 * fibres + .20 * smoothstep(-v / .11)) * iris
        iris_shade = np.maximum(iris_shade, .90 * ring)
        iris_shade = np.maximum(iris_shade, pupil)
        cutout, halo = self.geass_symbol(u, v, t)
        iris_shade = np.maximum(iris_shade, .72 * halo)
        inner_shadow = .13 * np.exp(-((y - upper - .020) / .018) ** 2)
        drawing = np.maximum(iris_shade, inner_shadow) * exposure * (1 - cutout * iris)

        liner_width = .026 + .014 * smoothstep((x + .21) / .61)
        liner = self.stroke(y - upper, liner_width) * left * right
        lower_weight = smoothstep((x + .229) / .111) * (1 - smoothstep((x - .403) / .035))
        lower_width = .011 + .030 * smoothstep((x - .13) / .26)
        outline = self.stroke(y - lower, lower_width) * lower_weight
        # Two tapered lashes continue the stroke at the inner corner.
        lash = np.zeros_like(drawing)
        for root, length, drop in ((-.302, .101, .090), (-.257, .057, .071)):
            along = np.clip((root - x) / length, 0, 1)
            tip = upper + drop * along
            gate = smoothstep((root - x + .011) / .021) * (1 - smoothstep((along - .85) / .15))
            lash = np.maximum(lash, self.stroke(y - tip, .021 * (1 - .88 * along)) * gate)
        wing = self.stroke(y - upper + .012, .023) * smoothstep((x - .313) / .104) * right
        crease_gate = smoothstep((x + .262) / .084) * (1 - smoothstep((x - .071) / .123))
        crease = self.stroke(y - upper + .084 + .022 * smoothstep((x + .25) / .13), .011) * crease_gate
        graphite = np.maximum.reduce((drawing, liner, .92 * outline, lash, wing, .79 * crease, brow))
        colored = (iris * exposure > .36) & (drawing >= graphite)
        pigment = np.where(colored, (12 + 3 * iris) / 15, grain * (5 / 15))
        return graphite, pigment

    def surface(self, gaze, opening, t, pupil_radius=DEFAULT_PUPIL):
        graphite = np.empty_like(self.grain)
        pigment = np.empty_like(self.grain)
        for side, columns, x, y, brow, hatch in self.eyes:
            graphite[:, columns], pigment[:, columns] = self.draw_eye(
                x, y, brow, hatch, self.grain[:, columns], (side * gaze[0], gaze[1]),
                opening, t, pupil_radius)
        return graphite * self.pencil, pigment

    def glyph_indices(self, light):
        level = np.rint(light * (len(GLYPHS) - 1)).astype(np.uint8)
        dy, dx = np.gradient(light, self.cell_height / self.cell_width, 1.)
        strength = np.hypot(dx, dy)
        edges = (strength > .147 + .10 * light) & (light >= .24) & (light <= .82)
        # The tangent is perpendicular to the gradient. Angles are measured
        # clockwise because the raster's vertical coordinate grows downwards.
        angle = np.arctan2(dx[edges], -dy[edges])
        direction = np.rint(angle * (4 / math.pi)).astype(np.intp) % len(DIRECTION_GLYPHS)
        weight = (light[edges] >= .54) * len(DIRECTION_GLYPHS)
        level[edges] = len(GLYPHS) + weight + direction
        return level

    def shade(self, light, tint, gaze, t):
        gx, gy = gaze
        focus = .46 * gx + .18 * math.sin(t * 1.18)
        sweep = self.light_axis - focus
        reflection = np.exp(-(sweep / .48) ** 2)
        highlight = np.exp(-((sweep - .21) / .085) ** 2)
        height = np.clip(.65 - .70 * (self.light_height - .13 * gy), .26, 1.)
        red = tint >= (11 / 15)
        pulse = .5 + .5 * math.sin(t * 4.2)
        gain = .88 + height * (.15 * reflection + .14 * highlight)
        gain += red * (.035 + .13 * pulse)
        return light * gain

    def cast_geass(self, light, tint, gaze, opening, age, intensity):
        if not 0 <= age < GLITCH_DURATION or opening <= 0:
            return light, tint
        # A seal gathers around each pupil, draws its wings, then locks into place.
        p = age / GLITCH_DURATION
        charge = float(smoothstep(p / .37))
        settle = 1 - float(smoothstep((p - .67) / .33))
        for side, columns, x, y, _, _ in self.eyes:
            cx, cy = self.pupil_center((side * gaze[0], gaze[1]))
            u, v = x - cx, y - cy
            radius = np.hypot(u, 1.14 * v)
            angle = np.arctan2(v, u)
            angle_track = angle + side * (5.1 * p)
            rim_radius = .287 - .128 * charge
            rim = np.exp(-((radius - rim_radius) / .011) ** 2)
            arcs = smoothstep((np.cos(3 * angle_track) + .43) / .88)
            ticks = smoothstep((np.cos(23 * angle_track) - .65) / .32)
            outer = np.exp(-((radius - rim_radius - .027) / .014) ** 2) * ticks
            scale = 1.43 - .43 * charge
            core, halo = self.geass_symbol(u / scale, v / scale, age)
            draw = smoothstep((.19 * charge - np.abs(u) - .024) / .031)
            trace = core * draw
            current = light[:, columns]
            latch = math.exp(-((p - .46) / .095) ** 2)
            imprint = np.maximum(.97 * trace, .53 * halo * draw)
            energy = np.maximum(imprint, (.65 * rim * arcs + .57 * outer) * (1 - .60 * charge))
            energy *= opening * intensity * settle * (.71 + .29 * latch)
            tint[:, columns] = np.where(energy > .12, 1., tint[:, columns])
            tint[:, columns] = np.where((trace > .58) & (energy > .46), 10 / 15, tint[:, columns])
            light[:, columns] = np.maximum(current, energy)
        return light, tint

    def raster(self, gaze=(0., 0.), opening=1., t=0., pupil_radius=DEFAULT_PUPIL,
               glitch_age=math.inf, glitch_intensity=1.):
        light, tint = self.surface(gaze, opening, t, pupil_radius)
        light = self.shade(light, tint, gaze, t)
        light, tint = self.cast_geass(light, tint, gaze, opening, glitch_age, glitch_intensity)
        level = self.glyph_indices(np.clip(light, 0, 1))
        color = np.rint(np.clip(tint, 0, 1) * (COLOR_STEPS - 1)).astype(np.uint8)
        tiles = self.atlas[color, level]
        return tiles.transpose(0, 2, 1, 3).reshape(self.height, self.width)

    def to_image(self, pixels):
        image = Image.fromarray(pixels)
        image.putpalette(ImagePalette.raw('RGB', self.palette.tobytes()))
        return image

    def render(self, *args, **kwargs):
        return self.to_image(self.raster(*args, **kwargs)).convert('RGBA')


class EyeWindow:
    def __init__(self, root, wallpaper=None):
        import tkinter as tk
        from PIL import ImageTk

        self.root = root
        self.wallpaper = wallpaper
        self.wallpaper_sleeping = False
        self.desktop_widgets_shown = False
        self.wallpaper_close = None
        self.wallpaper_open = None
        self.lid_opening = 0. if wallpaper else 1.
        self.photo_type = ImageTk.PhotoImage
        self.canvas = tk.Canvas(root, bg='black', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.item = self.canvas.create_image(0, 0)
        self.photo = None
        self.presenter = WindowsPresenter() if sys.platform == 'win32' else None
        self.renderer = None
        self.viewport = None
        self.gaze = (0., 0.)
        self.gaze_velocity = (0., 0.)
        self.pupil_radius = DEFAULT_PUPIL
        self.start = self.last = self.deadline = time.perf_counter()
        self.blink_time = -math.inf
        self.glitch_time = -math.inf
        self.glitch_intensity = 1.
        self.next_glitch = self.start + .52
        self.next_blink = self.start + random.uniform(2.5, 4.5)
        self.fullscreen = False

        root.title('ASCII Eye')
        root.minsize(320, 180)
        width = min(FRAME_SIZE[0], int(root.winfo_screenwidth() * .83),
                    int(root.winfo_screenheight() * .83 * 16 / 9))
        root.geometry(f'{width}x{round(width * 9 / 16)}')
        root.bind('<Escape>', lambda event: root.destroy())
        root.bind('<q>', lambda event: root.destroy())
        root.bind('<F11>', self.toggle_fullscreen)
        root.bind('<space>', lambda event: self.blink(time.perf_counter()))
        root.bind('<g>', self.trigger_glitch)
        root.after_idle(self.tick)

    def blink(self, now):
        self.blink_time = now
        self.next_blink = now + random.uniform(2.8, 6.2)

    def trigger_glitch(self, event):
        self.start_glitch(time.perf_counter(), 1.)

    def start_glitch(self, now, intensity):
        self.glitch_time = now
        self.glitch_intensity = intensity
        self.next_glitch = now + GLITCH_COOLDOWN

    def toggle_fullscreen(self, event):
        self.fullscreen = not self.fullscreen
        self.root.attributes('-fullscreen', self.fullscreen)

    def tick(self):
        now = time.perf_counter()
        if self.wallpaper:
            if not self.wallpaper.user.IsWindow(self.wallpaper.handle):
                self.root.destroy()
                return
            width, height = self.wallpaper.size
        else:
            width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 32 or height < 32 or (not self.wallpaper and not self.canvas.winfo_viewable()):
            self.root.after(100, self.tick)
            return
        if self.viewport != (width, height):
            self.viewport = width, height
            self.renderer = EyeRenderer(width, height)
            self.renderer_center = width / 2, height / 2
            self.canvas.coords(self.item, *self.renderer_center)
            self.photo = None

        if self.wallpaper:
            if not self.wallpaper.is_desktop_active():
                self.desktop_widgets_shown = False
                if not self.wallpaper_sleeping:
                    if self.wallpaper_close is None:
                        self.wallpaper_close = now, self.lid_opening
                        self.wallpaper_open = None
                    started, initial = self.wallpaper_close
                    self.lid_opening = initial * (1 - float(smoothstep((now - started) / .21)))
                    pixels = self.renderer.raster(self.gaze, self.lid_opening, now - self.start,
                                                  self.pupil_radius)
                    if not self.presenter.present(self.wallpaper.handle, pixels, width, height):
                        self.root.destroy()
                        return
                    if self.lid_opening > 0.:
                        self.root.after(16, self.tick)
                        return
                    self.wallpaper_sleeping = True
                    self.wallpaper.set_fast_timer(False)
                self.root.after(150, self.tick)
                return
            if not self.desktop_widgets_shown:
                self.desktop_widgets_shown = True
                # Explorer can reorder desktop windows after the focus change.
                self.root.after(180, self.wallpaper.restore_themia, self.root)
            if self.wallpaper_close is not None:
                self.wallpaper_sleeping = False
                self.wallpaper_close = None
                self.wallpaper_open = now, self.lid_opening
                self.gaze_velocity = (0., 0.)
                self.deadline = self.last = now
                self.glitch_time = -math.inf
                self.next_glitch = now + .52
                self.next_blink = now + random.uniform(2.8, 6.2)
                self.blink_time = -math.inf
            self.wallpaper.set_fast_timer(True)

        if now >= self.next_blink:
            self.blink(now)
        cx, cy = self.renderer_center
        if self.wallpaper:
            px, py = self.wallpaper.pointer()
            dx, dy = px - cx, py - cy
        else:
            px, py = self.canvas.winfo_pointerxy()
            dx = px - self.canvas.winfo_rootx() - cx
            dy = py - self.canvas.winfo_rooty() - cy
        target = (math.tanh(dx / (self.renderer.half_span * .62)),
                  math.tanh(dy / (self.renderer.half_span * .3375)))
        dt = now - self.last
        self.gaze, self.gaze_velocity = follow_gaze(self.gaze, self.gaze_velocity, target, dt)
        pupil = self.renderer.pupil_target((dx, dy), self.gaze)
        response = 1 - math.exp(-(12 if pupil < self.pupil_radius else 6) * dt)
        pupil_change = response * (pupil - self.pupil_radius)
        self.pupil_radius += pupil_change
        if now >= self.next_glitch:
            saccade = (math.hypot(*self.gaze_velocity) - 5.3) / 5.
            constriction = (-pupil_change / max(dt, .001) - .54) / .79
            reaction = max(saccade, constriction)
            if reaction > .15:
                self.start_glitch(now, .57 + .43 * min(reaction, 1.))
        self.last = now
        opening = blink_opening(now - self.blink_time)
        if self.wallpaper_open is not None:
            started, initial = self.wallpaper_open
            progress = float(smoothstep((now - started) / .17))
            opening = min(opening, initial + (1 - initial) * progress)
            if progress >= 1.:
                self.wallpaper_open = None
        self.lid_opening = opening
        glitch_age = now - self.glitch_time
        pixels = self.renderer.raster(self.gaze, opening, now - self.start,
                                      self.pupil_radius, glitch_age, self.glitch_intensity)
        hwnd = self.wallpaper.handle if self.wallpaper else self.canvas.winfo_id()
        if self.presenter is None or not self.presenter.present(hwnd, pixels, width, height):
            if self.wallpaper:
                self.root.destroy()
                return
            self.presenter = None
            image = self.renderer.to_image(pixels)
            if self.photo is None:
                self.photo = self.photo_type(image, master=self.root)
                self.canvas.itemconfigure(self.item, image=self.photo)
            else:
                self.photo.paste(image)
        self.deadline += FRAME_INTERVAL
        finished = time.perf_counter()
        if self.deadline < finished - FRAME_INTERVAL:
            self.deadline = finished
        self.root.after(max(0, round((self.deadline - finished) * 1000)), self.tick)


class WindowsPresenter:
    """Transfer the indexed glyph raster directly into the Tk client window."""

    def __init__(self):
        from ctypes import wintypes
        self.user = ctypes.windll.user32
        self.user.GetDC.argtypes = [wintypes.HWND]
        self.user.GetDC.restype = wintypes.HDC
        self.user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.blit = ctypes.windll.gdi32.StretchDIBits
        self.blit.argtypes = ([wintypes.HDC] + [ctypes.c_int] * 8
                              + [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.DWORD])
        self.blit.restype = ctypes.c_int
        self.bitmap_info = ctypes.create_string_buffer(40 + 256 * 4)
        colors = np.zeros((256, 4), dtype=np.uint8)
        colors[:, :3] = eye_palette()[:, ::-1]
        ctypes.memmove(ctypes.addressof(self.bitmap_info) + 40, colors.ctypes.data, colors.nbytes)
        self.shape = None
        self.buffer = None

    def present(self, hwnd, pixels, width, height):
        rows, cols = pixels.shape
        if self.shape != pixels.shape:
            self.shape = pixels.shape
            stride = (cols + 3) & ~3
            self.buffer = np.empty((rows, stride), dtype=np.uint8) if stride != cols else None
            struct.pack_into('<IiiHHIIiiII', self.bitmap_info, 0,
                             40, cols, -rows, 1, 8, 0, stride * rows, 0, 0, 256, 0)
        if self.buffer is not None:
            self.buffer[:, :cols] = pixels
            pixels = self.buffer
        dc = self.user.GetDC(hwnd)
        if not dc:
            return False
        try:
            return self.blit(dc, (width - cols) // 2, (height - rows) // 2, cols, rows,
                             0, 0, cols, rows, pixels.ctypes.data, self.bitmap_info, 0, 0x00CC0020) > 0
        finally:
            self.user.ReleaseDC(hwnd, dc)


class DesktopWallpaper:
    TITLE = 'Lelouch ASCII Wallpaper'

    def __init__(self):
        from ctypes import wintypes as w

        self.user = user = ctypes.WinDLL('user32', use_last_error=True)
        user.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
        user.FindWindowW.restype = w.HWND
        user.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
        user.FindWindowExW.restype = w.HWND
        user.GetForegroundWindow.restype = w.HWND
        user.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
        user.IsIconic.argtypes = [w.HWND]
        user.GetAncestor.argtypes = [w.HWND, w.UINT]
        user.GetAncestor.restype = w.HWND
        user.IsWindow.argtypes = [w.HWND]
        user.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
        user.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
        user.ScreenToClient.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
        user.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        user.DestroyWindow.argtypes = [w.HWND]
        user.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
        user.SetLayeredWindowAttributes.argtypes = [w.HWND, w.DWORD, w.BYTE, w.DWORD]
        user.SendMessageTimeoutW.argtypes = [
            w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)]
        user.CreateWindowExW.argtypes = (
            [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4
            + [w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p])
        user.CreateWindowExW.restype = w.HWND

        progman = user.FindWindowW('Progman', None)
        if not progman:
            raise RuntimeError('Windows Desktop is unavailable.')
        icons = user.FindWindowExW(progman, None, 'SHELLDLL_DefView', None)
        raised = icons and user.GetWindowLongW(progman, -20) & 0x00200000
        # Ask Explorer to expose its wallpaper layer.
        result = ctypes.c_size_t()
        user.SendMessageTimeoutW(progman, 0x052C, 13 if raised else 0, 1 if raised else 0,
                                 2, 1000, ctypes.byref(result))
        if raised:
            parent, after, desktop_owner = progman, icons, progman
        else:
            parent, desktop_owner = self.find_worker()
            after = 1  # HWND_BOTTOM
        if not parent:
            raise RuntimeError('Explorer did not expose a wallpaper layer.')
        if user.FindWindowExW(parent, None, 'Static', self.TITLE):
            raise RuntimeError('The wallpaper is already running.')

        rect = w.RECT()
        if not user.GetClientRect(parent, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.size = rect.right, rect.bottom
        self.desktop_windows = (progman, desktop_owner)
        self.fast_timer = False
        exstyle = 0x08000020 | (0x00080000 if raised else 0)  # no activate, transparent, layered
        self.handle = user.CreateWindowExW(exstyle, 'Static', self.TITLE, 0x40000000,
                                           0, 0, *self.size, parent, None, None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if raised and not user.SetLayeredWindowAttributes(self.handle, 0, 255, 2):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())
        if not user.SetWindowPos(self.handle, after, 0, 0, *self.size, 0x0050):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def find_worker(self):
        user = self.user
        owner = None
        while True:
            owner = user.FindWindowExW(None, owner, None, None)
            if not owner:
                return None, None
            if user.FindWindowExW(owner, None, 'SHELLDLL_DefView', None):
                return user.FindWindowExW(None, owner, 'WorkerW', None), owner

    def is_desktop_active(self):
        foreground = self.user.GetForegroundWindow()
        return bool(foreground and self.user.GetAncestor(foreground, 2) in self.desktop_windows)

    def restore_themia(self, root):
        if not self.is_desktop_active():
            return
        window = self.user.FindWindowW('Tauri Window', 'Themia')
        if window:
            if self.user.IsIconic(window):
                self.user.ShowWindowAsync(window, 4)  # SW_SHOWNOACTIVATE
            # Show Desktop also suppresses visible, non-minimized windows.
            # Reinsert Themia into the normal stack without activating it.
            if self.user.SetWindowPos(window, -1, 0, 0, 0, 0, 0x0053):
                root.after(110, self.user.SetWindowPos, window, -2, 0, 0, 0, 0, 0x0053)

    def set_fast_timer(self, active):
        if active == self.fast_timer:
            return
        if active:
            self.fast_timer = ctypes.windll.winmm.timeBeginPeriod(1) == 0
        else:
            ctypes.windll.winmm.timeEndPeriod(1)
            self.fast_timer = False

    def pointer(self):
        from ctypes import wintypes
        point = wintypes.POINT()
        self.user.GetCursorPos(ctypes.byref(point))
        self.user.ScreenToClient(self.handle, ctypes.byref(point))
        return point.x, point.y

    def close(self):
        self.set_fast_timer(False)
        if self.user.IsWindow(self.handle):
            self.user.DestroyWindow(self.handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', metavar='PNG', help='save a 1920x1080 still')
    parser.add_argument('--wallpaper', action='store_true', help='run as a live Windows wallpaper')
    args = parser.parse_args()
    if args.render:
        eye = EyeRenderer(*FRAME_SIZE)
        preview = eye.render((.16, -.18), t=1.4)
        left = (preview.width - FRAME_SIZE[0]) // 2
        top = (preview.height - FRAME_SIZE[1]) // 2
        preview.crop((left, top, left + FRAME_SIZE[0], top + FRAME_SIZE[1])).convert('RGB').save(args.render)
        return

    import tkinter as tk

    windows = sys.platform == 'win32'
    if args.wallpaper and not windows:
        parser.error('--wallpaper requires Windows Explorer')
    if windows:
        ctypes.windll.user32.SetProcessDPIAware()
        if not args.wallpaper:
            ctypes.windll.winmm.timeBeginPeriod(1)
    wallpaper = None
    try:
        root = tk.Tk()
        if args.wallpaper:
            root.withdraw()
            wallpaper = DesktopWallpaper()
        EyeWindow(root, wallpaper)
        root.mainloop()
    finally:
        if wallpaper:
            wallpaper.close()
        if windows and not args.wallpaper:
            ctypes.windll.winmm.timeEndPeriod(1)


if __name__ == '__main__':
    main()

