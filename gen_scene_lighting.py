#!/usr/bin/env python3
"""
gen_scene_lighting.py  –  Generates a per-photo scene-driven RGBA glass lighting overlay.

Analyzes a downsampled copy of the input image to determine the dominant light
direction, highlight tint, shadow tint, and rim reflection color, then renders a
subtle, realistic Soratama glass-sphere lighting pass as an RGBA PNG (composited
with ImageMagick `-compose Over -composite` before the circular alpha mask).

Coordinate convention:
  In Reality Marble, index.js pre-flips the marble image (-flip -flop), applies
  the lighting overlay, masks it, composites onto the blurred background, and then
  rotates the entire final image by 180° so the sphere subject reads upright.
  This script therefore places the highlight in the marble's pre-rotation space
  (i.e. negated relative to upright input coordinates) so that in the final
  output the specular highlight aligns with the bright side of the original photo.

Components (all soft and restrained so the subject stays crystal clear):
  1. Primary directional specular highlight (soft dome sheen + tighter glint)
  2. Faint secondary internal reflection opposite the key light
  3. Subtle directional shadow crescent strictly on the opposite/dark side
  4. Grazing-angle Fresnel rim reflection tinted from surrounding scene colors
     (never hard-darkening to black)

Usage:  python3 gen_scene_lighting.py <input_image> <output_overlay_png> [sphere_size]
"""

import sys
import numpy as np
from PIL import Image


ANALYSIS_SIZE = 64
FALLBACK_DIR = np.array([-0.40, -0.55, 0.73], dtype=np.float32)
FALLBACK_DIR /= np.linalg.norm(FALLBACK_DIR)


def _normalize(v):
    n = np.linalg.norm(v)
    if n < 1e-8:
        return FALLBACK_DIR.copy()
    return v / n


