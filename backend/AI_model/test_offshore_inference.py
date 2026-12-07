from pathlib import Path
import sys

import numpy as np
import rasterio
import torch
import torch.nn.functional as F
from PIL import Image

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from model import SmallUNet

INPUT = BASE / "data/sar_tiles/sentinel1_mumbai_offshore_vv.tif"
OUTPUT = BASE / "outputs/sentinel1_offshore_experiment"
OUTPUT.mkdir(parents=True, exist_ok=True)

CHECKPOINT = BASE / "outputs/marineguard_unet_v1.pt"

device = torch.device(
    "cuda" if torch.cuda.is_available() else "cpu"
)

checkpoint = torch.load(
    CHECKPOINT,
    map_location="cpu",
    weights_only=True
)

model = SmallUNet(
    in_channels=checkpoint["in_channels"]
)

model.load_state_dict(
    checkpoint["model_state_dict"],
    strict=True
)

model.to(device)
model.eval()

print("Device:", device)
print("Model input channels:", checkpoint["in_channels"])

with rasterio.open(INPUT) as src:
    vv = src.read(1).astype(np.float32)
    valid = src.read_masks(1) > 0

if not valid.any():
    raise RuntimeError("No valid radar pixels found.")

# Percentile normalization, matching the training approach.
low, high = np.percentile(vv[valid], [1, 99])

if high <= low:
    raise RuntimeError("Insufficient image contrast.")

normalized = np.clip(
    (vv - low) / (high - low),
    0,
    1
)

normalized[~valid] = 0

# Experimental adaptation:
# Repeat VV into the three channels expected by SmallUNet.
image = np.stack(
    [normalized, normalized, normalized],
    axis=0
)

tensor = torch.from_numpy(
    image.copy()
).float().unsqueeze(0)

tensor = F.interpolate(
    tensor,
    size=(checkpoint["patch"], checkpoint["patch"]),
    mode="bilinear",
    align_corners=False
).to(device)

print("Input tensor:", tuple(tensor.shape))

with torch.inference_mode():
    logits = model(tensor)
    probabilities = torch.sigmoid(logits)

    probabilities = F.interpolate(
        probabilities,
        size=vv.shape,
        mode="bilinear",
        align_corners=False
    )

probability = probabilities[0, 0].cpu().numpy()
probability[~valid] = 0

threshold = checkpoint.get("threshold", 0.5)

mask = (
    (probability >= threshold) & valid
).astype(np.uint8) * 255

preview = (normalized * 255).astype(np.uint8)

Image.fromarray(preview).save(
    OUTPUT / "sentinel1_vv_preview.png"
)

Image.fromarray(
    (probability * 255).astype(np.uint8)
).save(
    OUTPUT / "sentinel1_probability.png"
)

Image.fromarray(mask).save(
    OUTPUT / "sentinel1_candidate_mask.png"
)

print("\n=== INFERENCE RESULTS ===")
print("Valid pixels:", int(valid.sum()))
print("Candidate pixels:", int((mask > 0).sum()))
print(
    "Candidate percentage:",
    round(100 * (mask > 0).sum() / valid.sum(), 2),
    "%"
)
print(
    "Maximum model score:",
    round(float(probability[valid].max()), 4)
)
print("Results saved:", OUTPUT)
print("Experimental inference completed.")

