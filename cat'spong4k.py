#!/usr/bin/env python3
"""
ULTRA!PONG - Famicom-style Pong
pygame, 600x400 window, 60 FPS, 300x200 virtual "PPU" scaled 2x
Audio: synthesized 2A03-style pulse + LFSR noise (no samples, no numpy)

Controls:
  TITLE : 1 = 1P vs CPU, 2 = 2P
  P1    : W / S
  P2    : UP / DOWN
  ENTER : pause / continue   ESC : quit
"""
import array
import math
import random
import sys

import pygame

W, H, SCALE = 600, 400, 2
VW, VH = W // SCALE, H // SCALE
FPS = 60
WIN_SCORE = 11

# NES palette picks
BLACK = (0, 0, 0)
WHITE = (252, 252, 252)
GREY = (124, 124, 124)

PADDLE_W, PADDLE_H = 4, 24
BALL = 4
P_SPEED = 3.2
CPU_SPEED = 2.6
BALL_START = 2.2
BALL_MAX = 5.5
BALL_ACCEL = 0.18
# 8 paddle segments -> bounce angles (degrees), like the original hardware
ANGLES = (-60, -45, -30, -15, 15, 30, 45, 60)

# 3x5 Pong-style block digits
DIGITS = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("001", "001", "001", "001", "001"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "001", "001", "001"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
}


# ---------------------------------------------------------------- audio (2A03-ish)
class APU:
    def __init__(self):
        self.ok = False
        try:
            info = pygame.mixer.get_init()
            if not info:
                return
            self.rate, _, self.ch = info
            self.paddle = self._snd(self._pulse(490, 45, 0.5))
            self.wall = self._snd(self._pulse(245, 45, 0.5))
            self.score = self._snd(self._mix(self._pulse(490, 240, 0.25, env=True),
                                             self._noise(240)))
            self.start = self._snd(self._seq([(523, 60), (659, 60), (784, 60), (1047, 140)]))
            self.pause = self._snd(self._seq([(988, 50), (1319, 90)]))
            self.ok = True
        except (pygame.error, ValueError):
            self.ok = False

    def _pulse(self, freq, ms, duty=0.5, vol=0.22, env=False):
        n = int(self.rate * ms / 1000)
        per = self.rate / freq
        hi = 32767 * vol
        s = array.array("h", bytes(2 * n))
        for i in range(n):
            lv = (int(15 * (1 - i / n)) / 15) if env else 1.0  # 4-bit volume steps
            a = int(hi * lv)
            s[i] = a if (i % per) < per * duty else -a
        return s

    def _noise(self, ms, vol=0.16, period=10):
        n = int(self.rate * ms / 1000)
        hi = 32767 * vol
        s = array.array("h", bytes(2 * n))
        lfsr = 1
        for i in range(n):
            if i % period == 0:  # 15-bit LFSR, long mode
                fb = (lfsr ^ (lfsr >> 1)) & 1
                lfsr = (lfsr >> 1) | (fb << 14)
            a = int(hi * int(15 * (1 - i / n)) / 15)
            s[i] = a if lfsr & 1 else -a
        return s

    def _seq(self, notes):
        out = array.array("h")
        for f, ms in notes:
            out.extend(self._pulse(f, ms, 0.125, env=True))
        return out

    @staticmethod
    def _mix(a, b):
        n = max(len(a), len(b))
        out = array.array("h", bytes(2 * n))
        for i in range(n):
            v = (a[i] if i < len(a) else 0) + (b[i] if i < len(b) else 0)
            out[i] = max(-32768, min(32767, v))
        return out

    def _snd(self, s):
        if self.ch == 2:
            st = array.array("h", bytes(4 * len(s)))
            st[0::2] = s
            st[1::2] = s
            s = st
        return pygame.mixer.Sound(buffer=s.tobytes())

    def play(self, name):
        if self.ok:
            getattr(self, name).play()


# ---------------------------------------------------------------- game objects
class Paddle:
    def __init__(self, x):
        self.x = x
        self.y = (VH - PADDLE_H) / 2

    def move(self, dy):
        self.y = max(0.0, min(VH - PADDLE_H, self.y + dy))

    def rect(self):
        return pygame.Rect(int(self.x), int(self.y), PADDLE_W, PADDLE_H)


