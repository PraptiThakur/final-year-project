from __future__ import annotations
import argparse, csv, random
from pathlib import Path
import numpy as np
from PIL import Image
import rasterio
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader

class Block(nn.Module):
    def __init__(self, a, b):
        super().__init__()
        self.layers = nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.BatchNorm2d(b),nn.ReLU(inplace=True),nn.Conv2d(b,b,3,padding=1),nn.BatchNorm2d(b),nn.ReLU(inplace=True))
    def forward(self,x): return self.layers(x)

class SmallUNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.e1=Block(2,16); self.e2=Block(16,32); self.e3=Block(32,64); self.mid=Block(64,128)
        self.pool=nn.MaxPool2d(2)
        self.u3=nn.ConvTranspose2d(128,64,2,2); self.d3=Block(128,64)
        self.u2=nn.ConvTranspose2d(64,32,2,2); self.d2=Block(64,32)
        self.u1=nn.ConvTranspose2d(32,16,2,2); self.d1=Block(32,16)
        self.out=nn.Conv2d(16,1,1)
    def forward(self,x):
        a=self.e1(x); b=self.e2(self.pool(a)); c=self.e3(self.pool(b)); z=self.mid(self.pool(c))
        z=self.d3(torch.cat([self.u3(z),c],1)); z=self.d2(torch.cat([self.u2(z),b],1)); z=self.d1(torch.cat([self.u1(z),a],1))
        return self.out(z)

