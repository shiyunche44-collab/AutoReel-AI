import sys

from ..team import playbook
from .main import main

# 复盘官的打法手册(开场 / 结尾 / 标题权重、配对实验、逐拍版式、流程体检调过的参数)挂到流水线上。
# 以前只在 worker 里挂,现在流水线由 Claude 会话经这个命令行推进,所以挂在这里;
# 测试直接调 `main()`,不经过这里,黄金快照不受学习权重影响。
playbook.install()

sys.exit(main())
