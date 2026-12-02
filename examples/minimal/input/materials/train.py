import argparse, random
import numpy as np
import torch

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', default='config.yaml')
    p.add_argument('--lr', type=float, default=0.001)
    args = p.parse_args()
    torch.manual_seed(42)
    np.random.seed(42)
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.01)

if __name__ == '__main__':
    main()
