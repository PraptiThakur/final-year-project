import torch
import torch.nn as nn
import torch.nn.functional as F

class ConvBlock(nn.Module):

    def __init__(self, a, b):
        super().__init__()
        self.net = nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(inplace=True), nn.Conv2d(b, b, 3, padding=1), nn.BatchNorm2d(b), nn.ReLU(inplace=True))

    def forward(self, x):
        return self.net(x)

class SmallUNet(nn.Module):

    def __init__(self, in_channels=1, base=16):
        super().__init__()
        self.enc1 = ConvBlock(in_channels, base)
        self.enc2 = ConvBlock(base, base * 2)
        self.enc3 = ConvBlock(base * 2, base * 4)
        self.pool = nn.MaxPool2d(2)
        self.mid = ConvBlock(base * 4, base * 8)
        self.dec3 = ConvBlock(base * 12, base * 4)
        self.dec2 = ConvBlock(base * 6, base * 2)
        self.dec1 = ConvBlock(base * 3, base)
        self.head = nn.Conv2d(base, 1, 1)

    def forward(self, x):
        a = self.enc1(x)
        b = self.enc2(self.pool(a))
        c = self.enc3(self.pool(b))
        m = self.mid(self.pool(c))
        x = self.dec3(torch.cat([F.interpolate(m, size=c.shape[-2:], mode='bilinear', align_corners=False), c], 1))
        x = self.dec2(torch.cat([F.interpolate(x, size=b.shape[-2:], mode='bilinear', align_corners=False), b], 1))
        x = self.dec1(torch.cat([F.interpolate(x, size=a.shape[-2:], mode='bilinear', align_corners=False), a], 1))
        return self.head(x)
