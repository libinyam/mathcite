# 带不带 mathcite 的对比测试（2026-12-19）

说明和结论见 [docs/agent-eval.md](../../docs/agent-eval.md)。

- `tasks.jsonl`：30 道题，含参考答案用的 Mathlib 名字（答题的 agent 没看过这个文件）
- `prompts/`：答题时实际给的题目和要求
- `answers/`：A 组（不带）和 B 组（带 mathcite）的回答。B 组查文献的原文引文已删去，只留 arXiv 号和编号
- `checks/`：Mathlib 名字核对、arXiv 核对的结果
- `reviews/`：两个评审 agent 的判定；`lean_key.json` 是评审时隐去的组别
- `scripts/`：核对和统计脚本，`python scripts/score.py` 重新统计
