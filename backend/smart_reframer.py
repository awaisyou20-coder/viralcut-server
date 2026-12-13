"""Slim reframer: static centre crop (no OpenCV / face tracking).

Trade-off vs the original: wide two-shots crop between speakers instead of
following a face. This keeps RAM/CPU low enough for free-tier hosting.
"""
from pathlib import Path
from typing import Dict, Any


class SmartReframer:
    def calculate_crop_window(self, video_path: Path, start_time: float, end_time: float,
                              src_width: int, src_height: int,
                              aspect_ratio: str = "9:16", sample_fps: float = 0.5) -> Dict[str, Any]:
        if aspect_ratio == "16:9" or src_width <= 0 or src_height <= 0:
            return {"crop_filter": f"crop={src_width}:{src_height}:0:0",
                    "width": src_width, "height": src_height, "x": 0, "y": 0,
                    "aspect_ratio": "16:9"}
        if aspect_ratio == "9:16":
            target_h = src_height
            target_w = int(src_height * 9.0 / 16.0)
            # never crop wider than the source (already-vertical videos)
            if target_w > src_width:
                target_w = src_width
                target_h = int(src_width * 16.0 / 9.0)
                if target_h > src_height:
                    target_h = src_height
        elif aspect_ratio == "1:1":
            target_w = target_h = min(src_width, src_height)
        else:
            target_w, target_h = src_width, src_height
        target_w -= target_w % 2
        target_h -= target_h % 2
        crop_x = max(0, (src_width - target_w) // 2)
        crop_x -= crop_x % 2
        crop_y = max(0, (src_height - target_h) // 2)
        crop_y -= crop_y % 2
        return {"crop_filter": f"crop={target_w}:{target_h}:{crop_x}:{crop_y}",
                "width": target_w, "height": target_h, "x": crop_x, "y": crop_y,
                "aspect_ratio": aspect_ratio}
