"""Speaker-focus reframer.

Samples frames across the clip, detects faces (OpenCV Haar), scores each
face position by mouth-area motion (the talking person's mouth moves most),
and centres the 9:16 / 1:1 crop on the active speaker only, so other people
in a two-shot are cropped out. Falls back to a centre crop when OpenCV is
missing or no face is found.
"""
from pathlib import Path
from typing import Dict, Any, Optional


def _speaker_face_center_x(video_path: Path, start_time: float, end_time: float,
                           src_width: int) -> Optional[float]:
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    try:
        import os, urllib.request
        model_path = "/tmp/face_detection_yunet.onnx"
        if not os.path.exists(model_path):
            urllib.request.urlretrieve(
                "https://github.com/opencv/opencv_zoo/raw/main/models/"
                "face_detection_yunet/face_detection_yunet_2023mar.onnx",
                model_path)
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return None
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 480
        detector = cv2.FaceDetectorYN.create(
            model_path, "", (src_width, src_h), 0.6, 0.3, 5000)
        duration = max(1.0, end_time - start_time)
        samples = min(16, max(6, int(duration * 1.5)))
        clusters = []
        for i in range(samples):
            t = start_time + duration * (i + 0.5) / samples
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            _, faces = detector.detect(frame)
            if faces is None:
                continue
            for face in faces:
                x, y, w, h = [float(v) for v in face[:4]]
                cx = x + w / 2.0
                my0, my1 = int(y + h * 0.62), int(y + h * 0.95)
                mx0, mx1 = int(x + w * 0.25), int(x + w * 0.75)
                mouth = gray[max(0, my0):my1, max(0, mx0):mx1]
                if mouth.size == 0:
                    continue
                mouth = cv2.resize(mouth, (32, 16)).astype(np.float32)
                best = None
                for c in clusters:
                    if abs(c["cx"] - cx) < src_width * 0.18:
                        best = c
                        break
                if best is None:
                    best = {"cx": cx, "count": 0, "motion": 0.0, "last": None, "area": 0.0}
                    clusters.append(best)
                best["cx"] = (best["cx"] * best["count"] + cx) / (best["count"] + 1)
                best["count"] += 1
                best["area"] = max(best["area"], w * h)
                if best["last"] is not None:
                    best["motion"] += float(np.mean(np.abs(mouth - best["last"])))
                best["last"] = mouth
        cap.release()
        clusters = [c for c in clusters if c["count"] >= 2]
        if not clusters:
            return None
        # Active speaker = most mouth motion; tie-break by how often seen.
        speaker = max(clusters, key=lambda c: c["motion"] * (c["area"] ** 0.5) / 50.0 + c["count"] * 2.0 + (c["area"] ** 0.5) / 10.0)
        return float(speaker["cx"])
    except Exception:
        return None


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
        # Centre on the talking person only, if we can find them.
        face_cx = _speaker_face_center_x(video_path, start_time, end_time, src_width)
        if face_cx is not None and target_w < src_width:
            crop_x = int(face_cx - target_w / 2)
        else:
            crop_x = (src_width - target_w) // 2
        crop_x = max(0, min(src_width - target_w, crop_x))
        crop_x -= crop_x % 2
        crop_y = max(0, (src_height - target_h) // 2)
        crop_y -= crop_y % 2
        return {"crop_filter": f"crop={target_w}:{target_h}:{crop_x}:{crop_y}",
                "width": target_w, "height": target_h, "x": crop_x, "y": crop_y,
                "aspect_ratio": aspect_ratio}
