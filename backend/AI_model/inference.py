from io import BytesIO
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from model import SmallUNet

BASE_DIR = Path(__file__).resolve().parent
CHECKPOINT_PATH = BASE_DIR / "outputs" / "marineguard_unet_v1.pt"

DEVICE = torch.device(
    "cuda" if torch.cuda.is_available() else "cpu"
)


class MarineGuardPredictor:
    def __init__(self):
        if not CHECKPOINT_PATH.exists():
            raise FileNotFoundError(
                f"Checkpoint not found: {CHECKPOINT_PATH}"
            )

        checkpoint = torch.load(
            CHECKPOINT_PATH,
            map_location="cpu",
            weights_only=True
        )

        self.patch_size = int(checkpoint["patch"])
        self.in_channels = int(checkpoint["in_channels"])
        self.threshold = float(checkpoint.get("threshold", 0.5))

        self.model = SmallUNet(
            in_channels=self.in_channels
        )

        self.model.load_state_dict(
            checkpoint["model_state_dict"],
            strict=True
        )

        self.model.to(DEVICE)
        self.model.eval()

        print("MarineGuard checkpoint loaded successfully")
        print("Device:", DEVICE)
        print("Best epoch:", checkpoint.get("epoch"))

    def preprocess(self, image_bytes):
        with Image.open(BytesIO(image_bytes)) as img:
            image = np.asarray(img).copy()

        if image.ndim == 2:
            image = image[None, :, :]

        elif image.ndim == 3:
            if image.shape[-1] in (1, 2, 3, 4):
                image = np.moveaxis(image, -1, 0)
            elif image.shape[0] not in (1, 2, 3, 4):
                raise ValueError(
                    f"Unsupported image shape: {image.shape}"
                )
        else:
            raise ValueError(
                f"Unsupported image shape: {image.shape}"
            )

        if image.shape[0] != self.in_channels:
            raise ValueError(
                f"Expected {self.in_channels} channels, "
                f"got {image.shape[0]}"
            )

        original_size = image.shape[1:]

        image = np.nan_to_num(
            image.astype(np.float32),
            nan=0.0,
            posinf=0.0,
            neginf=0.0
        )

        for c in range(image.shape[0]):
            channel = image[c]
            low = np.percentile(channel, 1)
            high = np.percentile(channel, 99)

            if high > low:
                image[c] = (
                    np.clip(channel, low, high) - low
                ) / (high - low)
            else:
                image[c] = 0.0

        tensor = torch.from_numpy(
            image.copy()
        ).unsqueeze(0)

        tensor = F.interpolate(
            tensor,
            size=(self.patch_size, self.patch_size),
            mode="bilinear",
            align_corners=False
        )

        return tensor, original_size

    @torch.inference_mode()
    def predict(self, image_bytes):
        tensor, original_size = self.preprocess(
            image_bytes
        )

        logits = self.model(tensor.to(DEVICE))

        probabilities = torch.sigmoid(logits)

        probabilities = F.interpolate(
            probabilities,
            size=original_size,
            mode="bilinear",
            align_corners=False
        )

        probability = (
            probabilities[0, 0]
            .cpu()
            .numpy()
        )

        mask = (
            probability >= self.threshold
        ).astype(np.uint8) * 255

        return mask, probability
