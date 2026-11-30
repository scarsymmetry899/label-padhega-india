"""Deterministic image perturbations and exact bounding-box geometry transforms."""

from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from lpi.schemas.common import BBox

PERTURBATION_NAMES = (
    "rotation",
    "perspective",
    "blur",
    "glare",
    "crumple",
    "low_res",
    "jpeg",
    "occlusion",
    "shadow",
    "colour_cast",
)


@dataclass
class PerturbStepOutput:
    """Intermediate state passed through a perturbation pipeline."""

    image: np.ndarray  # BGR uint8 HxWx3
    bboxes: list[BBox]
    occluded_mask: np.ndarray  # bool HxW where True = obscured by sticker/thumb/tear
    params: dict[str, float | int | str | bool]


def _bbox_corners(box: BBox) -> np.ndarray:
    return np.array(
        [
            [box.x, box.y],
            [box.x + box.w, box.y],
            [box.x + box.w, box.y + box.h],
            [box.x, box.y + box.h],
        ],
        dtype=np.float32,
    )


def _transform_bboxes_homography(
    bboxes: list[BBox],
    matrix: np.ndarray,
    width: int,
    height: int,
) -> list[BBox]:
    out: list[BBox] = []
    for box in bboxes:
        pts = _bbox_corners(box).reshape(-1, 1, 2)
        warped = cv2.perspectiveTransform(pts, matrix).reshape(-1, 2)
        xs = np.clip(warped[:, 0], 0.0, float(width - 1))
        ys = np.clip(warped[:, 1], 0.0, float(height - 1))
        x0, y0 = float(xs.min()), float(ys.min())
        x1, y1 = float(xs.max()), float(ys.max())
        out.append(
            BBox(
                field=box.field,
                x=round(x0, 2),
                y=round(y0, 2),
                w=round(max(1.0, x1 - x0), 2),
                h=round(max(1.0, y1 - y0), 2),
                visible=box.visible,
            )
        )
    return out


def _warp_mask(mask: np.ndarray, matrix: np.ndarray, width: int, height: int) -> np.ndarray:
    warped = cv2.warpPerspective(
        mask.astype(np.uint8),
        matrix,
        (width, height),
        flags=cv2.INTER_NEAREST,
        borderValue=(0,),
    )
    return warped > 0


