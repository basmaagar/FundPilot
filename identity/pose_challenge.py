"""Pose challenge: ask for 2 random head poses and check them (anti-photo-replay step).

Usage:
    python -m identity.pose_challenge                     # live webcam, 2 random poses
    python -m identity.pose_challenge --poses left up     # fixed poses (webcam)
    python -m identity.pose_challenge --check left.jpg up.jpg --poses left up    # offline, on photos

The head pose is estimated from the 5 landmarks given by the YuNet face detector
(both eyes, nose tip, both mouth corners), so no extra library is needed:
  yaw   = where the nose sits between the two eyes   (turn left / right)
  pitch = where the nose sits between eyes and mouth (look up / down)
Poses: center, left, right, up, down. "left"/"right" are from the PERSON's point of view
when the image is shown un-mirrored (the webcam preview here is mirrored like a mirror).

This is a light liveness check: it stops a still photo, not a replayed video or a mask.
Say so in the report.
"""
import argparse
import random
import time

import cv2
import numpy as np

from identity.face_match import ensure_model

POSES = ["left", "right", "up", "down"]
YAW_T = 0.22        # |yaw|   above this = head turned
PITCH_UP = -0.12    # pitch below this = looking up   (ratios, see head_angles)
PITCH_DOWN = 0.12   # pitch above this = looking down
PITCH_NEUTRAL = 0.50  # nose is about halfway between eyes and mouth when facing the camera


class PoseDetector:
    def __init__(self):
        self.det = cv2.FaceDetectorYN.create(ensure_model("yunet"), "", (320, 320), 0.6, 0.3, 5000)

    def landmarks(self, img):
        """5x2 landmarks (re, le, nose, rm, lm in image order) of the biggest face, or None."""
        h, w = img.shape[:2]
        self.det.setInputSize((w, h))
        _, faces = self.det.detect(img)
        if faces is None or len(faces) == 0:
            return None
        f = max(faces, key=lambda f: f[2] * f[3])
        return f[4:14].reshape(5, 2)


def head_angles(lm):
    """(yaw, pitch) as dimensionless ratios. 0,0 = facing the camera.

    yaw   > 0 : the nose is to the image-right of the eye centre (person turns to image right)
    pitch > 0 : nose closer to the mouth than to the eyes (head down)"""
    re, le, nose, rm, lm_ = lm          # YuNet order: right eye, left eye (as seen in image: left, right)
    eyes = (re + le) / 2
    mouth = (rm + lm_) / 2
    eye_dist = np.linalg.norm(le - re) + 1e-6
    yaw = (nose[0] - eyes[0]) / eye_dist
    span = mouth[1] - eyes[1] + 1e-6
    pitch = (nose[1] - eyes[1]) / span - PITCH_NEUTRAL
    return float(yaw), float(pitch)


def pose_ok(pose, yaw, pitch, mirrored=False):
    """Is the measured (yaw, pitch) the requested pose? `mirrored` = image is a mirror view."""
    if mirrored:
        yaw = -yaw
    if pose == "center":
        return abs(yaw) < YAW_T / 2 and abs(pitch) < 0.08
    if pose == "left":      # person turns to THEIR left = nose moves to image-right of an un-mirrored photo
        return yaw > YAW_T and abs(pitch) < 0.25
    if pose == "right":
        return yaw < -YAW_T and abs(pitch) < 0.25
    if pose == "up":
        return pitch < PITCH_UP and abs(yaw) < 0.3
    if pose == "down":
        return pitch > PITCH_DOWN and abs(yaw) < 0.3
    raise ValueError(pose)


def random_poses(n=2, rng=random):
    """n different poses; never two opposite ones back to back is not required, only distinct."""
    return rng.sample(POSES, n)


def check_images(det, poses, paths, mirrored=False):
    """Offline check: one photo per requested pose. Returns list of (pose, ok, yaw, pitch)."""
    out = []
    for pose, p in zip(poses, paths):
        img = cv2.imread(str(p))
        lm = det.landmarks(img) if img is not None else None
        if lm is None:
            out.append((pose, False, None, None))
            continue
        yaw, pitch = head_angles(lm)
        out.append((pose, pose_ok(pose, yaw, pitch, mirrored), yaw, pitch))
    return out


def live(poses, timeout=12.0, hold=0.6):
    """Webcam loop: each pose must be held for `hold` seconds before `timeout` runs out."""
    det = PoseDetector()
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        raise SystemExit("No webcam found. Use --check with photos instead.")
    passed = []
    for pose in poses:
        t0, since = time.time(), None
        ok = False
        while time.time() - t0 < timeout:
            good, frame = cap.read()
            if not good:
                break
            frame = cv2.flip(frame, 1)                      # mirror view, natural for the user
            lm = det.landmarks(frame)
            state = "no face"
            if lm is not None:
                yaw, pitch = head_angles(lm)
                hit = pose_ok(pose, yaw, pitch, mirrored=True)
                state = f"yaw {yaw:+.2f} pitch {pitch:+.2f}"
                since = (since or time.time()) if hit else None
                if since and time.time() - since >= hold:
                    ok = True
                    break
            cv2.putText(frame, f"Turn: {pose.upper()}", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 255, 255), 3)
            cv2.putText(frame, state, (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.imshow("pose challenge", frame)
            if cv2.waitKey(1) & 0xFF == 27:
                break
        passed.append(ok)
        print(f"{pose:<6} {'PASS' if ok else 'FAIL'}")
    cap.release()
    cv2.destroyAllWindows()
    return all(passed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--poses", nargs="+", choices=POSES, help="fixed poses instead of random ones")
    ap.add_argument("--check", nargs="+", metavar="PHOTO", help="one photo per pose, offline")
    args = ap.parse_args()
    poses = args.poses or random_poses(2)
    if args.check:
        if len(args.check) != len(poses):
            raise SystemExit("Give as many photos as poses (--poses a b --check x.jpg y.jpg)")
        res = check_images(PoseDetector(), poses, args.check)
        for pose, ok, yaw, pitch in res:
            print(f"{pose:<6} {'PASS' if ok else 'FAIL'}" + ("" if yaw is None else f"  yaw {yaw:+.2f} pitch {pitch:+.2f}"))
        print("LIVENESS:", "PASS" if all(r[1] for r in res) else "FAIL")
    else:
        print("Poses requested:", ", ".join(poses))
        print("LIVENESS:", "PASS" if live(poses) else "FAIL")


if __name__ == "__main__":
    main()
