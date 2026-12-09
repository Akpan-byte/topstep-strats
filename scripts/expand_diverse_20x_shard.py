import json, os, sys, time, urllib.request
from collections import Counter
import pandas as pd

shard_id = int(sys.argv[1])
n_shards = int(sys.argv[2])

local_w = pd.read_parquet("data/tier4_diverse_12k_wallets.parquet").iloc[shard_id::n_shards]["wallet"].tolist()
pools_df = pd.read_parquet("data/diverse_1000_pools.parquet").iloc[shard_id::n_shards]

# Step 1: Harvest diverse Raydium/Orca/Meteora wallets from GeckoTerminal /trades
gt_wallets = set()
for _, prow in pools_df.iterrows():
    paddr = prow["pool"]
    url = f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{paddr}/trades"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=10).read().decode())
        for item in (d.get("data") or []):
            addr = (item.get("attributes") or {}).get("tx_from_address")
            if addr and len(addr) >= 32:
                gt_wallets.add(addr)
    except Exception:
        pass
    time.sleep(2.1)

wallets = list(dict.fromkeys(list(gt_wallets) + local_w))[:1500]
print(f"[Diverse 20x Shard {shard_id}/{n_shards}] GT_diverse={len(gt_wallets)} + local={len(local_w)} -> scanning {len(wallets)} wallets", flush=True)

RPCS = ["https://api.mainnet-beta.solana.com", "https://solana-rpc.publicnode.com"]
PROGS = ["TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"]
SKIP = {"So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}

def rpc_call(payload, ridx):
    for att in range(5):
        url = RPCS[(ridx + att) % len(RPCS)]
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type":"application/json","User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as r:
                d = json.loads(r.read().decode())
                if "result" in d: return d["result"]
        except Exception:
            time.sleep(1.2 * (att + 1))
    return None

mints = Counter()
for idx, w in enumerate(wallets, 1):
    wm = set()
    for prog in PROGS:
        res = rpc_call({"jsonrpc":"2.0","id":1,"method":"getTokenAccountsByOwner","params":[w,{"programId":prog},{"encoding":"jsonParsed"}]}, idx)
        if res and isinstance(res, dict):
            for acc in (res.get("value") or []):
                m = (((acc.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info",{}).get("mint")
                if m and m not in SKIP: wm.add(m)
        time.sleep(0.25)
    for m in wm: mints[m] += 1
    if idx % 100 == 0 or idx == len(wallets):
        print(f"  [Diverse 20x Shard {shard_id}] wallets={idx}/{len(wallets)} | unique_mints={len(mints):,}", flush=True)

cand_mints = [m for m, _ in mints.most_common()]
by_mint = {}
for i in range(0, len(cand_mints), 30):
    batch = cand_mints[i:i+30]
    try:
        req = urllib.request.Request("https://api.dexscreener.com/tokens/v1/solana/" + ",".join(batch), headers={"User-Agent":"Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=12).read().decode())
        if isinstance(data, list):
            for p in data:
                addr = p.get("pairAddress","")
                bt = p.get("baseToken") or {}
                m = bt.get("address","")
                if not addr or not m: continue
                liq = float((p.get("liquidity") or {}).get("usd") or 0)
                fdv = float(p.get("fdv") or p.get("marketCap") or 0)
                v24 = float((p.get("volume") or {}).get("h24") or 0)
                rec = {"mint":m,"pool":addr,"base":bt.get("symbol",""),"dex_id":p.get("dexId",""),
                       "wallet_hits":int(mints[m]),"fdv_usd":fdv,"liq_usd":liq,"vol_24h":v24}
                if m not in by_mint or (liq+v24) > (by_mint[m]["liq_usd"]+by_mint[m]["vol_24h"]):
                    by_mint[m] = rec
    except Exception:
        time.sleep(3)
    time.sleep(0.22)

os.makedirs("out", exist_ok=True)
out_df = pd.DataFrame(list(by_mint.values()))
out_df.to_parquet(f"out/exp_diverse_shard_{shard_id:02d}.parquet", index=False, compression="zstd")
print(f"[Diverse 20x Shard {shard_id}] DONE! Discovered {len(out_df):,} diverse Solana DEX pools.", flush=True)
