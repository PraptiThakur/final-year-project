import argparse
import random
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader
import torch.nn.functional as F

class SegDataset(Dataset):
    def __init__(self, root, split, size=256, augment=False):
        self.root = Path(root)
        df = pd.read_csv(self.root / 'metadata' / 'manifest.csv')
        self.rows = df[df['split'] == split].to_dict('records')
        if not self.rows:
            raise ValueError(f'No samples for {split}')
        self.size, self.augment = size, augment

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        with Image.open(self.root / row['image_path']) as im:
            image = np.asarray(im.convert('RGB').resize((self.size, self.size), Image.Resampling.BILINEAR), dtype=np.float32).copy() / 255.0
        with Image.open(self.root / row['mask_path']) as im:
            mask = np.asarray(im.resize((self.size, self.size), Image.Resampling.NEAREST), dtype=np.float32).copy()
        mask = (mask > 0).astype(np.float32)
        if self.augment:
            if random.random() < 0.5:
                image, mask = np.flip(image, 1), np.flip(mask, 1)
            if random.random() < 0.5:
                image, mask = np.flip(image, 0), np.flip(mask, 0)
        image = torch.from_numpy(np.ascontiguousarray(image.transpose(2, 0, 1)))
        mask = torch.from_numpy(np.ascontiguousarray(mask[None, ...]))
        return image, mask

class Block(nn.Module):
    def __init__(self, c_in, c_out):
        super().__init__()
        self.net = nn.Sequential(nn.Conv2d(c_in, c_out, 3, padding=1), nn.BatchNorm2d(c_out), nn.ReLU(inplace=True), nn.Conv2d(c_out, c_out, 3, padding=1), nn.BatchNorm2d(c_out), nn.ReLU(inplace=True))
    def forward(self, x):
        return self.net(x)

class SmallUNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.e1, self.e2, self.e3 = Block(3, 16), Block(16, 32), Block(32, 64)
        self.mid = Block(64, 128)
        self.d3, self.d2, self.d1 = Block(128 + 64, 64), Block(64 + 32, 32), Block(32 + 16, 16)
        self.out = nn.Conv2d(16, 1, 1)
    def forward(self, x):
        a = self.e1(x)
        b = self.e2(F.max_pool2d(a, 2))
        c = self.e3(F.max_pool2d(b, 2))
        z = self.mid(F.max_pool2d(c, 2))
        for skip, layer in [(c, self.d3), (b, self.d2), (a, self.d1)]:
            z = F.interpolate(z, size=skip.shape[-2:], mode='bilinear', align_corners=False)
            z = layer(torch.cat((z, skip), dim=1))
        return self.out(z)

def loss_fn(logits, target):
    bce = F.binary_cross_entropy_with_logits(logits, target)
    probs = torch.sigmoid(logits)
    dims = (1, 2, 3)
    dice = (2 * (probs * target).sum(dims) + 1) / (probs.sum(dims) + target.sum(dims) + 1)
    return bce + (1 - dice.mean())

@torch.no_grad()
def evaluate(model, loader, device):
    model.eval()
    tp = fp = fn = 0
    loss_sum = 0
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        logits = model(x)
        loss_sum += loss_fn(logits, y).item() * len(x)
        pred = torch.sigmoid(logits) >= 0.5
        gt = y > 0.5
        tp += (pred & gt).sum().item()
        fp += (pred & ~gt).sum().item()
        fn += (~pred & gt).sum().item()
    iou = tp / max(1, tp + fp + fn)
    dice = 2 * tp / max(1, 2 * tp + fp + fn)
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    return dict(loss=loss_sum / len(loader.dataset), iou=iou, dice=dice, precision=precision, recall=recall)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--root', default='backend/AI_model/data/sentinel1_training')
    p.add_argument('--out', default='backend/AI_model/outputs/sentinel1_model')
    p.add_argument('--epochs', type=int, default=25)
    p.add_argument('--batch-size', type=int, default=4)
    p.add_argument('--size', type=int, default=256)
    p.add_argument('--lr', type=float, default=1e-3)
    args = p.parse_args()
    random.seed(42); np.random.seed(42); torch.manual_seed(42)
    if torch.cuda.is_available(): torch.cuda.manual_seed_all(42)
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print('Device:', device, '| CUDA:', torch.cuda.is_available(), flush=True)
    if device.type == 'cuda': print('GPU:', torch.cuda.get_device_name(0), flush=True)
    train = DataLoader(SegDataset(args.root, 'train', args.size, True), batch_size=args.batch_size, shuffle=True, num_workers=0)
    val = DataLoader(SegDataset(args.root, 'val', args.size), batch_size=args.batch_size, num_workers=0)
    test = DataLoader(SegDataset(args.root, 'test', args.size), batch_size=args.batch_size, num_workers=0)
    model = SmallUNet().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    best = -1.0
    for epoch in range(1, args.epochs + 1):
        model.train(); running = 0
        for x, y in train:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(x), y)
            loss.backward(); optimizer.step()
            running += loss.item() * len(x)
        metrics = evaluate(model, val, device)
        print(f'Epoch {epoch:02d}/{args.epochs} train_loss={running/len(train.dataset):.4f} val_loss={metrics["loss"]:.4f} val_IoU={metrics["iou"]:.4f} val_Dice={metrics["dice"]:.4f}', flush=True)
        if metrics['iou'] > best:
            best = metrics['iou']
            torch.save({'model_state_dict': model.state_dict(), 'architecture': 'SmallUNet-RGB-16-32-64-128', 'input_channels': 3, 'input_size': args.size, 'threshold': 0.5, 'epoch': epoch, 'val_metrics': metrics}, out / 'marineguard_sentinel1_rgb_v1.pt')
    ckpt = torch.load(out / 'marineguard_sentinel1_rgb_v1.pt', map_location=device, weights_only=True)
    model.load_state_dict(ckpt['model_state_dict'])
    metrics = evaluate(model, test, device)
    print('BEST VAL IoU:', round(best, 4), '| epoch:', ckpt['epoch'])
    print('HELD-OUT TEST:', {k: round(v, 4) for k, v in metrics.items()})
    print('Checkpoint:', (out / 'marineguard_sentinel1_rgb_v1.pt').resolve())

if __name__ == '__main__':
    main()
