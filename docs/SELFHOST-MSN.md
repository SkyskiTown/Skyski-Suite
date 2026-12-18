# MSN 自主托管开发与验收计划

## 当前选型：CrossTalk（2026-12-18）

按项目所有者最新选择，**优先使用 CrossTalk 自主托管**（不是连接 CrossTalk 公共服务），暂停 LFM 候选路线。保留已通过验证的通用 selfhost Bridge 接入层和历史 LFM 最小补丁及 CI 记录，不在本分支的默认 CI 中继续获取或执行 LFM。原 main 不变。

上游官方资料：
- [CrossTalk 官网](https://crosstalk.im/)
- [官网客户端兼容表](https://crosstalk.im/compat)
- [官方 FAQ](https://crosstalk.im/faq)
- [CrossTalk 源码组织](https://git.ugnet.xyz/CrossTalk) 与 [underground 源码组织](https://git.ugnet.xyz/undergr0und)，均来自官方 FAQ。

官网宣称其服务基于旧版 Escargot 的延续，包含 Python 与 Go 组件，支持 MSN 1–7、WLM 8/2009/2011/2012 以及多个其他历史协议；不同版本的能力和安全属性并不一致，项目仍为 Alpha。以上为上游公布的兼容性，**不等于我们已实测或 Bridge 已支持这些版本**。当前 Bridge 实际范围仍为此前验证的 MSNP8/9 及其通用测试夹具，后续是否支持其他版本须独立联测。

2026-12-18 源码获取状态：官方 FAQ 可以读取，但官方 Git 组织页面未能通过当前可用访问方式正常读取。GitHub 搜索到的相关项目为客户端而非经核实的完整 CrossTalk 服务端。没有导入、Fork、编译或运行 CrossTalk 源码，没有确认其具体许可证、当前提交、依赖或完整部署步骤。禁止将来源不明的客户端、旧版 Escargot 或第三方镜像冒充 CrossTalk 服务端。

2026-12-19 更新：已找到可读取的第三方 GitHub 镜像 [CubeNotFound/CrossTalk-AZUL-fork](https://github.com/CubeNotFound/CrossTalk-AZUL-fork)，候选固定提交 [3b5543c34c74a34c25e232daf2962c9b7133cbec](https://github.com/CubeNotFound/CrossTalk-AZUL-fork/commit/3b5543c34c74a34c25e232daf2962c9b7133cbec)（2026-11-26）。Git 树列出 725 个文件，许可证文本为 CC BY-NC 4.0，README、核心启动脚本、配置及依赖文件均可读取。另发现 [CubeNotFound/CrossTalk-reroute-fork](https://github.com/CubeNotFound/CrossTalk-reroute-fork)，候选提交 `9d306d2e8f3704450929245aec9f56fe38923bcf`，用于后续历史客户端接入。它们均非经核实的官方镜像，不能确认与官方最新安全修订一致；仅作为候选源码，不视为已导入、完整审计、测试或 Fork。

已核对的具体部署障碍：
- AZUL 版本自报 `0.7.0-dev`；配置以 MySQL/MariaDB 为当前数据库方向，网页与协议监听、跨服务通信、所有公开服务域名必须核对并迁往自有配置。
- `deps.txt` 包含官方 Git 仓库 `brutus` 和 `ins-client`；前者由 `core/http.py` 导入并用于开发模式 TLS，后者由 `util/ins_link.py` 导入。两者的完整可验证源码仍待取得；不得通过关闭 TLS 或伪造其认证行为来让测试通过。先核查是否能在不启用相关服务的前提下安全隔离可选依赖。
- README 尚未提供完整安装指引；账户初始化、数据库、认证及协议配置和迁移须以代码和独立测试验证。
- [官网安全公告](https://crosstalk.im/) 明确披露过来自旧 Escargot 代码的安全问题及数据泄露；候选镜像是否包含全部修复未知。不得默认将该版本直接公开部署。
- 许可证为非商业条款，保留原作者声明及修改记录；在分发或合并第三方源码前需要确认适用条件，不能给该组件未经授权改用其他许可证。

下一步：固定候选版本、完成来源及许可证核验，检查所有源码和资源、依赖并建立隔离验证环境；不要导入真实用户数据、密钥及私有配置。用户无需继续尝试打不开的站点；若第三方依赖无法核实，可考虑向项目维护者索取正式源码归档（保留 LICENSE、README、版本/提交信息）。在完成真实服务端验收前，继续维护通用接入层和可重复离线验收。

## 范围与限制

- 目标：使用自己的域名、自己的账户数据库、独立的 MSN 服务端，通过现有 Bridge 接入 Email 的即时通信和可选 Telegram Bot API。
- 本阶段仅更改 Bridge 客户端、Email 入口与服务端配置契约，不将实验夹具称为正式服务端。候选上游需完整取得可验证源码、许可证和版本，再决定 Fork 或独立重写。
- 保留旧数据与兼容代码，不会自动将 Escargot / CrossTalk 的同名账户、授权或未发送消息迁往自建平台。默认所有服务均关闭。
- 不连接第三方公共 MSN 服务，不使用真实账号，不执行压力测试，不公开现有内部 HTTP 管理接口。原有测试版 main 保持不变。
- MSNP8/9 部分会话使用明文 TCP，HTTPS 认证并不能使整个会话加密。仅在内网 / 私有 VPN 实验，不能直接面向互联网；不应使用真实敏感谈话或复用任何真实账号密码。MSNP 的旧协议安全限制不会因为使用自己的域名而消失。

## 阶段一：独立接入契约

示例见 [config.example.json](../apps/bridge/config.example.json)。`selfhost` 的 `server_domain` 为运营者控制的 DNS 命名空间，认证、通知、会话地址必须全部处于该域名下；校验仅限制配置范围，不证明域名所有权。通知和会话端口默认 1863，可显式设置彼此独立的允许列表（例如 1864 / 1865），认证要求可信 HTTPS（443），没有关闭证书验证或跟随重定向的选项。生产候选服务所用协议版本、路径、产品 ID 与产品密钥需另行确认；示例均不可直接使用。

在实际服务端通过验收前，请不要启用此配置。迁移时：
1. 正常停止原有 Bridge 服务；备份原有配置与状态，避免同时启动旧工作器。
2. 创建全新的私有状态目录和独立服务账户；不要复制旧数据或旧密码。
3. 从示例生成配置，配置自己控制的 DNS；初次仅使用隔离测试网。
4. 仅将 SELFHOST_PASSWORD / SELFHOST_PRODUCT_KEY 放置在本地私有服务环境或受限凭据文件。无真实密钥提交到 GitHub。
5. 执行 `python bridge_runtime.py --config config.json --check-config`，只校验配置，不联网。
6. 在真实服务端验收后才按需启用；Telegram 可单独启用，但默认保持关闭。
7. 新平台需要重新注册联系人、加入会话和授予 Email 用户权限。

## 阶段二：审计与部署 CrossTalk 服务端（待取得源码）

- 审计候选项目完整源码、版本、许可证、账户密码存储、会话票据签发与重放防护、权限计算和数据库隔离。
- 评估旧客户端实际支持的 MSNP 版本及认证机制，确保无需依赖第三方账号或服务。
- 取得并核实 CrossTalk 上游后，建立独立 Fork，按许可证保留来源；使用 Docker Compose 和持久化私有数据库。首先在隔离网络部署，验证服务端而非仅测试夹具。
- 真实两账号互发、重连、退出、撤权、离线消息行为以及与 Console / Email / Telegram 的冲突与隔离检查。
- 通过验收再配置域名及证书并制定更新、备份和紧急停服机制。无压力测试，不保证没有漏洞。

## 阶段一验收

`apps/bridge/tests/test_selfhost_config.py` 覆盖命名空间约束、旧平台互斥、独立密钥及权限/队列隔离。
`apps/bridge/tests/selfhost_protocol_smoke.py` 使用真实 TLS 校验与真实 TCP 流，合成 MSNP8/9 认证、联系人状态、发送确认和接收消息。
本夹具是只供软件测试的固定会话模拟器，不支持开放注册、任意用户聊天、独立账户数据库或真实历史客户端。
CI 见 `suite-selfhost-msn.yml`，另行执行非压力回归、Email 权限契约、真实两个 Docker 容器的 Email/Bridge 联测。远程结果以对应 Actions 记录为准。


## 历史候选 LFM（已暂停，仅保留审计记录）

[GitHub 上游 Lingua Franca Messenger](https://github.com/sabaraido/lingua-franca-messenger)，固定提交 `ebce9583dc30e4d37ae1f212928f47b18f6309f8`。52 个文件已逐一下载并核对 Git blob 哈希；LICENSE 为 MIT。源码中存在 MSNP7–11 及实验性 MSNP18 实现；上游文档声称若干真实客户端已通过，MSNP9 真实客户端尚未检验。此处不是本项目实测结论。

尚需整改/核查的部署阻塞项：
- 上游 Docker 默认采用过时的 OpenSSL 1.0.2、允许 SSLv2/3 及弱密码套件；不得按默认配置公开部署。应为现代 Bridge 使用受信任的现代 HTTPS，历史客户端只能隔离验证。
- 上游 DNS/HTTP 默认监听及域名重定向并非本项目运营 DNS 所需；关闭或隔离，与已有 Nginx、DNS 服务和 Email 端口避免冲突。
- 上游默认启用 MD5 旧登录，应禁用；对敏感认证材料、用户搜索、账号管理和日志输出做专项审计。通知与会话日志包含协议命令，应移除其中敏感内容。
- 用户数据库使用 JSON 文件，运行服务与独立管理进程之间的写入冲突需要修复和普通并发功能测试；不得将文件原子替换等同于事务安全。
- 协议端口 1863/1864/1865 及 TWN nonce 字段 `rn` 已纳入自建客户端配置/验证准备；仍需要完整真实服务双账号联测。不得把固定会话测试夹具的成功当作 LFM 联测成功。

此前候选上游普通单元及集成测试在独立 CI 目录检验，不运行它的旧 TLS Docker 默认镜像，不连接其公共服务；远程执行结果以历史 Actions 为准。现已停止其默认 CI 任务。

### 已发现的上游编译故障

[未修改候选源码的 CI 50308426320](https://github.com/SkyskiTown/Skyski-Suite/actions/runs/50308426320) 在 `go vet ./...` 阶段失败：`src/core/userstore.go` 的 crypto/rand 与 math/rand 使用同一导入名，导致重复声明及 Shuffle 无法解析。其原版测试未执行，不视为通过。

本分支新增 [最小编译修复补丁](../patches/lfm/0001-disambiguate-random-packages.patch)，仅为 math/rand 设置别名，保持 crypto/rand 的原有安全随机用途；仅应用在 CI 的临时候选源码中，未修改上游仓库或创建 Fork。补丁版测试为独立运行，不能反向证明未修改版本通过；上面的安全和部署阻塞依然待处理。

历史最小补丁版普通测试结果：[通过的 CI 50308837405](https://github.com/SkyskiTown/Skyski-Suite/actions/runs/50308837405)。此记录对应 LFM 而非 CrossTalk。
