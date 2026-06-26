"""集計結果のグラフ化（matplotlib）。任意機能。"""
from __future__ import annotations

from pathlib import Path


def make_charts(per_task: list[dict], out_dir: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    servers = sorted({r["server"] for r in per_task})
    task_ids = sorted({r["task_id"] for r in per_task})

    # 指標ごとにタスク×サーバーのグループ棒グラフ
    metrics = [
        ("total_tokens_med", "合計トークン数（中央値）"),
        ("tool_calls_med", "ツール呼び出し回数（中央値）"),
        ("latency_med", "レイテンシ 秒（中央値）"),
        ("cost_med", "コスト USD（中央値）"),
    ]

    lookup = {(r["server"], r["task_id"]): r for r in per_task}
    width = 0.8 / max(len(servers), 1)

    for key, title in metrics:
        fig, ax = plt.subplots(figsize=(10, 5))
        x = range(len(task_ids))
        for i, server in enumerate(servers):
            vals = [lookup.get((server, t), {}).get(key, 0) or 0 for t in task_ids]
            offset = [xi + i * width for xi in x]
            ax.bar(offset, vals, width=width, label=server)
        ax.set_xticks([xi + width * (len(servers) - 1) / 2 for xi in x])
        ax.set_xticklabels(task_ids, rotation=30, ha="right")
        ax.set_title(title)
        ax.legend()
        fig.tight_layout()
        path = out_dir / f"chart_{key}.png"
        fig.savefig(path, dpi=120)
        plt.close(fig)
        print(f"  グラフ: {path}")
