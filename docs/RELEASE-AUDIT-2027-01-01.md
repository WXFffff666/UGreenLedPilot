# v2.3.2 正式发布产物复验（2027-01-01）

复验对象不是本地临时打包文件，而是 [GitHub Release v2.3.2](https://github.com/WXFffff666/UGreenLedPilot/releases/tag/v2.3.2) 的正式 `UGreenLedPilot-2.3.2.x86_64.fpk`。

- 正式标签提交：`99ae74521e9a119f638bfd0c44864361c134f607`
- 产物大小：1,028,432 字节
- SHA-256：`88f4a47d50f4de767367b5c3fb60fdfb656e9a04d4e8e63dfcab3693221c704b`
- [正式发布 CI](https://github.com/WXFffff666/UGreenLedPilot/actions/runs/53123544709)：224 项测试均通过；固定版本驱动构建、fnpack 打包、正式 Release 上传完成。
- 独立 Windows/Python 3.12 复验：正式包解包、实际运行 AppContext、PilotController、HTTPServer，使用环回地址和合成硬件适配器；**31 项实际 HTTP/状态断言全通过**。

| 核心流程 | 实际结果 |
| --- | --- |
| 账户与启动 | 登录页、首次改密提示、改密、重新登录、正式包版本、虚拟设备探测均正常 |
| 前端与状态 | 认证后的页面与静态 JS 可访问，SSE 返回实际状态快照 |
| LED 控制 | 全部开启、单灯模式、配色、亮度、呼吸效果、活动/速度闪烁设置，全部通过 |
| 日程与告警 | 夜间策略与告警配置可保存 |
| 持久化 | 保存后重新创建控制器，模式、颜色、亮度、效果、临时会话保持正确 |
| 热插拔 | 合成盘位从 fixture-a 替换为 fixture-b 后，真实 API 返回新映射 |
| 收尾 | 全部关闭、退出并重新登录均通过 |

## 复跑命令

从正式 Release 下载对应 FPK，Python 3.12+：

~~~bash
python tools/smoke_release.py path/to/UGreenLedPilot-2.3.2.x86_64.fpk --work build/smoke
~~~

脚本创建临时目录、运行实际打包的 Python 服务，仅绑定 `127.0.0.1` 的动态端口；硬件适配器、系统命令、底层设备探测与 uevent 均替换为合成实现，并禁止任何实际 subprocess 执行。不会运行包内的 LED 二进制，也不访问真实 NAS、I2C 或现有配置。

**尚未验证**：实体 DXP4800 Plus 的 I2C 指示灯、硬件热插拔或飞牛系统实际安装。验收仅证明发布包与应用层的隔离核心路径可运行，不等同于硬件实机认证。此次仅补充文档/验收脚本，无需重新发版。
