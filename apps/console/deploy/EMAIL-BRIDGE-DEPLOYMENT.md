# Console + Shared-Email + MSN Bridge 联合 Linux Docker 部署 (develop)

本方案是现有独立部署之外的可选方式，不替换原 compose.yaml，不执行线上迁移，不发布正式版本。适用于同一台受信 Debian/Linux Docker Engine 主机，原 Console HTTPS Nginx 仍运行在主机上。需要 Docker Compose v2，建议 Docker Engine 28.0.0 或更新版本；不声称支持 Docker Desktop、不同物理主机或不同网络命名空间。

## 网络与安全边界 / Network and security boundary

- imnet 是专用非 root 网络锚点，仅发布主机 127.0.0.1 上的 Email 与 Console 两个端口（默认 8080 和 8090）。它不运行应用，不挂载任何密钥或数据，也不使用 host 网络。
- console、inbox、bridge 是三个独立构建、独立进程、独立配置和数据的非 root 容器，使用 network_mode: service:imnet。Console 在共享命名空间内监听 8090，Email 在 8080，Bridge 私有 API/owner Web 仍只绑定 127.0.0.1:8765/8766。没有新的 Bridge 端口映射。
- 这不是互不信任的网络隔离方案：三个应用共享网络命名空间，任何能在其中执行代码的进程均能连接回环监听。仅将这三个受信应用放在专用命名空间；保持现有不同的机器凭据、角色验证及 Console HTTPS 代理防护。不要将无关服务加入该网络。
- Docker 官方记录了 28.0.0 之前版本的 localhost 端口映射同二层网络可达问题 (https://docs.docker.com/engine/network/port-publishing/)。上线前核对引擎版本、主机/Docker 防火墙和实际局域网访问测试，不仅凭端口映射字符串判定隔离。主机 Nginx 需使用 profile 中的主机回环端口，继续通过现有 render_nginx.py 生成配置。公网只经 HTTPS 受保护入口访问，不能把 /internal/email/revocation-state 转发给浏览器。Docker 主机管理员同样属于受信边界。
- 同一容器命名空间之外不能直接访问 Bridge 回环接口；若要在主机本地管理 Bridge owner Web，使用 Bridge 已有 owner_tunnel.py 并指定实际运行容器的完整 ID，仅限受信 Docker 管理员。不要发布 8765 或 8766。

## 准备 / Prepare

1. 停止冲突的旧部署及 Bridge 传输，完整备份三方数据库（包括 SQLite sidecar 文件）、密钥和配置。**本配置默认新建 Console 与 Email 的独立 named volume，不会自动合并旧卷。** 已有部署迁移前须核对卷名、固定本地用户 ID、Console 身份映射及撤权记录，做受控数据恢复；不要直接启动第二套服务指向同一 Bridge 状态目录。
2. 在服务器检出三个已审查版本：Console 当前 develop；Shared-Email fb3d96bc1b1f4b68598cf252ee87aa5543aca457；MSN Bridge c1b12948c8ddfbff79ac4eb0cf0785b21227d98b。生产安装前核实本页对应联合 CI 结果。
3. 在所有源码目录之外创建私有目录 (0700)，复制 deploy/email-bridge-profile.env.example 为 /srv/skyski/private/joint.env，填写绝对路径及未被占用的主机端口。profile 只保存路径和端口，不保存密钥。
4. 创建三个单独的 0600 env 文件。参考各项目 .env.example，保留必要的现有配置。使用独立随机密钥且不上传 Git。

| 文件 | 必须核对的设置 |
|---|---|
| console.env | CONSOLE_DOMAIN、CONSOLE_PROXY_KEY、CONSOLE_DATA_DIR=/data、SKYSKI_EMAIL_REVOCATION_KEY、SKYSKI_EMAIL_GATEWAY_KEY（与 Email 网关专用凭据相同） |
| email.env | PUBLIC_URL=https://email.<你的域名>、INBOX_MFA_MODE=sso、SKYSKI_EMAIL_GATEWAY_KEY、SKYSKI_SSO_BINDINGS（真实已存在本地账户 ID 一对一绑定）、SKYSKI_EMAIL_REVOCATION_KEY（与 Console 相同）、SKYSKI_CONSOLE_REVOCATION_PORT=8090、BRIDGE_IM_ENABLED=true、BRIDGE_IM_PORT=8765、BRIDGE_IM_GATEWAY_KEY、BRIDGE_IM_ADMIN_KEY |
| bridge.env | BRIDGE_GATEWAY_KEY（与 Email 对应网关键相同）、BRIDGE_ADMIN_KEY（与 Email 对应管理键相同）、BRIDGE_OWNER_PASSWORD（单独）、已验证的可选服务商凭据 |

Console 主代理密钥、Email 网关密钥、撤权机器密钥、Bridge 管理/网关密钥及 owner 密码各自不同。不要把当前/真实凭据写入测试配置、日志或命令参数。SSO 绑定须在真实 Console provision 与 Email 本地账户初始化后填写，严禁猜测 UID。邮件角色仍在 Email 独立管理。

Bridge 状态目录必须在所有源码目录之外，含 config.json 和 data/ 子目录；config.json 0600、data/ 0700，属 UID/GID 10001（已有旧状态请先备份并核对，不覆盖）。配置 data_dir 为 data；服务商禁用时使用单独的 management-only override，配置和生产模式均不得自动登录外部服务。不要将任何真实 env 或数据库复制进 Docker build context。

## 使用 / Usage

以下命令在私有 Console 源码目录执行，路径替换为实际值。先选择固定 Compose project 名，后续操作使用同一个名字、同一个 profile 和同一组 -f 参数。

```sh
joint() {
  docker compose --project-name skyski-im \
    --env-file /srv/skyski/private/joint.env \
    -f deploy/compose.email-bridge.yaml "$@"
}
joint config --quiet
joint up -d imnet
joint build console inbox bridge
# 仅全新数据库时进行以下初始化；已有状态请走受控恢复。
joint run --rm --no-deps console python console.py init
joint run --rm --no-deps console python console.py user-add owner01 --admin
joint run --rm --no-deps -e INBOX_MFA_MODE=local -e BRIDGE_IM_ENABLED=false \
  -e SKYSKI_EMAIL_REVOCATION_KEY= -e SKYSKI_CONSOLE_REVOCATION_PORT= \
  inbox python app.py init-admin mailowner
# 先创建所需普通账户并填写真实 SSO 映射（见下文），再启动。
joint up -d console inbox bridge
joint ps
```

全新初始化中，Console CLI 会显示 TOTP 密钥和恢复码，须离线妥善保管并清理终端历史；不要截图上传。Email 单次初始化仅临时覆盖为 local 和关闭 IM，不会启动本地 HTTP 服务，不应把这些临时设置写回正式 SSO env。普通 Email 账户按项目服务器端账户创建流程建立；可在同样的单次容器中使用 app.add_user(c, name, password, role) 及 getpass 交互输入密码。Console 在管理员已完成二步验证后配置 email.<实际域名> 服务及成员访问权。先核对 Console 不可变 subject（Console 管理页面/数据库）和 Email 本地 ID，再在 email.env 写入一对一 SKYSKI_SSO_BINDINGS，随后启动 inbox；空/伪造映射不允许 SSO 启动，不应临时关闭 SSO 保护来绕过。

若所有 Bridge 服务商均关闭，使用完全相同的函数但在最后一个 "$@" 之前再加上：

```sh
-f deploy/compose.email-bridge.management.yaml
```

这会以 management-only 启动 Bridge 管理/API，适用于隔离验收或暂未配置服务商的环境。不要同时运行生产与 management-only 实例。具体运行时必须提供正确状态目录和私密配置，否则拒绝启动。

Nginx 继续使用原 Console 私密渲染工具与 TLS 证书：Console 回环主机端口取 JOINT_CONSOLE_HOST_PORT，Email upstream 为 127.0.0.1:JOINT_EMAIL_HOST_PORT。实际容器内部端口保持 8090/8080，Email 中的 Console 撤权端口始终为 8090，不随主机映射端口变化。禁止公网直连原服务端口。以现有正式部署说明为准安全重载代理。

初次开启撤权集成会撤销所有旧 IM 权限（包括所有者及未绑定用户），**应在所有旧授权处理完成后由所有者重新逐项授权**。等待实际管理页及真实联合验证，不得视容器启动为功能通过。

## 独立容器维护 / Lifecycle

- 更新或重建单个应用容器时，不更换 imnet：例如停止 inbox 后用 joint up -d --no-deps --force-recreate inbox。其他应用容器、卷、端口应保持不变；Nginx 仍使用相同主机回环映射。若出现绑定变更或新镜像版本，先停 Bridge 传输并验证撤权行为。
- 如果要更新/替换网络锚点 imnet，须先停止所有三个应用，整体 down 后重新 up。不要单独替换锚点而保留原命名空间中的应用。正常停机/升级使用 joint stop 或 joint down，**不要用 down -v**（删除 named volume 可能导致数据丢失）。
- 主机回环端口变更必须同时更新 Nginx 配置。数据目录和身份映射不能独立回滚，撤权记录一旦启用不会因删除 env 配置自动降级。
- Bridge 启停和 Email 后台重试没有确定的 5 秒最大时延；外部发送可能已开始，不能保证撤回。要求立即停止时先停止 Bridge 传输再修改访问权或维护数据。

## 验收 / Acceptance

私有 GitHub workflow Linux Docker Console Email MSN joint deployment 固定检出实际公开 Email 和 Bridge 源码，使用同一 Compose 配置以及独立的 management-only override，构建三个实际镜像，运行专用网络锚点和真实主机 Nginx HTTPS/Chromium。覆盖实际容器 UID、各自数据卷、不发布 Bridge 端口、回环绑定、首次旧权限清理、单独重建 Email 后持久撤权、Bridge 停止/恢复后的重试与取消、删除中央用户及其他用户隔离。不向公共仓库复制私有 Console 源码。完整 Docker CI 结果待实际运行；本地仅配置/语法检查。没有真实 MSN/Telegram/Gmail/Outlook 服务商收发、独立网络命名空间或生产机器上线实测。
