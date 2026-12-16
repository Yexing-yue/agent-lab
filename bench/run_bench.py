# -*- coding: utf-8 -*-
"""
故障注入压测：对比「关闭 / 启用指数退避重试」下的成功率、失败率与延迟。

实验口径（必须随结果一起写进 results/report.md）：
  1. 故障由客户端按 --fail-rate 注入，不是真实网络统计；
  2. 故障分两类：transient（可重试，TimeoutError）与 permanent（不可重试，ValueError），
     transient 占比由 --recoverable-ratio 控制；
  3. 两组实验共享同一份首次故障序列（由 --seed 预先生成），唯一变量是重试开关，保证 A/B 可比；
  4. 重试子尝试的故障由 (seed, round_id, attempt) 确定性派生，可完全复现；
  5. 延迟为单次任务端到端耗时（含退避等待），P50/P95 取升序分位数。

注意：本脚本用模拟请求验证「重试机制」的容错效果，不消耗 token。
      它产出的数字 **不是** Agent 的真实网络表现，写进简历时必须带
      「故障注入压测」口径说明；若要报告真实链路表现，请替换 call_once 为实际 API 调用。

用法（在仓库根目录）：
  python bench/run_bench.py --mode no_retry --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
  python bench/run_bench.py --mode retry    --rounds 200 --fail-rate 0.12 --seed 42 --out-dir bench
输出：
  bench/result_no_retry.json / bench/result_retry.json
"""
import argparse
import json
import random
import time
from datetime import datetime
from pathlib import Path

DEFAULT_OUT_DIR = Path(__file__).resolve().parent


def make_first_faults(rounds, fail_rate, recoverable_ratio, seed):
    """预先生成首次尝试的故障序列，两组实验共用，保证唯一变量是重试开关。"""
    rng = random.Random(seed)
    faults = []
    for _ in range(rounds):
        if rng.random() < fail_rate:
            faults.append("transient" if rng.random() < recoverable_ratio else "permanent")
        else:
            faults.append(None)
    return faults


def retry_fault(round_id, attempt, fail_rate, recoverable_ratio, seed):
    """第 attempt 次重试的故障，确定性派生，保证可复现。"""
    r = random.Random(seed * 1000003 + round_id * 997 + attempt * 31)
    if r.random() < fail_rate:
        return "transient" if r.random() < recoverable_ratio else "permanent"
    return None


def call_once(fault):
    """模拟一次上游请求。接入真实 API 时把函数体替换为 client.chat.completions.create(...)。"""
    time.sleep(0.002)
    if fault == "transient":
        raise TimeoutError("simulated transient upstream timeout")
    if fault == "permanent":
        raise ValueError("simulated permanent failure (invalid request)")
    return {"ok": True, "text": "pong"}


def run_round(fault, mode, round_id, args):
    """返回 (是否成功, 重试次数, 失败原因)。"""
    try:
        call_once(fault)
        return True, 0, None
    except TimeoutError:
        if mode == "no_retry":
            return False, 0, "transient"
    except ValueError:
        return False, 0, "permanent"

    attempts = 0
    for k in range(1, args.max_retries + 1):
        attempts = k
        time.sleep(args.base_delay * (2 ** (k - 1)))
        f = retry_fault(round_id, k, args.fail_rate, args.recoverable_ratio, args.seed)
        try:
            call_once(f)
            return True, attempts, None
        except TimeoutError:
            continue
        except ValueError:
            return False, attempts, "permanent"
    return False, attempts, "transient_exhausted"


def quantile(sorted_values, q):
    idx = min(len(sorted_values) - 1, int(round(q * (len(sorted_values) - 1))))
    return round(sorted_values[idx], 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["no_retry", "retry"], required=True)
    ap.add_argument("--rounds", type=int, default=200)
    ap.add_argument("--fail-rate", type=float, default=0.12)
    ap.add_argument("--recoverable-ratio", type=float, default=0.8)
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--base-delay", type=float, default=0.005)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = ap.parse_args()

    faults = make_first_faults(args.rounds, args.fail_rate, args.recoverable_ratio, args.seed)
    success = permanent = transient_unresolved = retry_attempts = 0
    latencies = []
    t0 = time.perf_counter()

    for i, fault in enumerate(faults):
        start = time.perf_counter()
        ok, attempts, reason = run_round(fault, args.mode, i, args)
        latencies.append(time.perf_counter() - start)
        retry_attempts += attempts
        if ok:
            success += 1
        elif reason == "permanent":
            permanent += 1
        else:
            transient_unresolved += 1

    latencies.sort()
    out = {
        "mode": args.mode,
        "rounds": args.rounds,
        "seed": args.seed,
        "injected_fail_rate": args.fail_rate,
        "recoverable_ratio": args.recoverable_ratio,
        "max_retries": args.max_retries,
        "success": success,
        "success_rate": round(success / args.rounds, 4),
        "failure_rate": round(1 - success / args.rounds, 4),
        "permanent_failures": permanent,
        "transient_failures_unresolved": transient_unresolved,
        "total_retry_attempts": retry_attempts,
        "p50_latency_s": quantile(latencies, 0.50),
        "p95_latency_s": quantile(latencies, 0.95),
        "wall_time_s": round(time.perf_counter() - t0, 3),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "caveat": "故障为客户端注入的模拟故障，用于验证重试机制的容错效果，不代表生产环境网络质量；写进简历须标注「故障注入压测」。",
    }
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / f"result_{args.mode}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    print("written to", path.resolve())


if __name__ == "__main__":
    main()
