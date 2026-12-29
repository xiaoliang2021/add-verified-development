# 可执行质量门禁

`scripts/quality_gate.py` 只运行配置中明确列出的命令，不猜测技术栈、不自动安装依赖、不修改项目文件。任一检查失败、超时或无法启动，脚本最终以非零状态退出。

## 一、配置

在项目根目录建立 `.agent/quality.json`：

```json
{
  "version": 1,
  "commands": [
    {
      "name": "typecheck",
      "argv": ["npm", "run", "typecheck"],
      "timeout_seconds": 300
    },
    {
      "name": "unit-tests",
      "argv": ["npm", "test", "--", "--run"],
      "timeout_seconds": 300
    },
    {
      "name": "build",
      "argv": ["npm", "run", "build"],
      "timeout_seconds": 600
    }
  ]
}
```

每项支持：

- `name`：必填，唯一且便于识别的名称。
- `argv`：必填，参数数组；可执行文件和每个参数分开填写。
- `cwd`：可选，相对项目根目录的工作目录。
- `env`：可选，需要额外覆盖的环境变量，值为字符串。
- `timeout_seconds`：可选，正数，默认 300 秒。

使用参数数组而不是 shell 命令字符串，避免依赖 shell 特性。若项目已有脚本，优先把复杂命令封装到项目脚本，再在这里调用。

Python 项目示例：

```json
{
  "version": 1,
  "commands": [
    {
      "name": "unit-tests",
      "argv": ["python", "-m", "pytest", "-q"]
    },
    {
      "name": "compile-check",
      "argv": ["python", "-m", "compileall", "-q", "src"]
    }
  ]
}
```

## 二、运行

从项目根目录执行：

```powershell
python "<skill目录>\scripts\quality_gate.py" --config .agent/quality.json
```

只运行指定检查：

```powershell
python "<skill目录>\scripts\quality_gate.py" --config .agent/quality.json --only unit-tests --only typecheck
```

显式指定项目根目录：

```powershell
python "<skill目录>\scripts\quality_gate.py" --config .agent/quality.json --root "D:\path\to\project"
```

退出码：

- `0`：全部实际执行并通过。
- `1`：至少一项失败、超时或无法启动。
- `2`：配置或参数错误。
- `130`：用户中断。

脚本逐项输出真实标准输出、错误输出、退出码和耗时。输出被截断、命令未运行或环境缺依赖时，都不得宣称质量门禁通过。