class Game:
    def __init__(self, apu):
        self.apu = apu
        self.font = pygame.font.Font(None, 16)
        self.big = pygame.font.Font(None, 32)
        self.frame = 0
        self.state = "title"
        self.cpu = True
        self.reset()

    def reset(self):
        self.left = Paddle(12)
        self.right = Paddle(VW - 12 - PADDLE_W)
        self.score = [0, 0]
        self.paused = False
        self.cpu_err = 0.0
        self.serve(random.choice((-1, 1)))

    def serve(self, direction):
        self.bx = (VW - BALL) / 2
        self.by = random.uniform(VH * 0.25, VH * 0.75)
        self.speed = BALL_START
        ang = math.radians(random.choice((-30, -15, 15, 30)))
        self.vx = direction * self.speed * math.cos(ang)
        self.vy = self.speed * math.sin(ang)
        self.serve_timer = 60  # one second, ball hidden

    # ------------------------------------------------------------ input
    def key(self, k):
        if k == pygame.K_ESCAPE:
            pygame.quit()
            sys.exit()
        if self.state == "title":
            if k in (pygame.K_1, pygame.K_KP1, pygame.K_2, pygame.K_KP2):
                self.cpu = k in (pygame.K_1, pygame.K_KP1)
                self.reset()
                self.state = "play"
                self.apu.play("start")
        elif self.state == "play":
            if k in (pygame.K_RETURN, pygame.K_p):
                self.paused = not self.paused
                self.apu.play("pause")
        elif self.state == "over" and k == pygame.K_RETURN:
            self.state = "title"

    # ------------------------------------------------------------ logic
    def update(self, keys):
        self.frame += 1
        if self.state != "play" or self.paused:
            return

        if keys[pygame.K_w]:
            self.left.move(-P_SPEED)
        if keys[pygame.K_s]:
            self.left.move(P_SPEED)
        if self.cpu:
            self.run_cpu()
        else:
            if keys[pygame.K_UP]:
                self.right.move(-P_SPEED)
            if keys[pygame.K_DOWN]:
                self.right.move(P_SPEED)

        if self.serve_timer > 0:
            self.serve_timer -= 1
            return

        self.bx += self.vx
        self.by += self.vy

        # top / bottom bounce
        if self.by < 0:
            self.by, self.vy = 0, -self.vy
            self.apu.play("wall")
        elif self.by > VH - BALL:
            self.by, self.vy = VH - BALL, -self.vy
            self.apu.play("wall")

        ball = pygame.Rect(int(self.bx), int(self.by), BALL, BALL)
        if self.vx < 0 and ball.colliderect(self.left.rect()):
            self.bx = self.left.x + PADDLE_W
            self.bounce(self.left, 1)
            self.cpu_err = random.uniform(-9, 9)
        elif self.vx > 0 and ball.colliderect(self.right.rect()):
            self.bx = self.right.x - BALL
            self.bounce(self.right, -1)

        # scoring
        if self.bx < -BALL:
            self.point(1)
        elif self.bx > VW:
            self.point(0)

    def bounce(self, p, direction):
        rel = (self.by + BALL / 2 - p.y) / PADDLE_H
        seg = max(0, min(7, int(rel * 8)))
        ang = math.radians(ANGLES[seg])
        self.speed = min(BALL_MAX, self.speed + BALL_ACCEL)
        self.vx = direction * self.speed * math.cos(ang)
        self.vy = self.speed * math.sin(ang)
        self.apu.play("paddle")

    def point(self, who):
        self.score[who] += 1
        self.apu.play("score")
        if self.score[who] >= WIN_SCORE:
            self.state = "over"
            self.winner = who
        else:
            self.serve(-1 if who == 1 else 1)  # serve toward the player who lost the point

    def run_cpu(self):
        p = self.right
        if self.vx > 0 and self.serve_timer == 0 and self.bx > VW * 0.4:
            target = self.by + BALL / 2 - PADDLE_H / 2 + self.cpu_err
        else:
            target = (VH - PADDLE_H) / 2
        d = target - p.y
        if abs(d) > 1.5:
            p.move(max(-CPU_SPEED, min(CPU_SPEED, d)))

    # ------------------------------------------------------------ render
    def draw_num(self, surf, n, x, y, align_right=False, block=4):
        s = str(n)
        width = len(s) * (3 * block + block) - block
        if align_right:
            x -= width
        for c in s:
            for row, bits in enumerate(DIGITS[c]):
                for col, b in enumerate(bits):
                    if b == "1":
                        surf.fill(WHITE, (x + col * block, y + row * block, block, block))
            x += 4 * block

    def text(self, surf, msg, y, font=None, color=WHITE):
        img = (font or self.font).render(msg, False, color)
        surf.blit(img, ((VW - img.get_width()) // 2, y))

    def draw(self, surf):
        surf.fill(BLACK)

        if self.state == "title":
            self.text(surf, "ULTRA!PONG", 44, self.big)
            self.text(surf, "1  -  1 PLAYER  (VS CPU)", 96)
            self.text(surf, "2  -  2 PLAYERS", 112)
            self.text(surf, "P1: W/S    P2: UP/DOWN", 140, color=GREY)
            if (self.frame // 32) % 2 == 0:
                self.text(surf, "PUSH 1 OR 2", 168)
            return

        # net
        for y in range(0, VH, 8):
            surf.fill(WHITE, (VW // 2 - 1, y, 2, 4))

        self.draw_num(surf, self.score[0], VW // 2 - 16, 8, align_right=True)
        self.draw_num(surf, self.score[1], VW // 2 + 16, 8)

        surf.fill(WHITE, self.left.rect())
        surf.fill(WHITE, self.right.rect())

        if self.state == "play" and self.serve_timer == 0:
            surf.fill(WHITE, (int(self.bx), int(self.by), BALL, BALL))

        if self.paused:
            self.text(surf, "PAUSE", VH // 2 - 6)
        if self.state == "over":
            name = "PLAYER 1" if self.winner == 0 else ("CPU" if self.cpu else "PLAYER 2")
            self.text(surf, f"{name} WINS", VH // 2 - 10, self.big)
            if (self.frame // 32) % 2 == 0:
                self.text(surf, "PUSH ENTER", VH // 2 + 16)


def main():
    pygame.mixer.pre_init(44100, -16, 1, 512)
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("ULTRA!PONG")
    virt = pygame.Surface((VW, VH))
    clock = pygame.time.Clock()
    game = Game(APU())

    while True:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if e.type == pygame.KEYDOWN:
                game.key(e.key)
        game.update(pygame.key.get_pressed())
        game.draw(virt)
        pygame.transform.scale(virt, (W, H), screen)
        pygame.display.flip()
        clock.tick(FPS)


if __name__ == "__main__":
    main()