def analyze_lighting(rgb_arr):
    """
    Analyzes an upright RGB float array in [0, 1] (shape H×W×3) and returns:
      - direction: unit vector (lx, ly, lz) in upright image coords
                   (+x right, +y down, +z toward camera)
      - light_color: RGB float32 in [0, 1] for specular highlight tint
      - shadow_color: RGB float32 in [0, 1] for opposite shadow crescent
      - rim_color: RGB float32 in [0, 1] for grazing Fresnel rim reflection
      - is_fallback: bool (True if image lacked strong directional contrast)
    """
    h, w, _ = rgb_arr.shape
    lum = 0.2126 * rgb_arr[..., 0] + 0.7152 * rgb_arr[..., 1] + 0.0722 * rgb_arr[..., 2]

    lum_std = float(np.std(lum))
    lum_min = float(np.min(lum))
    lum_max = float(np.max(lum))
    mean_rgb = np.mean(rgb_arr, axis=(0, 1)).astype(np.float32)

    # Coordinate grid in [-1, 1]
    xs = (np.arange(w, dtype=np.float32) + 0.5) / w * 2.0 - 1.0
    ys = (np.arange(h, dtype=np.float32) + 0.5) / h * 2.0 - 1.0
    xg, yg = np.meshgrid(xs, ys)

    # Bright-region weighting: use min(p70, 65% of dynamic range) so bright uniform
    # skies or side-lit walls occupying >=30% of the frame still contribute cleanly.
    p70 = float(np.percentile(lum, 70))
    thresh = min(p70, lum_min + 0.65 * (lum_max - lum_min))
    weights = np.maximum(0.0, lum - thresh) ** 2
    w_sum = float(np.sum(weights))

    # Dark-region ambient color for subtle shadow crescent
    dark_thresh = float(np.percentile(lum, 25))
    dark_mask = lum <= dark_thresh
    if np.any(dark_mask):
        dark_rgb = np.mean(rgb_arr[dark_mask], axis=0).astype(np.float32)
    else:
        dark_rgb = mean_rgb * 0.35
    shadow_color = np.clip(dark_rgb * 0.45, 0.02, 0.28).astype(np.float32)

    # Surrounding rim reflection color: soft blend of mean scene + crisp glass white
    rim_color = np.clip(mean_rgb * 0.55 + np.array([0.45, 0.47, 0.50], dtype=np.float32), 0.55, 1.0).astype(np.float32)

    if lum_std < 0.04 or w_sum < 1e-6:
        return {
            'direction': FALLBACK_DIR.copy(),
            'light_color': np.array([0.96, 0.97, 1.0], dtype=np.float32),
            'shadow_color': shadow_color,
            'rim_color': rim_color,
            'is_fallback': True,
        }

    # Weighted centroid of bright regions in [-1, 1]
    cx = float(np.sum(xg * weights) / w_sum)
    cy = float(np.sum(yg * weights) / w_sum)

    # Blend slightly toward gentle key elevation; clamp xy magnitude so light isn't purely edge-on
    xy_mag = np.hypot(cx, cy)
    if xy_mag < 0.08:
        # Very symmetric brightness (e.g. centered sun/window): keep subtle upper key
        return {
            'direction': FALLBACK_DIR.copy(),
            'light_color': np.clip(mean_rgb * 0.35 + 0.65, 0.78, 1.0).astype(np.float32),
            'shadow_color': shadow_color,
            'rim_color': rim_color,
            'is_fallback': True,
        }

    # Scale xy to a pleasant 3D angle (~0.42 to 0.78)
    target_xy = float(np.clip(xy_mag * 1.15, 0.42, 0.78))
    lx = (cx / xy_mag) * target_xy
    ly = (cy / xy_mag) * target_xy
    lz = float(np.sqrt(max(0.16, 1.0 - lx * lx - ly * ly)))
    direction = _normalize(np.array([lx, ly, lz], dtype=np.float32))

    # Dominant bright-region color, gently lifted toward white for authentic glass reflection
    bright_rgb = np.sum(rgb_arr * weights[..., None], axis=(0, 1)) / w_sum
    light_color = np.clip(bright_rgb * 0.42 + 0.58, 0.75, 1.0).astype(np.float32)

    # Tint the rim reflection gently with the bright scene color so dark edges stay silvery/glassy
    rim_color = np.clip(mean_rgb * 0.35 + light_color * 0.45 + 0.20, 0.62, 1.0).astype(np.float32)

    return {
        'direction': direction,
        'light_color': light_color,
        'shadow_color': shadow_color,
        'rim_color': rim_color,
        'is_fallback': False,
    }


