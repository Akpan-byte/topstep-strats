import json, os, sys, time, urllib.request
import pandas as pd

shard_id = int(sys.argv[1])
n_shards = int(sys.argv[2])
df = pd.read_parquet("data/tier4_1678_pools.parquet")
todo = df.iloc[shard_id::n_shards].reset_index(drop=True)
print(f"[Tier4-1m Shard {shard_id}/{n_shards}] Pulling 180d 1m OHLCV for {len(todo)} Tier-4 pools...", flush=True)

def get_json(url):
    for att in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
            with urllib.request.urlopen(req, timeout=12) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429: time.sleep(15 * (att + 1))
            else: return None
        except Exception:
            time.sleep(2)
    return None

rows = []
t0 = time.time()
for idx, row in todo.iterrows():
    addr, base, wh = row["pool"], row["base"], int(row["wallet_hits"])
    before = None
    bars = []
    # 150 pages * 1000 1m bars = ~104 days; 260 pages = 180 days (cap at 180 pages ~125 days per pool to fit 6h GH limit cleanly)
    for _ in range(180):
        url = f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{addr}/ohlcv/minute?aggregate=1&limit=1000"
        if before is not None: url += f"&before_timestamp={before}"
        oh = get_json(url)
        time.sleep(2.05)
        if not oh: break
        lst = ((oh.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        if not lst: break
        bars.extend(lst)
        if len(lst) < 950: break
        before = lst[-1][0]
    for b in bars:
        rows.append((addr, base, int(b[0]), float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5])))
    if (idx + 1) % 10 == 0 or idx + 1 == len(todo):
        print(f"  [1m Shard {shard_id}] {idx+1}/{len(todo)} pools | {len(rows):,} 1m bars | elapsed={time.time()-t0:.0f}s", flush=True)

os.makedirs("out", exist_ok=True)
out_df = pd.DataFrame(rows, columns=["pool","base","ts","open","high","low","close","vol_usd"])
for c in ["open","high","low","close","vol_usd"]:
    out_df[c] = out_df[c].astype("float32")
out_df.to_parquet(f"out/t4_1m_shard_{shard_id:02d}.parquet", index=False, compression="zstd")
print(f"[1m Shard {shard_id}] DONE! {len(out_df):,} 1m bars across {out_df.pool.nunique()} pools.", flush=True)
