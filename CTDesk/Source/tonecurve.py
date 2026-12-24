"""Monotone cubic tone curve shared by the editor and the renderer."""

from __future__ import annotations

import numpy as np

DEFAULT_POINTS = ((0.0, 0.0), (1.0, 1.0))


def normalize_points(points):
    cleaned = []
    for x, y in points:
        cleaned.append((float(min(1.0, max(0.0, x))), float(min(1.0, max(0.0, y)))))
    cleaned.sort(key=lambda item: item[0])
    if len(cleaned) < 2:
        return list(DEFAULT_POINTS)
    return cleaned


def is_identity(points) -> bool:
    if points is None:
        return True
    pts = normalize_points(points)
    return len(pts) == 2 and pts[0][1] == 0.0 and pts[1][1] == 1.0


def evaluate(points, xs):
    pts = normalize_points(points)
    x = np.array([p[0] for p in pts], dtype=float)
    y = np.array([p[1] for p in pts], dtype=float)
    xs = np.asarray(xs, dtype=float)
    if len(pts) == 2:
        return np.interp(xs, x, y)
    h = np.diff(x)
    delta = np.diff(y) / h
    m = np.zeros_like(x)
    m[0], m[-1] = delta[0], delta[-1]
    for i in range(1, len(x) - 1):
        if delta[i - 1] * delta[i] <= 0:
            m[i] = 0.0
        else:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])

    def edge(slope, d):
        if slope * d <= 0:
            return 0.0
        return max(-3 * abs(d), min(3 * abs(d), slope))

    m[0], m[-1] = edge(m[0], delta[0]), edge(m[-1], delta[-1])
    idx = np.clip(np.searchsorted(x, xs) - 1, 0, len(x) - 2)
    x0, x1, y0, y1 = x[idx], x[idx + 1], y[idx], y[idx + 1]
    m0, m1 = m[idx], m[idx + 1]
    t = (xs - x0) / (x1 - x0)
    h00 = 2 * t**3 - 3 * t**2 + 1
    h10 = t**3 - 2 * t**2 + t
    h01 = -2 * t**3 + 3 * t**2
    h11 = t**3 - t**2
    return np.clip(h00 * y0 + h10 * (x1 - x0) * m0 + h01 * y1 + h11 * (x1 - x0) * m1,
                   0.0, 1.0)


def build_lut(points):
    if is_identity(points):
        return None
    xs = np.arange(256, dtype=float) / 255.0
    ys = evaluate(points, xs)
    return np.rint(ys * 255.0).astype(np.uint8)
