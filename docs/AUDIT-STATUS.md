# 三合一验收记录

日期：2026-12-18。以下仅代表当前合并工作树的本地执行结果，不继承原仓库的 CI 结论。

| 项目 | 本地结果 |
|---|---|
| Bridge Python 单元回归 | 91/91 |
| Email JS 单元回归 | 11/11 |
| Console 撤权与迁移 | 5/5 |
| Email 撤权消费者与权限 | 10/10 |
| Email 登录限流（SQLite 并发、跨 IP、重开数据库及过期清理） | 3/3 |
| Python/JavaScript 语法 | 121/121 Python，9/9 JS |
| Email Windows / Linux Docker 分发包结构 | 两份通过 |
| 根目录 CI YAML 可解析性 | 17/17 |
| 基础凭据模式扫描 | 未匹配已检查的凭据模式或敏感文件名 |

局限：本地执行环境没有装齐完整 pytest / Web Push / XML 依赖，也没有可用的 Docker、Nginx 或 Chromium 浏览器，不能声明完整后端、实际部署、跨平台、浏览器、外部服务及依赖安全扫描通过。新增的真实 HTTP 登录限流验收也必须由完整 CI 执行。所有联动测试已改为使用同一个仓库的兄弟组件，而非取回旧仓库固定版本。原测试报告为历史证据，不能替代新 CI。

新增审计发现：原 Email 本地登录 IP 限流为进程内字典，重启或独立进程无法共享，且只按 IP 限制。现已改为 SQLite 事务中持久化的 IP、账户和二步验证限流，新增独立回归测试。真实 API 测试已添加，尚未在完整 CI 中执行。

## 首轮远端验收（4e696bf）

GitHub Actions 的源码扫描、Console 依赖扫描、Console 回归、Halo、Foxel、MCSManager OIDC、原生三组件撤权、Bridge 和 Console/Email HTTPS SSO 工作流实际通过。Email 完整回归及收件人界面工作流中，两条测试仍尝试访问已删除的进程内限流字典，导致 103/105 Python 用例通过、2 条失败（Windows 两版本同样两条失败）；修改测试的预置条件以使测试 IP 限流窗口过期，不移除测试断言、不清除账户或 MFA 桶。Email 依赖审计报告 Pillow 12.3.0 有 42 条需要修复的已知漏洞记录，建议 13.0.0。升级约束至 13.0.0–13.x，并在本地 Pillow 13.0.0 运行真实 PNG/JPEG 信纸及附件渲染测试，均通过。上述修正需要新的完整 CI 确认；不视为已经通过。首轮 Docker 联合部署与 MCSManager panel 在记录时仍未完成。