def apply_rotation(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Rotate image and bboxes by ±3°..±25° depending on severity."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"angle_deg": 0.0}
        )
    max_deg = {1: 6.0, 2: 14.0, 3: 24.0}[min(3, severity)]
    min_deg = {1: 2.5, 2: 7.0, 3: 15.0}[min(3, severity)]
    sign = -1.0 if int(rng.integers(0, 2)) == 0 else 1.0
    angle = round(sign * float(rng.uniform(min_deg, max_deg)), 2)

    h, w = state.image.shape[:2]
    cx, cy = w / 2.0, h / 2.0
    rot_2x3 = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    cos_a = abs(rot_2x3[0, 0])
    sin_a = abs(rot_2x3[0, 1])
    new_w = int(np.ceil(h * sin_a + w * cos_a))
    new_h = int(np.ceil(h * cos_a + w * sin_a))
    rot_2x3[0, 2] += (new_w / 2.0) - cx
    rot_2x3[1, 2] += (new_h / 2.0) - cy

    mat_3x3 = np.vstack([rot_2x3, [0.0, 0.0, 1.0]])
    warped_img = cv2.warpAffine(
        state.image,
        rot_2x3,
        (new_w, new_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(245, 245, 243),
    )
    warped_mask = _warp_mask(state.occluded_mask, mat_3x3, new_w, new_h)
    warped_boxes = _transform_bboxes_homography(state.bboxes, mat_3x3, new_w, new_h)
    return PerturbStepOutput(warped_img, warped_boxes, warped_mask, {"angle_deg": angle})


def apply_perspective(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Apply a projective perspective tilt with matching homography bbox transform."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"strength": 0.0}
        )
    h, w = state.image.shape[:2]
    strength = {1: 0.04, 2: 0.08, 3: 0.13}[min(3, severity)]
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    dx = rng.uniform(-strength * w, strength * w, size=4).astype(np.float32)
    dy = rng.uniform(-strength * h, strength * h, size=4).astype(np.float32)
    dst = src + np.column_stack([dx, dy])
    # Shift destination so all corners remain >= 0 inside canvas
    min_x, min_y = float(dst[:, 0].min()), float(dst[:, 1].min())
    dst[:, 0] -= min_x
    dst[:, 1] -= min_y
    new_w = int(np.ceil(float(dst[:, 0].max()) + 1.0))
    new_h = int(np.ceil(float(dst[:, 1].max()) + 1.0))

    mat = cv2.getPerspectiveTransform(src, dst)
    warped_img = cv2.warpPerspective(
        state.image,
        mat,
        (new_w, new_h),
        flags=cv2.INTER_LINEAR,
        borderValue=(240, 240, 238),
    )
    warped_mask = _warp_mask(state.occluded_mask, mat, new_w, new_h)
    warped_boxes = _transform_bboxes_homography(state.bboxes, mat, new_w, new_h)
    return PerturbStepOutput(warped_img, warped_boxes, warped_mask, {"strength": strength})


def apply_blur(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Apply Gaussian or directional motion blur."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"kind": "none"}
        )
    mode = "motion" if int(rng.integers(0, 2)) == 0 else "gaussian"
    ksize = {1: 3, 2: 5, 3: 9}[min(3, severity)]
    if mode == "gaussian":
        out = cv2.GaussianBlur(state.image, (ksize, ksize), sigmaX=0.6 * severity)
    else:
        kernel = np.zeros((ksize, ksize), dtype=np.float32)
        if int(rng.integers(0, 2)) == 0:
            kernel[ksize // 2, :] = 1.0 / ksize
        else:
            np.fill_diagonal(kernel, 1.0 / ksize)
        out = cv2.filter2D(state.image, -1, kernel)
    return PerturbStepOutput(
        out, list(state.bboxes), state.occluded_mask.copy(), {"kind": mode, "ksize": ksize}
    )


def apply_glare(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Overlay a glossy pack specular glare blob and radial bloom."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"alpha": 0.0}
        )
    h, w = state.image.shape[:2]
    cx = float(rng.uniform(0.2 * w, 0.8 * w))
    cy = float(rng.uniform(0.2 * h, 0.8 * h))
    rx = float(rng.uniform(0.16 * w, 0.34 * w))
    ry = float(rng.uniform(0.10 * h, 0.24 * h))
    angle = float(rng.uniform(-45.0, 45.0))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rad = np.deg2rad(angle)
    dx = xx - cx
    dy = yy - cy
    xr = dx * np.cos(rad) + dy * np.sin(rad)
    yr = -dx * np.sin(rad) + dy * np.cos(rad)
    dist2 = (xr / max(rx, 1.0)) ** 2 + (yr / max(ry, 1.0)) ** 2

    peak = {1: 0.45, 2: 0.72, 3: 0.90}[min(3, severity)]
    bloom = np.clip(np.exp(-1.8 * dist2) * peak, 0.0, 1.0)[:, :, None]
    out = np.clip(state.image.astype(np.float32) * (1.0 - bloom) + 255.0 * bloom, 0, 255).astype(
        np.uint8
    )
    return PerturbStepOutput(
        out,
        list(state.bboxes),
        state.occluded_mask.copy(),
        {"cx": round(cx, 1), "cy": round(cy, 1), "alpha": peak},
    )


def apply_crumple(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Apply smooth sinusoidal mesh crumple warp + crease shading."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"amp": 0.0}
        )
    h, w = state.image.shape[:2]
    amp = {1: 2.0, 2: 4.5, 3: 7.5}[min(3, severity)]
    freq_x = float(rng.uniform(2.0, 4.0)) * np.pi / max(w, 1)
    freq_y = float(rng.uniform(2.0, 4.0)) * np.pi / max(h, 1)
    phase_x = float(rng.uniform(0.0, 2 * np.pi))
    phase_y = float(rng.uniform(0.0, 2 * np.pi))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    disp_x = amp * np.sin(xx * freq_x + phase_x) * np.cos(yy * freq_y + phase_y)
    disp_y = amp * np.cos(xx * freq_x + phase_y) * np.sin(yy * freq_y + phase_x)

    map_x = np.clip(xx - disp_x, 0, w - 1).astype(np.float32)
    map_y = np.clip(yy - disp_y, 0, h - 1).astype(np.float32)
    warped = cv2.remap(state.image, map_x, map_y, interpolation=cv2.INTER_LINEAR)

    # Subtle crease shading from wave slope
    shade = 1.0 - 0.08 * severity * np.sin(xx * freq_x + yy * freq_y + phase_x)
    shaded = np.clip(warped.astype(np.float32) * shade[:, :, None], 0, 255).astype(np.uint8)
    warped_mask = (
        cv2.remap(
            state.occluded_mask.astype(np.uint8), map_x, map_y, interpolation=cv2.INTER_NEAREST
        )
        > 0
    )

    new_boxes: list[BBox] = []
    for box in state.bboxes:
        corners = _bbox_corners(box)
        cx_pts = corners[:, 0]
        cy_pts = corners[:, 1]
        nx = np.clip(
            cx_pts + amp * np.sin(cx_pts * freq_x + phase_x) * np.cos(cy_pts * freq_y + phase_y),
            0.0,
            float(w - 1),
        )
        ny = np.clip(
            cy_pts + amp * np.cos(cx_pts * freq_x + phase_y) * np.sin(cy_pts * freq_y + phase_x),
            0.0,
            float(h - 1),
        )
        x0, y0 = float(nx.min()), float(ny.min())
        x1, y1 = float(nx.max()), float(ny.max())
        new_boxes.append(
            BBox(
                field=box.field,
                x=round(x0, 2),
                y=round(y0, 2),
                w=round(max(1.0, x1 - x0), 2),
                h=round(max(1.0, y1 - y0), 2),
                visible=box.visible,
            )
        )
    return PerturbStepOutput(shaded, new_boxes, warped_mask, {"amp": amp})


def apply_low_res(
    state: PerturbStepOutput,
    severity: int,
    _rng: np.random.Generator,
) -> PerturbStepOutput:
    """Downscale and upscale back to simulate low-resolution camera captures."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"scale": 1.0}
        )
    scale = {1: 0.70, 2: 0.50, 3: 0.35}[min(3, severity)]
    h, w = state.image.shape[:2]
    small = cv2.resize(
        state.image,
        (max(16, int(w * scale)), max(16, int(h * scale))),
        interpolation=cv2.INTER_AREA,
    )
    up = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return PerturbStepOutput(up, list(state.bboxes), state.occluded_mask.copy(), {"scale": scale})


def apply_jpeg(
    state: PerturbStepOutput,
    severity: int,
    _rng: np.random.Generator,
) -> PerturbStepOutput:
    """Apply lossy JPEG compression artifacts (q=60 down to q=15)."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"quality": 100}
        )
    quality = {1: 60, 2: 35, 3: 15}[min(3, severity)]
    rgb = cv2.cvtColor(state.image, cv2.COLOR_BGR2RGB)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    decoded = np.array(Image.open(buf).convert("RGB"))
    bgr = cv2.cvtColor(decoded, cv2.COLOR_RGB2BGR)
    return PerturbStepOutput(
        bgr, list(state.bboxes), state.occluded_mask.copy(), {"quality": quality}
    )


def apply_occlusion(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
    target_field: str | None = None,
) -> PerturbStepOutput:
    """Place a price sticker or thumb/tear occlusion over a region or specific target field."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"kind": "none"}
        )
    h, w = state.image.shape[:2]
    out = state.image.copy()
    mask = state.occluded_mask.copy()

    kind = str(rng.choice(("price_sticker", "thumb", "torn_corner")))
    if target_field is not None:
        matches = [b for b in state.bboxes if b.field == target_field]
    else:
        matches = []

    if matches:
        tb = matches[0]
        x0 = max(0, int(tb.x - 6))
        y0 = max(0, int(tb.y - 4))
        x1 = min(w, int(tb.x + tb.w + 6))
        y1 = min(h, int(tb.y + tb.h + 4))
        kind = "price_sticker"
    else:
        frac = {1: 0.14, 2: 0.22, 3: 0.30}[min(3, severity)]
        ow = max(40, int(w * frac))
        oh = max(30, int(h * frac))
        x0 = int(rng.integers(0, max(1, w - ow)))
        y0 = int(rng.integers(0, max(1, h - oh)))
        x1 = min(w, x0 + ow)
        y1 = min(h, y0 + oh)

    if kind == "price_sticker":
        cv2.rectangle(out, (x0, y0), (x1, y1), (0, 183, 242), thickness=-1)
        cv2.rectangle(out, (x0, y0), (x1, y1), (20, 33, 61), thickness=2)
        cv2.putText(
            out,
            "RS 20",
            (x0 + 6, min(h - 4, y0 + max(16, (y1 - y0) // 2 + 4))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (20, 33, 61),
            1,
            cv2.LINE_AA,
        )
        mask[y0:y1, x0:x1] = True
    elif kind == "thumb":
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        axes = (max(12, (x1 - x0) // 2), max(12, (y1 - y0) // 2))
        cv2.ellipse(out, (cx, cy), axes, 18, 0, 360, (140, 175, 210), -1)
        cv2.ellipse(mask_u8 := mask.astype(np.uint8), (cx, cy), axes, 18, 0, 360, 1, -1)
        mask = mask_u8 > 0
    else:
        pts = np.array(
            [[w - 1, 0], [w - max(45, (x1 - x0)), 0], [w - 1, max(45, (y1 - y0))]], np.int32
        )
        cv2.fillPoly(out, [pts], (245, 245, 243))
        cv2.fillPoly(mask_u8 := mask.astype(np.uint8), [pts], 1)
        mask = mask_u8 > 0

    return PerturbStepOutput(
        out,
        list(state.bboxes),
        mask,
        {"kind": kind, "x0": x0, "y0": y0, "x1": x1, "y1": y1},
    )


def apply_shadow(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Apply a soft directional shadow gradient across the pack."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"drop": 0.0}
        )
    h, w = state.image.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    theta = float(rng.uniform(0.0, 2.0 * np.pi))
    proj = (xx / max(w, 1)) * np.cos(theta) + (yy / max(h, 1)) * np.sin(theta)
    proj = (proj - proj.min()) / max(float(proj.max() - proj.min()), 1e-6)
    drop = {1: 0.25, 2: 0.45, 3: 0.62}[min(3, severity)]
    gain = (1.0 - drop * np.clip((proj - 0.25) / 0.75, 0.0, 1.0))[:, :, None]
    out = np.clip(state.image.astype(np.float32) * gain, 0, 255).astype(np.uint8)
    return PerturbStepOutput(out, list(state.bboxes), state.occluded_mask.copy(), {"drop": drop})


def apply_colour_cast(
    state: PerturbStepOutput,
    severity: int,
    rng: np.random.Generator,
) -> PerturbStepOutput:
    """Shift colour balance toward fluorescent tube-light green or warm tungsten bulb."""
    if severity <= 0:
        return PerturbStepOutput(
            state.image.copy(), list(state.bboxes), state.occluded_mask.copy(), {"tone": "none"}
        )
    tone = "tubelight" if int(rng.integers(0, 2)) == 0 else "warm_bulb"
    amt = 0.08 * severity
    if tone == "tubelight":
        scales = np.array([1.0 - amt * 0.4, 1.0 + amt, 1.0 - amt * 0.6], dtype=np.float32)  # BGR
    else:
        scales = np.array([1.0 - amt * 0.8, 1.0 + amt * 0.3, 1.0 + amt], dtype=np.float32)  # BGR
    out = np.clip(state.image.astype(np.float32) * scales[None, None, :], 0, 255).astype(np.uint8)
    return PerturbStepOutput(out, list(state.bboxes), state.occluded_mask.copy(), {"tone": tone})
