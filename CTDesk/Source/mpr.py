"""Orthogonal MPR in patient LPS space, restricted to regular axis-aligned grids."""

from dataclasses import dataclass

import numpy as np


class ReconstructionError(ValueError):
    pass


PLANES = ("轴位", "冠状位", "矢状位")
NORMALS = (2, 1, 0)


@dataclass(frozen=True)
class Volume:
    xyz: np.ndarray
    spacing: tuple[float, float, float]
    slice_axis: int
    reverse: bool
    inverse: bool

    def source_index(self, point):
        index = point[self.slice_axis]
        return self.xyz.shape[self.slice_axis] - 1 - index if self.reverse else index

    def initial_point(self, index):
        point = [n // 2 for n in self.xyz.shape]
        point[self.slice_axis] = self.xyz.shape[self.slice_axis] - 1 - index if self.reverse else index
        return tuple(point)

    def section(self, plane, point):
        """Return rows x columns, (row, column) spacing and crosshair (u,v)."""
        x, y, z = point
        sx, sy, sz = self.spacing
        top = self.xyz.shape[2] - 1 - z
        if plane == 0:
            return self.xyz[:, :, z].T, (sy, sx), (x, y)
        if plane == 1:
            return self.xyz[:, y, :].T[::-1], (sz, sx), (x, top)
        return self.xyz[x, :, :].T[::-1], (sz, sy), (y, top)

    def locate(self, plane, point, u, v):
        x, y, z = point
        height = self.xyz.shape[2]
        new = ((u, v, z), (u, y, height-1-v), (x, u, height-1-v))[plane]
        return tuple(max(0, min(n-1, round(coord))) for coord, n in zip(new, self.xyz.shape))


def reconstruct(stack, decoder, *, complete=True, cancelled=lambda: False, max_bytes=512 * 1024**2):
    refs = stack.frames
    if not complete:
        raise ReconstructionError("检查未完整导入，无法确认层间连续性")
    if len(refs) < 3:
        raise ReconstructionError("至少需要三个不同位置的切片")
    first = refs[0]
    if not first.frame_of_reference_uid or not first.image_orientation or not first.pixel_spacing:
        raise ReconstructionError("缺少空间参考 UID、方向或像素间距")
    if not first.rows or not first.columns or any(f.image_position is None for f in refs):
        raise ReconstructionError("缺少图像尺寸或切片位置")
    if len(refs) * first.rows * first.columns * 4 > max_bytes:
        raise ReconstructionError("体数据超过重建内存上限")
    col, row = np.reshape(first.image_orientation, (2, 3))
    normal = np.cross(col, row)
    basis = np.stack((normal, row, col))
    axes = np.abs(basis).argmax(axis=1)
    signs = np.sign(basis[np.arange(3), axes])
    ideal = np.eye(3)[axes] * signs[:, None]
    if len(set(axes)) != 3 or not np.allclose(basis, ideal, atol=1e-5, rtol=0):
        raise ReconstructionError("当前仅支持与患者坐标轴对齐的正交序列")
    for f in refs:
        if (f.frame_of_reference_uid != first.frame_of_reference_uid or not f.image_orientation
                or not np.allclose(f.image_orientation, first.image_orientation, atol=1e-5, rtol=0)
                or not f.pixel_spacing or min(f.pixel_spacing) <= 0
                or not np.allclose(f.pixel_spacing, first.pixel_spacing, rtol=1e-4)
                or (f.rows, f.columns) != (first.rows, first.columns)):
            raise ReconstructionError("序列的坐标系、方向、间距或尺寸不一致")
    positions = np.array([f.image_position for f in refs])
    steps = np.diff(positions, axis=0) @ normal
    gap = float(np.median(steps))
    if gap <= 0 or np.any(steps <= 0) or not np.allclose(steps, gap, rtol=0.001, atol=0.001):
        raise ReconstructionError("存在重复、缺失或不等距的切片")
    if not np.allclose(positions - positions[0], np.arange(len(refs))[:, None] * gap * normal,
                       rtol=0, atol=0.01):
        raise ReconstructionError("切片存在偏移或倾斜，无法直接重建")
    source = np.empty((len(refs), first.rows, first.columns), dtype=np.float32)
    inverse = None
    for i, ref in enumerate(refs):
        if cancelled():
            raise ReconstructionError("已取消重建")
        frame = decoder.read(ref)
        if not frame.hu or not frame.spacing or not np.allclose(frame.spacing, first.pixel_spacing):
            raise ReconstructionError("当前序列缺少一致的 HU 单位或可靠间距")
        if inverse is not None and inverse != frame.inverse:
            raise ReconstructionError("灰度解释不一致")
        inverse = frame.inverse
        source[i] = frame.values
    source.flags.writeable = False
    order = np.argsort(axes)
    xyz = source[tuple(slice(None, None, int(sign)) for sign in signs)].transpose(order)
    spacing = np.array((gap, *first.pixel_spacing))[order]
    return Volume(xyz, tuple(map(float, spacing)), int(axes[0]), bool(signs[0] < 0), inverse)
