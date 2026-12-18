# Skyski Suite — 三合一协作套件

将统一登录、协作邮箱与 MSN 即时通信整合到一个仓库。现阶段为重新审计与验收的开发版本，不表示已达到生产部署条件。

| 组件 | 目录 | 功能 |
|---|---|---|
| Skyski Console | [apps/console](apps/console/) | 统一登录、二步验证、授权及反向代理 |
| Skyski Shared Email | [apps/email](apps/email/) | 协作邮箱、账户管理、即时通信入口 |
| Skyski MSN Bridge | [apps/bridge](apps/bridge/) | MSN 服务桥接、联系人与消息权限 |

## MSN 新方向：自主托管

新的开发分支引入独立的 `selfhost` 服务配置，不自动迁移旧服务账户、权限或队列。现有 Bridge 客户端可使用明确配置的私有 MSNP8/9 服务；现已选定 CrossTalk 为优先自建上游，已发现可访问的第三方 AZUL 源码镜像，完整来源核验、剩余依赖、源码审计、Fork 与部署仍待完成。阅读 [自建 MSN 开发与验收计划](docs/SELFHOST-MSN.md)。

## 下一步计划

1. 各组件依赖、后端及前端回归；确认 Windows / Linux / Docker 的安装与运行。
2. 在真实 HTTPS、Nginx、浏览器及三个真实应用进程或容器上执行跨组件功能和撤权测试。
3. 单独验收身份认证、二步验证、越权、会话失效、CSRF、注入、凭据和网络隔离；检查依赖风险。
4. 在独立测试账户验证 Gmail、Outlook 和自建 MSN 服务的端到端收发。CI 不使用真实账户或生产数据。
5. 记录每个确实执行的测试及失败结果，修复后重新验收。未执行的测试不视为通过。

## 验收记录

查看 [三合一基础验收](docs/AUDIT-STATUS.md) 和 [负面输入、并发及稳定性专项记录](docs/ADVERSARIAL-TESTS.md)。各批次只使用对应 GitHub Actions 的实际结果；未运行的外部账号或需要许可的步骤不视为通过。

## 开发与部署

阅读各组件目录的 README 和部署说明。每个组件有独立工作目录及依赖。
将实际密钥、密码、会话和数据库置于 Git 仓库之外；不要直接公开内部服务端口。
原 Console 的 `apps/console/deploy/compose.email-bridge.yaml` 为三组件联合 Docker 部署配置，必须按其配置说明提供独立状态目录及安全的反向代理设置。
源码来源见 [导入清单](docs/SOURCE-IMPORT.md)。本仓库保留原组件的代码及声明，不自行添加授权条款。
