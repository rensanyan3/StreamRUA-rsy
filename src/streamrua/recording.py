"""Side-by-side LIBERO video at simulation speed, with no extra renders."""
from pathlib import Path
import subprocess
import numpy as np

class EpisodeVideo:
    def __init__(self, path: Path, size: int):
        from imageio_ffmpeg import get_ffmpeg_exe
        self.path = path
        self.tmp = path.with_suffix(".partial.mp4")
        self.frames = 0
        self.proc = subprocess.Popen([
            get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{2*size}x{size}",
            "-r", "20", "-i", "pipe:0", "-an", "-c:v", "libx264",
            "-threads", "2", "-preset", "veryfast", "-crf", "19",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(self.tmp)
        ], stdin=subprocess.PIPE)

    def write(self, obs):
        frame = np.concatenate((obs["agentview_image"][::-1],
                                obs["robot0_eye_in_hand_image"][::-1]), axis=1)
        self.proc.stdin.write(frame.tobytes())
        self.frames += 1

    def close(self):
        try:
            self.proc.stdin.close()
        finally:
            code = self.proc.wait()
        if code or not self.frames:
            raise RuntimeError(f"FFmpeg failed: code={code}, frames={self.frames}")
        self.tmp.replace(self.path)
        print(f"Video: {self.path} ({self.frames} frames, 20 fps)")