class SARDataset(Dataset):
    def __init__(self, rows, source, train=False, size=256, patches_per_scene=8):
        self.rows=rows; self.source=source; self.train=train; self.size=size; self.mult=patches_per_scene if train else 1
    def __len__(self): return len(self.rows)*self.mult
    def __getitem__(self, idx):
        row=self.rows[idx//self.mult]; sid=row['sample_id']
        with rasterio.open(self.source/'RASTER'/'IMG-TIFF'/'16-BIT'/f'{sid}.tiff') as ds:
            arr=ds.read(1).astype(np.float32)
        mask=np.asarray(Image.open(self.source/'IMAGES'/'LABELS-1D'/f'{sid}_1D.png'))>0
        if arr.shape != mask.shape: raise ValueError(f'Unaligned dimensions: {sid}')
        # Fixed dB normalization, NOT per-image percentiles: preserves cross-scene intensity meaning.
        valid=arr[np.isfinite(arr)]
        if valid.size == 0:
            raise ValueError(f'No valid SAR pixels: {sid}')
        median=float(np.median(valid))
        p05,p95=np.percentile(valid,[5,95])
        scale=max(float(p95-p05),1e-6)
        arr=np.nan_to_num(arr,nan=median,posinf=median,neginf=median)
        relative=np.clip(0.5+(arr-median)/scale,0,1).astype(np.float32)
        absolute=np.clip((arr+40)/40,0,1).astype(np.float32)
        arr=np.stack([absolute,relative],axis=0)
        mask=mask.astype(np.float32)
        h,w=arr.shape[-2:]; s=self.size
        if self.train:
            if random.random()<0.65 and mask.any():
                ys,xs=np.where(mask>0)
                j=random.randrange(len(ys)); cy,cx=int(ys[j]),int(xs[j])
                y=max(0,min(h-s,cy-random.randrange(s))); x=max(0,min(w-s,cx-random.randrange(s)))
            else:
                y=random.randrange(h-s+1); x=random.randrange(w-s+1)
            arr=arr[:,y:y+s,x:x+s]; mask=mask[y:y+s,x:x+s]
            if random.random()<0.5: arr=np.flip(arr,1);mask=np.flip(mask,0)
            if random.random()<0.5: arr=np.flip(arr,2);mask=np.flip(mask,1)
        else:
            # Deterministic resize for comparable validation/test scene-level evaluation.
            arr=np.stack([
                np.asarray(Image.fromarray(channel).resize(
                    (s,s),Image.Resampling.BILINEAR),dtype=np.float32)
                for channel in arr
            ],axis=0)
            mask=np.asarray(Image.fromarray(mask.astype(np.uint8)).resize((s,s),Image.Resampling.NEAREST),dtype=np.float32)
        return torch.from_numpy(np.array(arr, dtype=np.float32, copy=True)),torch.from_numpy(np.array(mask[None], dtype=np.float32, copy=True))

def evaluate(model,loader,device):
    model.eval(); tp=fp=fn=0; loss_total=0.; n=0
    with torch.no_grad():
        for x,y in loader:
            x=x.to(device); y=y.to(device); logits=model(x); loss=nn.functional.binary_cross_entropy_with_logits(logits,y)
            pred=(torch.sigmoid(logits)>=0.5); target=(y>=0.5)
            tp+=int((pred&target).sum());fp+=int((pred&~target).sum());fn+=int((~pred&target).sum())
            loss_total+=loss.item()*len(x);n+=len(x)
    return dict(loss=round(loss_total/max(n,1),5),iou=round(tp/max(tp+fp+fn,1),5),dice=round(2*tp/max(2*tp+fp+fn,1),5),precision=round(tp/max(tp+fp,1),5),recall=round(tp/max(tp+fn,1),5))


def native_validate(model, rows, source, device, patch, batch_size):
    model.eval()
    tp=fp=fn=0

    with torch.inference_mode():
        for row in rows:
            sid=row["sample_id"]
            with rasterio.open(
                source/"RASTER"/"IMG-TIFF"/"16-BIT"/f"{sid}.tiff"
            ) as ds:
                raw=ds.read(1).astype(np.float32)

            target=np.asarray(Image.open(
                source/"IMAGES"/"LABELS-1D"/f"{sid}_1D.png"
            ))>0

            valid=raw[np.isfinite(raw)]
            if valid.size==0:
                raise ValueError(f"No valid pixels: {sid}")

            median=float(np.median(valid))
            p05,p95=np.percentile(valid,[5,95])
            scale=max(float(p95-p05),1e-6)
            raw=np.nan_to_num(
                raw,nan=median,posinf=median,neginf=median
            )
            image=np.stack([
                np.clip((raw+40)/40,0,1),
                np.clip(0.5+(raw-median)/scale,0,1)
            ],axis=0).astype(np.float32)

            _,h,w=image.shape
            stride=patch//2

            def positions(length):
                result=list(range(0,length-patch+1,stride))
                if result[-1]!=length-patch:
                    result.append(length-patch)
                return result

            windows=[
                (y,x) for y in positions(h) for x in positions(w)
            ]
            probs=np.zeros((h,w),dtype=np.float32)
            counts=np.zeros((h,w),dtype=np.float32)

            for start in range(0,len(windows),batch_size):
                batch=windows[start:start+batch_size]
                patches=np.stack([
                    image[:,y:y+patch,x:x+patch]
                    for y,x in batch
                ])
                tensor=torch.from_numpy(
                    np.array(patches,dtype=np.float32,copy=True)
                ).to(device)
                predictions=torch.sigmoid(
                    model(tensor)
                ).cpu().numpy()[:,0]

                for (y,x),prediction in zip(batch,predictions):
                    probs[y:y+patch,x:x+patch]+=prediction
                    counts[y:y+patch,x:x+patch]+=1

            prediction=(probs/counts)>=0.5
            tp+=int(np.count_nonzero(prediction & target))
            fp+=int(np.count_nonzero(prediction & ~target))
            fn+=int(np.count_nonzero(~prediction & target))

    iou=tp/max(tp+fp+fn,1)
    return {
        "iou":round(iou,5),
        "dice":round(2*tp/max(2*tp+fp+fn,1),5),
        "precision":round(tp/max(tp+fp,1),5),
        "recall":round(tp/max(tp+fn,1),5)
    }

def main():
    p=argparse.ArgumentParser();p.add_argument('--epochs',type=int,default=25);p.add_argument('--batch-size',type=int,default=4);p.add_argument('--size',type=int,default=256);p.add_argument('--lr',type=float,default=0.001);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parent);a=p.parse_args()
    torch.manual_seed(42);np.random.seed(42);random.seed(42)
    source=a.root/'data'/'sentinel1_source'; manifest=a.root/'data'/'sentinel1_training'/'metadata'/'manifest.csv'
    with manifest.open(newline='',encoding='utf-8') as f: rows=list(csv.DictReader(f))
    splits={s:[r for r in rows if r['split']==s] for s in ('train','val','test')}
    assert sum(map(len,splits.values()))==len(rows) and all(splits.values())
    groups={s:{r['source_group'] for r in rs} for s,rs in splits.items()}
    assert not(groups['train']&groups['val'] or groups['train']&groups['test'] or groups['val']&groups['test']), 'Source group leakage!'
    print('Split sizes:',{k:len(v) for k,v in splits.items()})
    loaders={s:DataLoader(SARDataset(rs,source,train=(s=='train'),size=a.size),batch_size=a.batch_size,shuffle=(s=='train'),num_workers=0,pin_memory=torch.cuda.is_available()) for s,rs in splits.items()}
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu');print('Device:',device)
    model=SmallUNet().to(device);optimizer=torch.optim.AdamW(model.parameters(),lr=a.lr); scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=a.epochs)
    out=a.root/'outputs'/'sentinel1_model';out.mkdir(parents=True,exist_ok=True);ckpt=out/'marineguard_sar_2ch_v3.pt'
    best=-1;best_epoch=0
    for epoch in range(1,a.epochs+1):
        model.train();total=0.;n=0
        for x,y in loaders['train']:
            x=x.to(device);y=y.to(device);optimizer.zero_grad(set_to_none=True)
            logits=model(x);bce=nn.functional.binary_cross_entropy_with_logits(logits,y)
            prob=torch.sigmoid(logits);dice=1-(2*(prob*y).sum(dim=(1,2,3))+1)/((prob+y).sum(dim=(1,2,3))+1)
            loss=bce+dice.mean();loss.backward();optimizer.step();total+=loss.item()*len(x);n+=len(x)
        scheduler.step();val=native_validate(model,splits['val'],source,device,a.size,a.batch_size)
        print(f'Epoch {epoch:02}/{a.epochs} train_loss={total/n:.4f} val={val}',flush=True)
        if val['iou']>best:
            best=val['iou'];best_epoch=epoch
            torch.save({'model_state_dict':model.state_dict(),'epoch':epoch,'val_metrics':val,'input_channels':2,'input_size':a.size,'normalization':'absolute_and_scene_relative_v3','polarization':'unknown','mask_rule':'value>0','model':'SmallUNet'},ckpt)
    print('Best validation IoU:',best,'epoch:',best_epoch,'checkpoint:',ckpt)
    print('V3 training complete. Held-out test not evaluated.')

if __name__=='__main__':main()
