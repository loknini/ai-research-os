"""Recognize short follow-ups to a background run."""
import re


_STATUS = re.compile(
    r"(?:(?:请问|帮我看看|看看|刚才(?:的|那次)?|这个|那个|这次|这项|那项|现在|目前|它|的)\s*)*"
    r"(?:研读|任务|委托|后台运行|运行)?\s*"
    r"(?:做完了?吗|完成了?吗|有结果了吗|结果出来了吗|进度(?:如何|怎么样)|进展(?:如何|怎么样)|"
    r"现在怎么样了|到哪一步了|做到哪了|卡在哪(?:个节点|一?步|了|里)?|"
    r"为什么(?:失败|卡住)了?|在等(?:什么|审批吗))\s*[呢啊呀]?[？?。.!！]*", re.I)


def is_run_progress_question(text: str) -> bool:
    return bool(_STATUS.fullmatch(text.strip()))