def render_lighting_overlay(lighting, sphere_size, pre_rotate_180=True):
    """
    Renders an RGBA uint8 lighting overlay array (shape S×S×4) for a glass sphere.

    When pre_rotate_180 is True (matching index.js's final `-rotate 180`), the
    key light direction is negated in (x, y) so the highlight appears on the
    correct side of the upright marble in the final output image.
    """
    S = int(sphere_size)
    lin = 2.0 * (np.arange(S, dtype=np.float32) + 0.5) / S - 1.0
    nx, ny = np.meshgrid(lin, lin)
    r2 = nx * nx + ny * ny
    r = np.sqrt(r2)
    r_clamped = np.clip(r, 0.0, 1.0)
    nz = np.sqrt(np.maximum(0.0, 1.0 - r_clamped * r_clamped))

    L = lighting['direction'].copy()
    if pre_rotate_180:
        L[0] = -L[0]
        L[1] = -L[1]
    L = _normalize(L)

    # View vector V = (0, 0, 1) -> Blinn-Phong half-vector H
    H = _normalize(L + np.array([0.0, 0.0, 1.0], dtype=np.float32))
    NdotH = np.maximum(0.0, nx * H[0] + ny * H[1] + nz * H[2])

    # 1. Primary key specular highlight (broad soft dome + tighter glassy glint)
    spec_soft = 0.16 * np.power(NdotH, 12.0)
    spec_glint = 0.28 * np.power(NdotH, 60.0)
    spec_alpha = np.clip(spec_soft + spec_glint, 0.0, 0.40)

    # 2. Faint secondary internal reflection opposite the key light
    L_back = _normalize(np.array([-L[0] * 0.72, -L[1] * 0.72, 0.80], dtype=np.float32))
    H_back = _normalize(L_back + np.array([0.0, 0.0, 1.0], dtype=np.float32))
    NdotH_back = np.maximum(0.0, nx * H_back[0] + ny * H_back[1] + nz * H_back[2])
    back_alpha = 0.09 * np.power(NdotH_back, 16.0)
    back_color = np.clip(lighting['rim_color'] * 0.9 + 0.1, 0.70, 1.0).astype(np.float32)

    # 3. Subtle directional shadow crescent ONLY on the opposite/dark side
    L_xy_norm = np.hypot(L[0], L[1])
    if L_xy_norm > 1e-6:
        lx_u, ly_u = L[0] / L_xy_norm, L[1] / L_xy_norm
    else:
        lx_u, ly_u = -0.58, -0.81
    r_safe = np.where(r_clamped > 1e-6, r_clamped, 1.0)
    align_dark = np.clip(-(nx * lx_u + ny * ly_u) / r_safe, 0.0, 1.0)
    align_lit = np.clip((nx * lx_u + ny * ly_u) / r_safe, 0.0, 1.0)
    shadow_alpha = 0.22 * np.power(align_dark, 1.5) * np.power(r_clamped, 2.6)

    # 4. Grazing-angle Fresnel rim reflection (Schlick, scene-tinted — never black!)
    fresnel = 0.04 + 0.96 * np.power(1.0 - nz, 3.6)
    rim_mod = 0.40 + 0.60 * align_lit
    rim_alpha = np.clip(0.24 * fresnel * rim_mod, 0.0, 0.26)

    # Composite layers in straight-alpha RGBA order: shadow -> rim -> internal refl -> specular
    def blend_layer(dst_rgb, dst_a, src_rgb, src_a):
        src_a3 = src_a[..., None]
        out_a = src_a + dst_a * (1.0 - src_a)
        safe_a = np.where(out_a > 1e-6, out_a, 1.0)[..., None]
        out_rgb = (src_rgb * src_a3 + dst_rgb * dst_a[..., None] * (1.0 - src_a3)) / safe_a
        return out_rgb, out_a

    rgb = np.zeros((S, S, 3), dtype=np.float32)
    alpha = np.zeros((S, S), dtype=np.float32)

    rgb, alpha = blend_layer(rgb, alpha, lighting['shadow_color'][None, None, :], shadow_alpha)
    rgb, alpha = blend_layer(rgb, alpha, lighting['rim_color'][None, None, :], rim_alpha)
    rgb, alpha = blend_layer(rgb, alpha, back_color[None, None, :], back_alpha)
    rgb, alpha = blend_layer(rgb, alpha, lighting['light_color'][None, None, :], spec_alpha)

    rgba = np.empty((S, S, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba[..., 3] = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return rgba


def main():
    if len(sys.argv) < 3:
        sys.stderr.write('Usage: python3 gen_scene_lighting.py <input_image> <output_overlay_png> [sphere_size]\n')
        sys.exit(2)

    input_path = sys.argv[1]
    output_path = sys.argv[2]
    sphere_size = int(sys.argv[3]) if len(sys.argv) > 3 else 600

    with Image.open(input_path) as img:
        small = img.convert('RGB').resize((ANALYSIS_SIZE, ANALYSIS_SIZE), Image.Resampling.BILINEAR)
        rgb_arr = np.asarray(small, dtype=np.float32) / 255.0

    lighting = analyze_lighting(rgb_arr)
    rgba = render_lighting_overlay(lighting, sphere_size, pre_rotate_180=True)
    Image.fromarray(rgba, mode='RGBA').save(output_path)


if __name__ == '__main__':
    main()
