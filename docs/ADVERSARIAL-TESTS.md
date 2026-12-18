# 三组件专项负面输入、并发及稳定性验收

本测试仅在临时数据库及本机 loopback 上执行，使用隔离的合成账号，不会向实际邮箱、MSN、Minecraft 或公开服务器发起攻击。既有全量回归仍须全部运行。

## 本地实测与修复
- Console 原先对过深 JSON、孤立 Unicode 代理项和非有限数返回 500；修复后均按预期拒绝，新增重复键、非法编码、超限、重复安全头、验证错误脱敏等回归。64 次并发错误登录仅 8 次进入密码验证；24 次并发 MFA 恢复码与 24 次并发服务票据各仅成功一次。4 项专项测试通过。
- Bridge 首次 32 并发突发真实 HTTP 测试发生连接重置；改为有界 loopback HTTP 服务（等待队列 128，最多 64 处理线程，超限返回 503）。同样的 512 请求突发与 5 秒持续测试重新通过。另有独立撤权竞态、负面输入及过载恢复用例。
- 三个可独立部署组件使用内容一致的输入保护模块，检查严格 JSON、结构深度、Unicode、消息长度等。正常 JSON 请求及二进制上传保留对应行为。4 项共享保护用例通过。
- Console 本机真实 HTTP：512 次突发（p95 147.28 ms），5 秒 376 次持续请求（p95 14.99 ms）；Bridge：512 次突发（p95 157.74 ms），5 秒 385 次持续请求（p95 10.07 ms）。两者均通过数据库完整性及退出检查。这些为单次短测，非生产容量或 SLA。
- Email 实际应用专项与持续测试依赖完整运行环境，交由 GitHub CI 执行，不把本地账户安全模块单测当作实际应用验收。

## 重现
在各组件目录安装对应 requirements.txt 以及 httpx，然后执行：
```sh
python -m unittest discover -s tests -p test_adversarial_security.py -v
```
Bridge 另执行 `python -m unittest discover -s tests -p test_local_http.py -v`。
根目录执行：
```sh
python scripts/test_input_guard.py -v
python scripts/suite_http_soak.py console --seconds 180
python scripts/suite_http_soak.py email --seconds 180
python scripts/suite_http_soak.py bridge --seconds 180
```
GitHub 工作流 Suite adversarial and bounded HTTP stability 自动运行共享测试、三个组件专项测试及每组件 512 请求突发和 180 秒持续测试（32 并发突发、8 并发持续）。按预期响应、数据库完整性及退出状态严格断言，保留 JSONL 结果。状态需查看当前提交的 Actions 实际日志。

## 验收范围
隔离负面测试、有限并发和 3 分钟持续运行并不能证明所有输入、生产负载、长时间运行或未知漏洞均无风险。真实提供商账号、真实邮件发送/接收、外部 MSN 连接、需授权的 Minecraft 实例，以及长时生产容量验收仍需独立授权与环境，不能用模拟结果替代。
