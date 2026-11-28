"""Occupancy grid and A* on the site's footprints. For the simulated tour only.

The real robot's map comes from LiDAR odometry on a teleoperated tour; this module knows the
layout and therefore must never be used as a mapping or localisation substitute.
"""
from __future__ import annotations

import heapq
import math

import numpy as np

from . import layout as L

CELL = 0.1   # m


class Grid:
    def __init__(self, site: L.Site, inflate_m: float):
        x0, y0, x1, y1 = site.bounds
        self.origin = (x0, y0)
        self.shape = (int(math.ceil((x1 - x0) / CELL)), int(math.ceil((y1 - y0) / CELL)))   # (nx, ny)
        xs = x0 + (np.arange(self.shape[0]) + 0.5) * CELL
        ys = y0 + (np.arange(self.shape[1]) + 0.5) * CELL
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        blocked = np.zeros(self.shape, bool)
        for (cx, cy), (sx, sy), yaw in site.footprints():
            c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
            lx, ly = c * (X - cx) + s * (Y - cy), -s * (X - cx) + c * (Y - cy)
            ex, ey = np.maximum(np.abs(lx) - sx / 2, 0), np.maximum(np.abs(ly) - sy / 2, 0)
            blocked |= ex ** 2 + ey ** 2 < inflate_m ** 2
        blocked[X < x0 + inflate_m] = blocked[X > x1 - inflate_m] = True
        blocked[Y < y0 + inflate_m] = blocked[Y > y1 - inflate_m] = True
        self.blocked = blocked

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int((x - self.origin[0]) / CELL), int((y - self.origin[1]) / CELL)

    def xy(self, i: int, j: int) -> tuple[float, float]:
        return self.origin[0] + (i + 0.5) * CELL, self.origin[1] + (j + 0.5) * CELL

    def plan(self, start: tuple[float, float], goal: tuple[float, float]) -> list[tuple[float, float]] | None:
        """8-connected A*. Returns waypoints from start to goal, or None if the goal cannot be reached."""
        s, g = self.cell(*start), self.cell(*goal)
        nx, ny = self.shape
        if not (0 <= g[0] < nx and 0 <= g[1] < ny) or self.blocked[g]:
            return None
        h = lambda c: math.hypot(c[0] - g[0], c[1] - g[1])
        best = {s: 0.0}
        parent: dict = {}
        heap = [(h(s), s)]
        while heap:
            _, cur = heapq.heappop(heap)
            if cur == g:
                path = [cur]
                while path[-1] in parent:
                    path.append(parent[path[-1]])
                return self._smooth([self.xy(*c) for c in reversed(path)])
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if not (di or dj):
                        continue
                    n = (cur[0] + di, cur[1] + dj)
                    if not (0 <= n[0] < nx and 0 <= n[1] < ny) or (self.blocked[n] and n != s):
                        continue
                    cost = best[cur] + math.hypot(di, dj)
                    if cost < best.get(n, 1e18):
                        best[n], parent[n] = cost, cur
                        heapq.heappush(heap, (cost + h(n), n))
        return None

    def line_free(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (CELL / 2)))
        for k in range(n + 1):
            i, j = self.cell(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
            if self.blocked[i, j]:
                return False
        return True

    def _smooth(self, path: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """Drop waypoints that a straight free line can skip."""
        out, i = [path[0]], 0
        while i < len(path) - 1:
            j = len(path) - 1
            while j > i + 1 and not self.line_free(path[i], path[j]):
                j -= 1
            out.append(path[j])
            i = j
        return out
